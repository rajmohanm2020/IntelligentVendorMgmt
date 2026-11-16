from __future__ import annotations

from dataclasses import dataclass

from ivm.domain import (
    AGENT_LABELS,
    SEVERITY_RANK,
    Action,
    EmailDraft,
    Finding,
    MasterData,
    Vendor,
)
from ivm.llm import ModelProvider, ModelRequest, complete_or_draft, prompt_transcript
from ivm.metrics import VendorMetrics, assess, format_score

COMMUNICATION_SYSTEM = (
    "You are the autonomous communications agent for vendor management. "
    "Rewrite the draft email so it is concise and professional. "
    "Keep every fact, figure, date, name, and recommendation exactly as given. "
    "Do not invent vendors, penalties, or commitments. "
    "Do not claim the message has already been sent. "
    "Return only the email body."
)


@dataclass(frozen=True)
class DraftingResult:
    actions: tuple[Action, ...]
    notes: tuple[str, ...]


class CommunicationAgent:
    name = "communication"

    def __init__(self, model: ModelProvider, procurement_lead: str) -> None:
        self.model = model
        self.procurement_lead = procurement_lead

    def prepare(self, data: MasterData, findings: list[Finding]) -> DraftingResult:
        scored = assess(data)
        grouped: dict[str, list[Finding]] = {}
        for finding in findings:
            grouped.setdefault(finding.vendor_id, []).append(finding)
        actions: list[Action] = []
        notes: list[str] = []
        for vendor_id, group in grouped.items():
            vendor = data.vendor(vendor_id)
            ordered = sorted(
                group,
                key=lambda finding: (-SEVERITY_RANK.get(finding.severity, 0), finding.agent, finding.title),
            )
            draft = _draft_email(vendor, ordered, scored[vendor_id], self.procurement_lead)
            request = ModelRequest(
                task="rewrite_email",
                system=COMMUNICATION_SYSTEM,
                prompt=(
                    f"Intent: {draft.intent}\n"
                    f"To: {', '.join(draft.to)}\n"
                    f"Cc: {', '.join(draft.cc) if draft.cc else '(none)'}\n"
                    f"Subject: {draft.subject}\n\n"
                    f"Draft:\n{draft.body}"
                ),
                context={"draft": draft.body},
            )
            response, note = complete_or_draft(self.model, request)
            if note:
                notes.append(note)
            body = response.text.strip() or draft.body
            email = EmailDraft(draft.to, draft.cc, draft.subject, body, draft.intent)
            actions.append(
                Action(
                    id="",
                    cycle_id="",
                    finding_ids=tuple(item.id for item in ordered),
                    vendor_id=vendor.id,
                    kind=draft.intent,
                    status="draft",
                    title=draft.subject,
                    email=email,
                    model_prompt=prompt_transcript(request.system, request.prompt),
                    model_provider=response.provider,
                    used_pretrained_model=response.uses_pretrained_model,
                )
            )
        return DraftingResult(tuple(actions), tuple(notes))


def _draft_email(
    vendor: Vendor,
    findings: list[Finding],
    metrics: VendorMetrics,
    procurement_lead: str,
) -> EmailDraft:
    intent = _intent(vendor, findings, metrics)
    subject = _subject(intent, vendor, findings, metrics)
    to, cc = _recipients(intent, vendor, findings, procurement_lead)
    lines = [_opening(intent, vendor, findings), "", "Findings:"]
    for finding in findings:
        label = AGENT_LABELS.get(finding.agent, finding.agent)
        lines.append(f"- {label}: {finding.title}. {finding.detail}")
    lines.extend(["", "Recommendations:"])
    seen: list[str] = []
    for finding in findings:
        if finding.recommendation not in seen:
            seen.append(finding.recommendation)
            lines.append(f"- {finding.recommendation}")
    alternates = _alternate_lines(findings)
    if alternates:
        lines.extend(["", "Qualified alternates:", *alternates])
    lines.extend(
        [
            "",
            "This message was prepared by the communications agent for human release. It has not been sent.",
        ]
    )
    return EmailDraft(to=to, cc=cc, subject=subject, body="\n".join(lines), intent=intent)


def _intent(vendor: Vendor, findings: list[Finding], metrics: VendorMetrics) -> str:
    agents = {finding.agent for finding in findings}
    if any(finding.severity == "critical" for finding in findings) or metrics.band == "high":
        return "escalation"
    if vendor.status == "onboarding" or agents <= {"onboarding"}:
        return "follow_up"
    if agents == {"procurement"}:
        return "sourcing"
    return "reminder"


def _subject(intent: str, vendor: Vendor, findings: list[Finding], metrics: VendorMetrics) -> str:
    agents = {finding.agent for finding in findings}
    if intent == "escalation":
        return f"Escalation: {vendor.name} disruption risk {format_score(metrics.score)}/100"
    if intent == "follow_up":
        return f"Action required: compliance documents for {vendor.name}"
    if intent == "sourcing":
        return f"Sourcing options for {vendor.name}"
    contract_only = "contract" in agents and "performance" not in agents and "risk" not in agents
    if contract_only and metrics.contract_reference and metrics.days_to_contract_end is not None:
        days = metrics.days_to_contract_end
        when = f"ends in {days} days" if days >= 0 else f"ended {-days} days ago"
        return f"Reminder: contract {metrics.contract_reference} for {vendor.name} {when}"
    return f"Reminder: performance against SLA for {vendor.name}"


def _opening(intent: str, vendor: Vendor, findings: list[Finding]) -> str:
    agents = {finding.agent for finding in findings}
    if intent == "escalation":
        return (
            f"{vendor.name} ({vendor.category}) needs an internal escalation "
            "before new purchase orders are released."
        )
    if intent == "follow_up":
        return f"Please clear the open compliance items for {vendor.name} so onboarding can continue."
    if intent == "sourcing":
        return f"Qualified alternates are ready for {vendor.name}."
    if "contract" in agents and "performance" not in agents:
        return f"The contract file for {vendor.name} needs a decision before it lapses."
    return f"Delivery and quality results for {vendor.name} are outside the agreed service levels."


def _recipients(
    intent: str,
    vendor: Vendor,
    findings: list[Finding],
    procurement_lead: str,
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    agents = {finding.agent for finding in findings}
    if intent == "escalation":
        return _unique(vendor.owner_email, procurement_lead), ()
    if intent == "sourcing":
        return _unique(procurement_lead), _unique(vendor.owner_email)
    if intent == "follow_up":
        return _unique(vendor.contact_email), _unique(vendor.owner_email)
    cc = [vendor.owner_email]
    if "contract" in agents or "procurement" in agents:
        cc.append(procurement_lead)
    return _unique(vendor.contact_email), _unique(*cc)


def _alternate_lines(findings: list[Finding]) -> list[str]:
    lines: list[str] = []
    for finding in findings:
        if finding.agent != "procurement":
            continue
        for alt in finding.evidence.get("alternates") or []:
            on_time = alt.get("on_time_rate")
            defect = alt.get("defect_rate")
            on_time_text = "n/a" if on_time is None else f"{on_time * 100:.1f}%"
            defect_text = "n/a" if defect is None else f"{defect:.1f}%"
            lines.append(
                f"- {alt['name']} (fit {alt['fit'] * 100:.0f}%, unit price {alt['unit_price']:.2f}, "
                f"on-time {on_time_text}, defect {defect_text})"
            )
    return lines


def _unique(*addresses: str) -> tuple[str, ...]:
    seen: list[str] = []
    for address in addresses:
        if address and address not in seen:
            seen.append(address)
    return tuple(seen)
