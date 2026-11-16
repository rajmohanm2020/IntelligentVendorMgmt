from __future__ import annotations

from collections import Counter
from dataclasses import replace
from datetime import datetime, timezone
from uuid import uuid4

from ivm.agents import specialists
from ivm.agents.communication import CommunicationAgent
from ivm.domain import SEVERITY_RANK, Cycle, Finding, MasterData, VendorAssessment
from ivm.llm import ModelNotConfigured, ModelProvider, ModelRequest, complete_or_draft, prompt_transcript
from ivm.metrics import assess, format_score

SUMMARY_SYSTEM = (
    "You are the supervisor for vendor management. "
    "Rewrite the cycle summary so it is concise and concrete. "
    "Keep every count, name, and score exactly as given. "
    "Do not invent findings or claim that messages were sent. "
    "Return only the summary paragraph."
)

INTENT_RANK = {"escalation": 0, "reminder": 1, "follow_up": 2, "sourcing": 3}
AGENT_ORDER = {
    "onboarding": 0,
    "risk": 1,
    "performance": 2,
    "contract": 3,
    "procurement": 4,
}


class Supervisor:
    def __init__(self, model: ModelProvider, procurement_lead: str) -> None:
        self.model = model
        self.specialists = specialists()
        self.communication = CommunicationAgent(model, procurement_lead)

    def run(self, data: MasterData) -> Cycle:
        status = self.model.status()
        if not status.configured:
            raise ModelNotConfigured(status.detail)
        cycle_id = "c-" + uuid4().hex[:8]
        raw: list[Finding] = []
        for agent in self.specialists:
            raw.extend(agent.analyze(data))
        findings = [
            replace(finding, id=f"{cycle_id}-f{index:02d}")
            for index, finding in enumerate(_prioritize(raw), start=1)
        ]
        drafting = self.communication.prepare(data, findings)
        ordered_actions = sorted(
            drafting.actions,
            key=lambda action: (INTENT_RANK.get(action.kind, 9), action.title),
        )
        actions = [
            replace(action, id=f"{cycle_id}-a{index:02d}", cycle_id=cycle_id)
            for index, action in enumerate(ordered_actions, start=1)
        ]
        scored = assess(data)
        draft = _summary(data, findings, len(actions), scored)
        request = ModelRequest(
            task="cycle_summary",
            system=SUMMARY_SYSTEM,
            prompt=f"Draft:\n{draft}",
            context={"draft": draft},
        )
        response, note = complete_or_draft(self.model, request)
        notes = list(drafting.notes)
        if note:
            notes.append(note)
        summary = response.text.strip() or draft
        used_model = response.uses_pretrained_model or any(
            action.used_pretrained_model for action in actions
        )
        agents = tuple(agent.name for agent in self.specialists) + ("communication",)
        return Cycle(
            id=cycle_id,
            started_at=datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            as_of=data.as_of,
            model_provider=self.model.name,
            used_pretrained_model=used_model,
            summary=summary,
            summary_prompt=prompt_transcript(request.system, request.prompt),
            agents=agents,
            findings=tuple(findings),
            actions=tuple(actions),
            assessments=tuple(
                VendorAssessment(
                    vendor_id=vendor_id,
                    risk_score=metrics.score,
                    band=metrics.band,
                    on_time_rate=metrics.on_time_rate,
                    defect_rate=metrics.defect_rate,
                    sla_breaches=len(metrics.sla_breaches),
                    compliance_gaps=len(metrics.compliance_gaps),
                    open_critical_issues=metrics.open_critical,
                    days_to_contract_end=metrics.days_to_contract_end,
                )
                for vendor_id, metrics in scored.items()
            ),
            model_note=" ".join(dict.fromkeys(notes)),
        )


def _prioritize(findings: list[Finding]) -> list[Finding]:
    return sorted(
        findings,
        key=lambda finding: (
            -SEVERITY_RANK.get(finding.severity, 0),
            AGENT_ORDER.get(finding.agent, 9),
            finding.vendor_id,
            finding.title,
        ),
    )


def _summary(data: MasterData, findings: list[Finding], action_count: int, scored) -> str:
    counts = Counter(finding.severity for finding in findings)
    order = ("critical", "high", "medium", "low", "info")
    tally = ", ".join(f"{counts[name]} {name}" for name in order if counts[name])
    noun = "finding" if len(findings) == 1 else "findings"
    finding_sentence = (
        "No findings." if not findings else f"{len(findings)} {noun} ({tally})."
    )
    top = max(data.vendors, key=lambda vendor: (scored[vendor.id].score, vendor.name))
    top_metrics = scored[top.id]
    prepared = "communication" if action_count == 1 else "communications"
    return (
        f"The supervisor reviewed {len(data.vendors)} vendors as of {data.as_of.isoformat()}. "
        f"{finding_sentence} "
        f"Highest disruption score: {top.name} at {format_score(top_metrics.score)}/100 "
        f"({top_metrics.band}). "
        f"{action_count} {prepared} prepared and held for release. None were sent."
    )
