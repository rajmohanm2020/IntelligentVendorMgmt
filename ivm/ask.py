"""Route a plain-language question to the agent that can answer it.

When MODEL_PROVIDER is foundry (or any pretrained provider), agent selection uses
the Foundry chat API only. Keyword rules apply only for MODEL_PROVIDER=template.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from ivm.agents.contracts import ContractAgent
from ivm.agents.onboarding import OnboardingAgent
from ivm.agents.performance import PerformanceAgent
from ivm.agents.procurement import ProcurementAgent
from ivm.agents.risk import RiskAgent
from ivm.domain import AGENT_LABELS, MasterData, Vendor
from ivm.llm import ModelCallError, ModelNotConfigured, ModelProvider, ModelRequest, prompt_transcript


class AskRoutingError(Exception):
    """Foundry (or configured model) could not select an agent for the question."""
from ivm.metrics import DOC_LABELS, assess, format_score, primary_contract

CLASSIFY_SYSTEM = (
    "You select which specialist agent should answer a vendor-management question. "
    "Return a single JSON object only (no markdown), with keys: "
    "intent, days, item, include_past, band, vendor_name. "
    "intent must be one of: expiring, risk, performance, onboarding, contract_terms, procurement, vendors. "
    "Agent mapping (for your intent choice): "
    "expiring → contract/onboarding by item; "
    "risk → vendor risk prediction; "
    "performance → performance monitoring; "
    "onboarding → intelligent onboarding; "
    "contract_terms → contract intelligence; "
    "procurement → procurement optimization; "
    "vendors → list all vendors. "
    "days: integer window or null. "
    "item: any, contract, certification, or document (for expiring). "
    "include_past: true only if the question asks about dates already past. "
    "band: high, medium, low, or null (for risk). "
    "vendor_name: exact vendor name from the question, or null. "
    "Do not invent vendors, dates, or counts."
)

INTENTS = {"expiring", "risk", "performance", "onboarding", "contract_terms", "procurement", "vendors"}
ITEMS = {"any", "contract", "certification", "document"}
BANDS = {"high", "medium", "low"}
KIND_WORDS = {
    "contract": "contracts",
    "certification": "certificates",
    "document": "documents",
}


@dataclass(frozen=True)
class Plan:
    intent: str
    agents: tuple[str, ...]
    days: int | None = None
    mode: str = "future"
    kinds: tuple[str, ...] = ()
    band: str | None = None
    vendor_id: str | None = None
    unfavorable_only: bool = False
    used_pretrained_model: bool = False
    model_note: str = ""


def answer_question(data: MasterData, question: str, model: ModelProvider) -> dict:
    question = " ".join(question.split())
    plan = _plan(data, question, model)
    payload = _execute(data, plan)
    payload.update(
        {
            "question": question,
            "intent": plan.intent,
            "as_of": data.as_of.isoformat(),
            "agents": [{"id": name, "label": AGENT_LABELS.get(name, name)} for name in plan.agents],
            "model_provider": model.name,
            "used_pretrained_model": plan.used_pretrained_model,
            "model_note": plan.model_note,
            "model_prompt": prompt_transcript(CLASSIFY_SYSTEM, question),
        }
    )
    return payload


def _plan(data: MasterData, question: str, model: ModelProvider) -> Plan:
    if not model.uses_pretrained_model:
        return _rules(data, question)
    status = model.status()
    if not status.configured:
        raise ModelNotConfigured(
            f"{status.detail} Ask an agent requires a configured model to select the specialist."
        )
    try:
        response = model.complete(
            ModelRequest(
                task="route_question",
                system=CLASSIFY_SYSTEM,
                prompt=question,
                context={"draft": question},
            )
        )
    except ModelCallError as exc:
        raise AskRoutingError(
            f"The model could not be reached to select an agent ({exc})."
        ) from exc
    parsed = _plan_from_model(response.text, data, question)
    if parsed is not None:
        return parsed
    snippet = response.text.strip().replace("\n", " ")[:240]
    raise AskRoutingError(
        "The model reply was not valid routing JSON. "
        f"Expected intent and related fields. Model returned: {snippet!r}"
    )


def _plan_from_model(text: str, data: MasterData, question: str) -> Plan | None:
    payload = _json_object(text)
    if payload is None:
        return None
    intent = payload.get("intent")
    if intent not in INTENTS:
        return None
    days = _clean_days(payload.get("days"))
    if payload.get("days") is not None and days is None:
        return None
    item = payload.get("item") or "any"
    if item not in ITEMS:
        item = "any"
    band = payload.get("band")
    if band not in BANDS:
        band = None
    vendor_name = str(payload.get("vendor_name") or "")
    vendor = _named_vendor(data, vendor_name) if vendor_name else None
    include_past = bool(payload.get("include_past"))
    if include_past and days is not None:
        mode = "past_window"
    elif include_past:
        mode = "past"
    else:
        mode = "future"
    kinds = _kinds_from_item(item)
    return Plan(
        intent=intent,
        agents=_agents_for(intent, kinds),
        days=days,
        mode=mode,
        kinds=kinds,
        band=band,
        vendor_id=None if vendor is None else vendor.id,
        unfavorable_only=intent == "contract_terms" and "unfavor" in question.casefold(),
        used_pretrained_model=True,
    )


def _rules(data: MasterData, question: str) -> Plan:
    text = question.casefold()
    vendor = _named_vendor(data, text)
    vendor_id = None if vendor is None else vendor.id
    if _is_expiring(text):
        kinds = _kinds_from_text(text)
        return Plan(
            intent="expiring",
            agents=_agents_for("expiring", kinds),
            days=_days_in_text(text),
            mode=_expiry_mode(text),
            kinds=kinds,
            vendor_id=vendor_id,
        )
    if re.search(r"alternate|alternative|sourcing|instead of", text):
        return Plan("procurement", ("procurement",), vendor_id=vendor_id)
    if re.search(r"onboarding|compliance|missing|not clear", text):
        return Plan("onboarding", ("onboarding",), vendor_id=vendor_id)
    if re.search(r"\bsla\b|service level|on-time|on time|defect|quality|late deliver", text):
        return Plan("performance", ("performance",), vendor_id=vendor_id)
    if re.search(r"risk|disrupt", text):
        return Plan("risk", ("risk",), band=_band(text), vendor_id=vendor_id)
    if re.search(r"contract|liability|exclusiv|auto-renew|unfavorable", text):
        return Plan(
            "contract_terms",
            ("contract",),
            vendor_id=vendor_id,
            unfavorable_only="unfavor" in text,
        )
    if (
        re.search(
            r"\b(all vendors|list (of )?(all )?vendors|show (all )?(the )?vendors|what vendors|vendor roster|vendor list|vendors list)\b",
            text,
        )
        or text.strip() in {"vendors", "all vendors", "list vendors", "vendor list", "show vendors"}
    ):
        return Plan("vendors", ("supervisor",), vendor_id=vendor_id)
    return Plan("unknown", ("supervisor",))


def _execute(data: MasterData, plan: Plan) -> dict:
    if plan.intent == "expiring":
        return _expiring(data, plan)
    if plan.intent == "risk":
        return _risk(data, plan)
    if plan.intent == "performance":
        return _finding_table(data, plan, PerformanceAgent().analyze(data), "Performance monitoring")
    if plan.intent == "onboarding":
        return _finding_table(data, plan, OnboardingAgent().analyze(data), "Intelligent onboarding")
    if plan.intent == "contract_terms":
        findings = ContractAgent().analyze(data)
        if plan.unfavorable_only:
            findings = [finding for finding in findings if finding.evidence.get("unfavorable")]
        return _finding_table(data, plan, findings, "Contract intelligence")
    if plan.intent == "procurement":
        return _procurement(data, plan)
    if plan.intent == "vendors":
        return _vendors(data, plan)
    return {
        "answer": (
            "The supervisor could not match that question to an agent. "
            "Ask about expiries, disruption risk, service levels, onboarding gaps, "
            "contract terms, or alternate vendors."
        ),
        "columns": [],
        "rows": [],
    }


def _vendors(data: MasterData, plan: Plan) -> dict:
    scored = assess(data)
    vendors = sorted(data.vendors, key=lambda v: (0 if v.id == plan.vendor_id else 1, v.name))
    if plan.vendor_id:
        vendors = [v for v in vendors if v.id == plan.vendor_id]
    rows = []
    for v in vendors:
        metrics = scored.get(v.id)
        band = metrics.band.capitalize() if metrics else "-"
        score = f"{format_score(metrics.score)}/100" if metrics else "-"
        rows.append(
            [v.name, v.category.capitalize(), _label(v.status), v.country, band, score, v.owner_email]
        )
    count = len(rows)
    noun = "vendor" if count == 1 else "vendors"
    answer = f"The ledger currently tracks {count} {noun}. Review date {data.as_of.isoformat()}."
    return {
        "answer": answer,
        "columns": ["Vendor", "Category", "Status", "Country", "Risk Band", "Disruption Score", "Owner"],
        "rows": rows,
    }


def _expiring(data: MasterData, plan: Plan) -> dict:
    kinds = plan.kinds or ("contract", "certification", "document")
    limit = 60 if plan.days is None else plan.days
    matched: list[tuple[int, list[str]]] = []
    upcoming: list[tuple[int, str, str, str]] = []
    for vendor in data.vendors:
        if plan.vendor_id and vendor.id != plan.vendor_id:
            continue
        for delta, what, when in _vendor_dates(data, vendor, kinds):
            if delta >= 0:
                upcoming.append((delta, vendor.name, what, when))
            if _in_window(delta, limit, plan.mode):
                matched.append(
                    (delta, [vendor.name, _label(vendor.status), what, when, _days_left(delta)])
                )
    matched.sort(key=lambda item: (item[0], item[1][0], item[1][2]))
    table = [item[1] for item in matched]
    vendor_count = len({row[0] for row in table})
    who = _agent_phrase(plan.agents)
    window = _window_phrase(plan.mode, limit)
    kind_phrase = _kind_phrase(kinds)
    if table:
        answer = (
            f"{who} found {_item_phrase(len(table), vendor_count)} with {kind_phrase} {window}. "
            f"Review date {data.as_of.isoformat()}."
        )
    else:
        answer = f"{who} found no {kind_phrase} {window}. Review date {data.as_of.isoformat()}."
        later = [item for item in upcoming if plan.days is None or item[0] > limit]
        if plan.mode == "future" and later:
            delta, name, what, when = min(later)
            answer += f" The soonest later date is {name}, {what}, on {when} ({delta} days)."
    return {
        "answer": answer,
        "columns": ["Vendor", "Status", "What is expiring", "Date", "Days left"],
        "rows": table,
    }


def _vendor_dates(data: MasterData, vendor: Vendor, kinds: tuple[str, ...]):
    if "contract" in kinds:
        contract = primary_contract(data, vendor.id)
        if contract is not None:
            yield (contract.end_on - data.as_of).days, f"Contract {contract.reference}", contract.end_on.isoformat()
    if "certification" in kinds:
        for cert in data.certifications:
            if cert.vendor_id == vendor.id and cert.expires_on is not None:
                yield (cert.expires_on - data.as_of).days, f"Certificate {cert.name}", cert.expires_on.isoformat()
    if "document" in kinds:
        for document in data.documents:
            if document.vendor_id == vendor.id and document.expires_on is not None:
                label = DOC_LABELS.get(document.doc_type, document.doc_type)
                yield (document.expires_on - data.as_of).days, label, document.expires_on.isoformat()


def _risk(data: MasterData, plan: Plan) -> dict:
    findings = RiskAgent().analyze(data)
    scored = assess(data)
    rows: list[tuple[float, list[str]]] = []
    if plan.band == "low":
        chosen = [vendor for vendor in data.vendors if scored[vendor.id].band == "low"]
    else:
        chosen_ids = []
        for finding in findings:
            if plan.band and finding.evidence.get("band") != plan.band:
                continue
            chosen_ids.append(finding.vendor_id)
        chosen = [data.vendor(vendor_id) for vendor_id in chosen_ids]
    for vendor in chosen:
        if plan.vendor_id and vendor.id != plan.vendor_id:
            continue
        metrics = scored[vendor.id]
        rows.append(
            (
                -metrics.score,
                [
                    vendor.name,
                    _label(vendor.status),
                    format_score(metrics.score),
                    metrics.band,
                    "; ".join(metrics.drivers),
                ],
            )
        )
    rows.sort(key=lambda item: (item[0], item[1][0]))
    table = [item[1] for item in rows]
    band = f"{plan.band} " if plan.band else ""
    if table:
        noun = "score" if len(table) == 1 else "scores"
        answer = f"Vendor risk prediction listed {len(table)} {band}disruption {noun}."
    else:
        answer = f"Vendor risk prediction found no {band}disruption scores on the review date."
    return {
        "answer": answer,
        "columns": ["Vendor", "Status", "Score", "Band", "Drivers"],
        "rows": table,
    }


def _finding_table(data: MasterData, plan: Plan, findings, agent_label: str) -> dict:
    rows = []
    for finding in findings:
        if plan.vendor_id and finding.vendor_id != plan.vendor_id:
            continue
        vendor = data.vendor(finding.vendor_id)
        rows.append([vendor.name, _label(finding.severity), finding.title, finding.detail])
    noun = "finding" if len(rows) == 1 else "findings"
    if rows:
        answer = f"{agent_label} returned {len(rows)} {noun}."
    else:
        answer = f"{agent_label} returned no findings for that question."
    return {
        "answer": answer,
        "columns": ["Vendor", "Severity", "Finding", "Detail"],
        "rows": rows,
    }


def _procurement(data: MasterData, plan: Plan) -> dict:
    findings = ProcurementAgent().analyze(data)
    rows = []
    for finding in findings:
        if plan.vendor_id and finding.vendor_id != plan.vendor_id:
            continue
        vendor = data.vendor(finding.vendor_id)
        alternates = finding.evidence.get("alternates") or []
        if not alternates:
            rows.append([vendor.name, "No qualified alternate", "", "", ""])
            continue
        for alternate in alternates:
            on_time = alternate.get("on_time_rate")
            on_time_text = "n/a" if on_time is None else f"{on_time * 100:.1f}%"
            rows.append(
                [
                    alternate["name"],
                    vendor.name,
                    f"{alternate['fit'] * 100:.0f}%",
                    f"{alternate['unit_price']:.2f}",
                    on_time_text,
                ]
            )
    noun = "alternate" if len(rows) == 1 else "alternates"
    if rows:
        answer = f"Procurement optimization listed {len(rows)} {noun}."
    else:
        answer = "Procurement optimization has no alternate to recommend for that question."
    return {
        "answer": answer,
        "columns": ["Alternate", "Instead of", "Fit", "Unit price", "On time"],
        "rows": rows,
    }


def _is_expiring(text: str) -> bool:
    return re.search(r"expir|renew|runs out|end date", text) is not None


def _expiry_mode(text: str) -> str:
    if re.search(r"\blast\b", text):
        return "past_window"
    if re.search(r"already expired|have expired|expired already", text):
        return "past"
    if "expired" in text and not re.search(r"\b(next|within|getting|expiring)\b", text):
        return "past"
    return "future"


def _days_in_text(text: str) -> int | None:
    match = re.search(r"\b(\d+)\s+days?\b", text)
    if not match:
        return None
    return int(match.group(1))


def _kinds_from_text(text: str) -> tuple[str, ...]:
    chosen = []
    if "contract" in text:
        chosen.append("contract")
    if "cert" in text:
        chosen.append("certification")
    if "document" in text or "insurance" in text or "tax" in text:
        chosen.append("document")
    if not chosen:
        return ("contract", "certification", "document")
    return tuple(chosen)


def _kinds_from_item(item: str) -> tuple[str, ...]:
    if item == "any":
        return ("contract", "certification", "document")
    return (item,)


def _agents_for(intent: str, kinds: tuple[str, ...]) -> tuple[str, ...]:
    if intent != "expiring":
        return {
            "risk": ("risk",),
            "performance": ("performance",),
            "onboarding": ("onboarding",),
            "contract_terms": ("contract",),
            "procurement": ("procurement",),
            "vendors": ("supervisor",),
        }.get(intent, ("supervisor",))
    agents = []
    if "contract" in kinds:
        agents.append("contract")
    if "certification" in kinds or "document" in kinds:
        agents.append("onboarding")
    return tuple(agents)


def _band(text: str) -> str | None:
    if re.search(r"\bhigh\b", text):
        return "high"
    if re.search(r"\bmedium\b", text):
        return "medium"
    if re.search(r"\blow\b", text):
        return "low"
    return None


def _named_vendor(data: MasterData, text: str) -> Vendor | None:
    folded = text.casefold()
    best: Vendor | None = None
    for vendor in data.vendors:
        name = vendor.name.casefold()
        head = name.split()[0]
        matched = name in folded or (len(head) >= 4 and re.search(rf"\b{re.escape(head)}\b", folded))
        if matched and (best is None or len(vendor.name) > len(best.name)):
            best = vendor
    return best


def _in_window(delta: int, limit: int, mode: str) -> bool:
    if mode == "past":
        return delta < 0
    if mode == "past_window":
        return -limit <= delta < 0
    return 0 <= delta <= limit


def _days_left(delta: int) -> str:
    if delta < 0:
        return f"{-delta} days ago"
    if delta == 0:
        return "today"
    return str(delta)


def _window_phrase(mode: str, limit: int) -> str:
    if mode == "past":
        return "already past their date"
    if mode == "past_window":
        return f"that expired in the last {limit} days"
    return f"expiring in the next {limit} days"


def _kind_phrase(kinds: tuple[str, ...]) -> str:
    words = [KIND_WORDS[kind] for kind in kinds]
    if len(words) == 1:
        return words[0]
    if len(words) == 2:
        return f"{words[0]} or {words[1]}"
    return ", ".join(words[:-1]) + f", or {words[-1]}"


def _item_phrase(items: int, vendors: int) -> str:
    item_word = "item" if items == 1 else "items"
    vendor_word = "vendor" if vendors == 1 else "vendors"
    return f"{items} {item_word} across {vendors} {vendor_word}"


def _agent_phrase(agents: tuple[str, ...]) -> str:
    labels = [AGENT_LABELS.get(name, name) for name in agents]
    if len(labels) == 1:
        return labels[0]
    if len(labels) == 2:
        return f"{labels[0]} and {labels[1]}"
    return ", ".join(labels[:-1]) + f", and {labels[-1]}"


def _label(value: str) -> str:
    return value.replace("_", " ").capitalize()


def _clean_days(value) -> int | None:
    if value is None:
        return None
    try:
        days = int(value)
    except (TypeError, ValueError):
        return None
    if days < 0 or days > 3650:
        return None
    return days


def _json_object(text: str) -> dict | None:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned).strip()
    try:
        payload = json.loads(cleaned)
        if isinstance(payload, dict):
            return payload
    except json.JSONDecodeError:
        pass
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end > start:
        candidate = cleaned[start : end + 1]
        try:
            payload = json.loads(candidate)
            if isinstance(payload, dict):
                return payload
        except json.JSONDecodeError:
            pass
    return None
