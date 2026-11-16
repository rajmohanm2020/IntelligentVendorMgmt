from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any


AGENT_LABELS = {
    "supervisor": "Supervisor",
    "onboarding": "Intelligent onboarding",
    "risk": "Vendor risk prediction",
    "performance": "Performance monitoring",
    "contract": "Contract intelligence",
    "procurement": "Procurement optimization",
    "communication": "Autonomous communication",
}

INTENT_LABELS = {
    "escalation": "Escalation",
    "reminder": "Reminder",
    "follow_up": "Follow-up",
    "sourcing": "Sourcing note",
}

SEVERITY_RANK = {"info": 0, "low": 1, "medium": 2, "high": 3, "critical": 4}


@dataclass(frozen=True)
class Vendor:
    id: str
    name: str
    category: str
    status: str
    country: str
    contact_email: str
    owner_email: str
    unit_price: float
    capacity_available: bool


@dataclass(frozen=True)
class Document:
    id: str
    vendor_id: str
    doc_type: str
    status: str
    expires_on: date | None


@dataclass(frozen=True)
class Certification:
    id: str
    vendor_id: str
    name: str
    issuer: str
    status: str
    expires_on: date | None


@dataclass(frozen=True)
class Contract:
    id: str
    vendor_id: str
    title: str
    reference: str
    start_on: date
    end_on: date
    annual_value: float
    payment_terms_days: int
    termination_notice_days: int
    liability_cap: float | None
    auto_renew: bool
    exclusivity: bool
    review_window_days: int


@dataclass(frozen=True)
class PurchaseOrder:
    id: str
    vendor_id: str
    reference: str
    amount: float
    promised_on: date
    status: str


@dataclass(frozen=True)
class Delivery:
    id: str
    vendor_id: str
    po_id: str
    promised_on: date
    actual_on: date | None
    quantity_ordered: int
    quantity_received: int


@dataclass(frozen=True)
class QualityIssue:
    id: str
    vendor_id: str
    severity: str
    status: str
    opened_on: date
    description: str


@dataclass(frozen=True)
class SlaMetric:
    id: str
    vendor_id: str
    metric: str
    target: float
    actual: float | None
    higher_is_better: bool


@dataclass(frozen=True)
class Payment:
    id: str
    vendor_id: str
    invoice_ref: str
    amount: float
    due_on: date
    paid_on: date | None
    status: str


@dataclass(frozen=True)
class MasterData:
    as_of: date
    vendors: tuple[Vendor, ...]
    documents: tuple[Document, ...]
    certifications: tuple[Certification, ...]
    contracts: tuple[Contract, ...]
    purchase_orders: tuple[PurchaseOrder, ...]
    deliveries: tuple[Delivery, ...]
    quality_issues: tuple[QualityIssue, ...]
    slas: tuple[SlaMetric, ...]
    payments: tuple[Payment, ...]

    def vendor(self, vendor_id: str) -> Vendor:
        for vendor in self.vendors:
            if vendor.id == vendor_id:
                return vendor
        raise KeyError(vendor_id)


@dataclass(frozen=True)
class Finding:
    id: str
    agent: str
    vendor_id: str
    severity: str
    title: str
    detail: str
    recommendation: str
    evidence: dict[str, Any]


@dataclass(frozen=True)
class EmailDraft:
    to: tuple[str, ...]
    cc: tuple[str, ...]
    subject: str
    body: str
    intent: str


@dataclass(frozen=True)
class Action:
    id: str
    cycle_id: str
    finding_ids: tuple[str, ...]
    vendor_id: str
    kind: str
    status: str
    title: str
    email: EmailDraft
    model_prompt: str
    model_provider: str
    used_pretrained_model: bool
    approved_at: str | None = None


@dataclass(frozen=True)
class VendorAssessment:
    vendor_id: str
    risk_score: float
    band: str
    on_time_rate: float | None
    defect_rate: float | None
    sla_breaches: int
    compliance_gaps: int
    open_critical_issues: int
    days_to_contract_end: int | None


@dataclass(frozen=True)
class Cycle:
    id: str
    started_at: str
    as_of: date
    model_provider: str
    used_pretrained_model: bool
    summary: str
    summary_prompt: str
    agents: tuple[str, ...]
    findings: tuple[Finding, ...]
    actions: tuple[Action, ...]
    assessments: tuple[VendorAssessment, ...]
    model_note: str
