"""Read a contract file from blob storage and prepare the vendor for review."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta

from ivm.agents.contracts import ContractAgent
from ivm.agents.onboarding import OnboardingAgent
from ivm.domain import AGENT_LABELS, Contract, Document, MasterData, Vendor
from ivm.metrics import primary_contract

TEMPLATE_CONTRACT = """Vendor: Pine Materials
Category: Raw Materials
Status: onboarding
Country: United States
Contact email: ap@pine.vendor.example
Owner email: raw.owner@enterprise.example
Unit price: 5.00
Capacity available: yes
Contract reference: CTR-PINE-1
Contract title: Raw materials supply agreement
Start: 2026-11-16
End: 2027-11-16
Annual value: 250000
Payment terms days: 30
Termination notice days: 60
Liability cap: 500000
Auto renew: no
Exclusivity: no
Review window days: 60
"""


class IntakeError(Exception):
    pass


@dataclass(frozen=True)
class ParsedIntake:
    vendor: Vendor
    contract: Contract
    document: Document


def vendor_id_from_folder(folder: str) -> str:
    raw = folder.strip().lower()
    slug = raw if raw.startswith("v-") else f"v-{raw}"
    slug = re.sub(r"[^a-z0-9]+", "-", slug).strip("-")
    slug = re.sub(r"-{2,}", "-", slug)
    if not re.fullmatch(r"v-[a-z0-9]+(?:-[a-z0-9]+)*", slug):
        raise IntakeError("Name the folder like v-pine, using letters, numbers, and hyphens.")
    return slug


def contract_text(vendor: Vendor, contract: Contract | None, as_of: date) -> str:
    if contract is None:
        slug = vendor.id.removeprefix("v-").upper()
        contract = Contract(
            id=f"{vendor.id}-contract",
            vendor_id=vendor.id,
            title=f"{vendor.name} draft agreement",
            reference=f"DRAFT-{slug}",
            start_on=as_of,
            end_on=as_of + timedelta(days=365),
            annual_value=100_000,
            payment_terms_days=30,
            termination_notice_days=60,
            liability_cap=1_000_000,
            auto_renew=False,
            exclusivity=False,
            review_window_days=60,
        )
    liability = "none" if contract.liability_cap is None else f"{contract.liability_cap:.0f}"
    lines = [
        f"Vendor: {vendor.name}",
        f"Category: {vendor.category}",
        f"Status: {vendor.status}",
        f"Country: {vendor.country}",
        f"Contact email: {vendor.contact_email}",
        f"Owner email: {vendor.owner_email}",
        f"Unit price: {vendor.unit_price:.2f}",
        f"Capacity available: {'yes' if vendor.capacity_available else 'no'}",
        f"Contract reference: {contract.reference}",
        f"Contract title: {contract.title}",
        f"Start: {contract.start_on.isoformat()}",
        f"End: {contract.end_on.isoformat()}",
        f"Annual value: {contract.annual_value:.0f}",
        f"Payment terms days: {contract.payment_terms_days}",
        f"Termination notice days: {contract.termination_notice_days}",
        f"Liability cap: {liability}",
        f"Auto renew: {'yes' if contract.auto_renew else 'no'}",
        f"Exclusivity: {'yes' if contract.exclusivity else 'no'}",
        f"Review window days: {contract.review_window_days}",
    ]
    return "\n".join(lines) + "\n"


def parse_contract(folder: str, text: str) -> ParsedIntake:
    fields = _fields(text)
    vendor_id = vendor_id_from_folder(folder)
    name = fields.get("vendor") or _title_from_id(vendor_id)
    slug = vendor_id.removeprefix("v-")
    category = fields.get("category") or "General"
    status = (fields.get("status") or "onboarding").lower()
    if status not in {"onboarding", "active", "watch"}:
        status = "onboarding"
    reference = fields.get("contract reference")
    if not reference:
        raise IntakeError("The contract file needs a Contract reference line.")
    start_on = _date_field(fields, "start")
    end_on = _date_field(fields, "end")
    if end_on < start_on:
        raise IntakeError("The contract end date is before the start date.")
    owner_default = f"{category.split()[0].lower()}.owner@enterprise.example"
    vendor = Vendor(
        id=vendor_id,
        name=name,
        category=category,
        status=status,
        country=fields.get("country") or "United States",
        contact_email=fields.get("contact email") or f"ap@{slug}.vendor.example",
        owner_email=fields.get("owner email") or owner_default,
        unit_price=_float_field(fields, "unit price", 0.0),
        capacity_available=_bool_field(fields, "capacity available", True),
    )
    liability_raw = fields.get("liability cap", "1000000").strip().lower()
    liability = None if liability_raw in {"none", "null", ""} else _float_field(fields, "liability cap", 1_000_000)
    contract = Contract(
        id=f"{vendor_id}-contract",
        vendor_id=vendor_id,
        title=fields.get("contract title") or f"{reference} master agreement",
        reference=reference,
        start_on=start_on,
        end_on=end_on,
        annual_value=_float_field(fields, "annual value", 0.0),
        payment_terms_days=_int_field(fields, "payment terms days", 30),
        termination_notice_days=_int_field(fields, "termination notice days", 60),
        liability_cap=liability,
        auto_renew=_bool_field(fields, "auto renew", False),
        exclusivity=_bool_field(fields, "exclusivity", False),
        review_window_days=_int_field(fields, "review window days", 60),
    )
    document = Document(
        id=f"{vendor_id}-contract-file",
        vendor_id=vendor_id,
        doc_type="contract_file",
        status="received",
        expires_on=end_on,
    )
    return ParsedIntake(vendor=vendor, contract=contract, document=document)


def review_vendor(data: MasterData, vendor_id: str) -> dict:
    vendor = data.vendor(vendor_id)
    contract = primary_contract(data, vendor_id)
    scoped = MasterData(
        as_of=data.as_of,
        vendors=(vendor,),
        documents=tuple(row for row in data.documents if row.vendor_id == vendor_id),
        certifications=tuple(row for row in data.certifications if row.vendor_id == vendor_id),
        contracts=tuple(row for row in data.contracts if row.vendor_id == vendor_id),
        purchase_orders=tuple(row for row in data.purchase_orders if row.vendor_id == vendor_id),
        deliveries=tuple(row for row in data.deliveries if row.vendor_id == vendor_id),
        quality_issues=tuple(row for row in data.quality_issues if row.vendor_id == vendor_id),
        slas=tuple(row for row in data.slas if row.vendor_id == vendor_id),
        payments=tuple(row for row in data.payments if row.vendor_id == vendor_id),
    )
    findings = OnboardingAgent().analyze(scoped) + ContractAgent().analyze(scoped)
    return {
        "vendor": {
            "id": vendor.id,
            "name": vendor.name,
            "category": vendor.category,
            "status": vendor.status,
            "country": vendor.country,
            "contact_email": vendor.contact_email,
            "owner_email": vendor.owner_email,
        },
        "contract": None
        if contract is None
        else {
            "reference": contract.reference,
            "title": contract.title,
            "start_on": contract.start_on.isoformat(),
            "end_on": contract.end_on.isoformat(),
            "annual_value": contract.annual_value,
            "payment_terms_days": contract.payment_terms_days,
            "termination_notice_days": contract.termination_notice_days,
            "liability_cap": contract.liability_cap,
            "auto_renew": contract.auto_renew,
            "exclusivity": contract.exclusivity,
            "review_window_days": contract.review_window_days,
        },
        "findings": [
            {
                "agent": finding.agent,
                "agent_label": AGENT_LABELS.get(finding.agent, finding.agent),
                "severity": finding.severity,
                "title": finding.title,
                "detail": finding.detail,
                "recommendation": finding.recommendation,
            }
            for finding in findings
        ],
    }


def _fields(text: str) -> dict[str, str]:
    found: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or ":" not in line:
            continue
        key, value = line.split(":", 1)
        found[key.strip().lower()] = value.strip()
    return found


def _title_from_id(vendor_id: str) -> str:
    words = vendor_id.removeprefix("v-").split("-")
    return " ".join(word.capitalize() for word in words if word)


def _date_field(fields: dict[str, str], key: str) -> date:
    raw = fields.get(key, "")
    if not raw:
        raise IntakeError(f"The contract file needs a {key.capitalize()} date in YYYY-MM-DD form.")
    try:
        return date.fromisoformat(raw)
    except ValueError as exc:
        raise IntakeError(f"{key.capitalize()} must be a date like 2026-11-16.") from exc


def _float_field(fields: dict[str, str], key: str, default: float) -> float:
    raw = fields.get(key)
    if raw is None or raw == "":
        return default
    cleaned = raw.replace(",", "").replace("$", "").strip()
    try:
        return float(cleaned)
    except ValueError as exc:
        raise IntakeError(f"{key.capitalize()} must be a number.") from exc


def _int_field(fields: dict[str, str], key: str, default: int) -> int:
    raw = fields.get(key)
    if raw is None or raw == "":
        return default
    try:
        return int(float(raw))
    except ValueError as exc:
        raise IntakeError(f"{key.capitalize()} must be a whole number.") from exc


def _bool_field(fields: dict[str, str], key: str, default: bool) -> bool:
    raw = fields.get(key)
    if raw is None or raw == "":
        return default
    return raw.strip().lower() in {"yes", "true", "1", "y"}
