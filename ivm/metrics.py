from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from ivm.domain import (
    Certification,
    Contract,
    Document,
    MasterData,
    Payment,
    SlaMetric,
    Vendor,
)

REQUIRED_DOCUMENTS = ("tax_registration", "insurance_certificate", "bank_verification")
DOC_LABELS = {
    "tax_registration": "Tax registration",
    "insurance_certificate": "Insurance certificate",
    "bank_verification": "Bank verification",
}

LATE_WEIGHT = 40.0
DEFECT_WEIGHT = 15.0
DEFECT_SCALE = 5.0
QUALITY_CRITICAL = 15.0
QUALITY_OTHER = 5.0
QUALITY_CAP = 25.0
COMPLIANCE_POINT = 8.0
COMPLIANCE_CAP = 16.0
CERT_SOON_POINTS = 8.0
CERT_SOON_DAYS = 60
CONTRACT_SOON_POINTS = 10.0
CONTRACT_SOON_DAYS = 45
CONTRACT_EXPIRED_POINTS = 12.0
UNFAVORABLE_POINT = 5.0
UNFAVORABLE_CAP = 15.0
OVERDUE_POINTS = 8.0
SINGLE_SOURCE_POINTS = 6.0
HIGH_BAND = 70.0
MEDIUM_BAND = 20.0

ISSUE_TEXT = {
    "missing": "missing",
    "pending": "pending review",
    "rejected": "rejected",
    "expired": "expired",
}


@dataclass(frozen=True)
class Gap:
    kind: str
    name: str
    issue: str

    @property
    def label(self) -> str:
        return f"{self.name} is {ISSUE_TEXT.get(self.issue, self.issue)}"


@dataclass(frozen=True)
class CertWatch:
    name: str
    issuer: str
    days: int
    expires_on: date


@dataclass(frozen=True)
class SlaBreach:
    metric: str
    actual: float
    target: float
    higher_is_better: bool


@dataclass(frozen=True)
class VendorMetrics:
    vendor_id: str
    delivery_count: int
    late_count: int
    on_time_rate: float | None
    defect_rate: float | None
    sla_breaches: tuple[SlaBreach, ...]
    open_critical: int
    open_other: int
    open_issue_summaries: tuple[str, ...]
    compliance_gaps: tuple[Gap, ...]
    cert_watches: tuple[CertWatch, ...]
    days_to_cert_expiry: int | None
    days_to_contract_end: int | None
    contract_reference: str | None
    contract_end_on: date | None
    unfavorable: tuple[str, ...]
    overdue_count: int
    overdue_amount: float
    single_source: bool
    score: float
    band: str
    drivers: tuple[str, ...]
    late_po_refs: tuple[str, ...]


def format_score(score: float) -> str:
    rounded = round(score, 1)
    if rounded == int(rounded):
        return str(int(rounded))
    return f"{rounded:.1f}"


def band_for(score: float) -> str:
    if score >= HIGH_BAND:
        return "high"
    if score >= MEDIUM_BAND:
        return "medium"
    return "low"


def unfavorable_terms(contract: Contract) -> list[str]:
    reasons: list[str] = []
    if contract.payment_terms_days > 45:
        reasons.append(f"Payment terms are {contract.payment_terms_days} days")
    if contract.termination_notice_days < 30:
        reasons.append(f"Termination notice is {contract.termination_notice_days} days")
    if contract.liability_cap is None or contract.liability_cap <= 0:
        reasons.append("No liability cap")
    if contract.auto_renew and contract.review_window_days < 30:
        reasons.append("Auto-renews without a 30-day review window")
    if contract.exclusivity:
        reasons.append("Exclusivity limits alternate sourcing")
    return reasons


def assess(data: MasterData) -> dict[str, VendorMetrics]:
    active_counts: dict[str, int] = {}
    for vendor in data.vendors:
        if vendor.status == "active":
            active_counts[vendor.category] = active_counts.get(vendor.category, 0) + 1
    return {vendor.id: _one(data, vendor, active_counts) for vendor in data.vendors}


def _one(data: MasterData, vendor: Vendor, active_counts: dict[str, int]) -> VendorMetrics:
    delivery_count, late_count, on_time_rate, late_refs = _deliveries(data, vendor.id)
    slas = [row for row in data.slas if row.vendor_id == vendor.id]
    defect_rate = _defect_rate(slas)
    if on_time_rate is None:
        on_time_rate = _fallback_on_time(slas)
    breaches = _breaches(slas, on_time_rate, defect_rate)
    issues = [row for row in data.quality_issues if row.vendor_id == vendor.id and row.status == "open"]
    critical = [row for row in issues if row.severity == "critical"]
    other = [row for row in issues if row.severity != "critical"]
    gaps = tuple(_document_gaps(data, vendor.id) + _certification_gaps(data, vendor.id))
    days_to_cert, cert_watches = _cert_timing(data, vendor.id)
    contract = primary_contract(data, vendor.id)
    days_to_contract = None if contract is None else (contract.end_on - data.as_of).days
    reasons = tuple(unfavorable_terms(contract)) if contract else ()
    overdue = [row for row in data.payments if row.vendor_id == vendor.id and _is_overdue(row, data.as_of)]
    overdue_amount = sum(row.amount for row in overdue)
    single_source = vendor.status == "active" and active_counts.get(vendor.category, 0) == 1
    score, drivers = _score(
        vendor=vendor,
        on_time_rate=on_time_rate,
        delivery_count=delivery_count,
        late_count=late_count,
        defect_rate=defect_rate,
        critical_count=len(critical),
        other_count=len(other),
        critical_text=critical[0].description.rstrip(".") if len(critical) == 1 else "",
        gaps=gaps,
        days_to_cert=days_to_cert,
        cert_name=cert_watches[0].name if cert_watches else _expired_cert_name(data, vendor.id),
        days_to_contract=days_to_contract,
        contract_reference=None if contract is None else contract.reference,
        reasons=reasons,
        overdue_count=len(overdue),
        overdue_amount=overdue_amount,
        single_source=single_source,
    )
    return VendorMetrics(
        vendor_id=vendor.id,
        delivery_count=delivery_count,
        late_count=late_count,
        on_time_rate=on_time_rate,
        defect_rate=defect_rate,
        sla_breaches=tuple(breaches),
        open_critical=len(critical),
        open_other=len(other),
        open_issue_summaries=tuple(f"{row.severity}: {row.description}" for row in issues),
        compliance_gaps=gaps,
        cert_watches=tuple(cert_watches),
        days_to_cert_expiry=days_to_cert,
        days_to_contract_end=days_to_contract,
        contract_reference=None if contract is None else contract.reference,
        contract_end_on=None if contract is None else contract.end_on,
        unfavorable=reasons,
        overdue_count=len(overdue),
        overdue_amount=overdue_amount,
        single_source=single_source,
        score=score,
        band=band_for(score),
        drivers=tuple(drivers),
        late_po_refs=late_refs,
    )


def _score(
    vendor: Vendor,
    on_time_rate: float | None,
    delivery_count: int,
    late_count: int,
    defect_rate: float | None,
    critical_count: int,
    other_count: int,
    critical_text: str,
    gaps: tuple[Gap, ...],
    days_to_cert: int | None,
    cert_name: str | None,
    days_to_contract: int | None,
    contract_reference: str | None,
    reasons: tuple[str, ...],
    overdue_count: int,
    overdue_amount: float,
    single_source: bool,
) -> tuple[float, list[str]]:
    total = 0.0
    drivers: list[str] = []

    def add(points: float, text: str) -> None:
        nonlocal total
        if points <= 0:
            return
        total += points
        if points >= 1:
            drivers.append(text)

    if delivery_count and on_time_rate is not None:
        late_points = (1 - on_time_rate) * LATE_WEIGHT
        add(
            late_points,
            f"On-time delivery {on_time_rate * 100:.1f}% "
            f"({late_count} of {delivery_count} deliveries were late)",
        )
    if defect_rate is not None and defect_rate > 1:
        add(
            min(defect_rate / DEFECT_SCALE, 1) * DEFECT_WEIGHT,
            f"Defect rate {defect_rate:.1f}%",
        )
    quality_points = min(critical_count * QUALITY_CRITICAL + other_count * QUALITY_OTHER, QUALITY_CAP)
    if critical_count == 1 and quality_points >= 1:
        add(quality_points, f"1 open critical quality issue: {critical_text}")
    elif quality_points >= 1:
        add(quality_points, f"{critical_count + other_count} open quality issues")
    compliance_points = min(len(gaps) * COMPLIANCE_POINT, COMPLIANCE_CAP)
    if gaps:
        add(compliance_points, "; ".join(gap.label for gap in gaps))
    if days_to_cert is not None and cert_name and 0 <= days_to_cert <= CERT_SOON_DAYS:
        add(CERT_SOON_POINTS, f"{cert_name} expires in {days_to_cert} days")
    if days_to_contract is not None and contract_reference:
        if days_to_contract < 0:
            add(CONTRACT_EXPIRED_POINTS, f"Contract {contract_reference} ended {-days_to_contract} days ago")
        elif days_to_contract <= CONTRACT_SOON_DAYS:
            add(CONTRACT_SOON_POINTS, f"Contract {contract_reference} ends in {days_to_contract} days")
    if reasons:
        add(
            min(len(reasons) * UNFAVORABLE_POINT, UNFAVORABLE_CAP),
            "Unfavorable terms: " + "; ".join(reasons),
        )
    if overdue_count:
        add(
            OVERDUE_POINTS,
            f"{overdue_count} overdue invoice totaling ${overdue_amount:,.0f}",
        )
    if single_source:
        add(SINGLE_SOURCE_POINTS, f"Only active vendor in {vendor.category}")
    return round(min(total, 100), 1), drivers


def _deliveries(data: MasterData, vendor_id: str) -> tuple[int, int, float | None, tuple[str, ...]]:
    po_ref = {row.id: row.reference for row in data.purchase_orders}
    considered = []
    late_refs: list[str] = []
    for delivery in data.deliveries:
        if delivery.vendor_id != vendor_id:
            continue
        if delivery.actual_on is None and delivery.promised_on >= data.as_of:
            continue
        considered.append(delivery)
        if delivery.actual_on is None or delivery.actual_on > delivery.promised_on:
            late_refs.append(po_ref.get(delivery.po_id, delivery.po_id))
    if not considered:
        return 0, 0, None, ()
    late_count = len(late_refs)
    rate = (len(considered) - late_count) / len(considered)
    return len(considered), late_count, rate, tuple(late_refs)


def _defect_rate(slas: list[SlaMetric]) -> float | None:
    for sla in slas:
        if sla.metric == "defect_rate_pct":
            return sla.actual
    return None


def _fallback_on_time(slas: list[SlaMetric]) -> float | None:
    for sla in slas:
        if sla.metric == "on_time_delivery_pct" and sla.actual is not None:
            return sla.actual / 100
    return None


def _breaches(
    slas: list[SlaMetric], on_time_rate: float | None, defect_rate: float | None
) -> list[SlaBreach]:
    breaches: list[SlaBreach] = []
    for sla in slas:
        if sla.metric == "on_time_delivery_pct":
            actual = None if on_time_rate is None else round(on_time_rate * 100, 1)
        elif sla.metric == "defect_rate_pct":
            actual = defect_rate
        else:
            actual = sla.actual
        if actual is None:
            continue
        missed = actual < sla.target if sla.higher_is_better else actual > sla.target
        if missed:
            breaches.append(SlaBreach(sla.metric, float(actual), sla.target, sla.higher_is_better))
    return breaches


def _document_gaps(data: MasterData, vendor_id: str) -> list[Gap]:
    docs = [row for row in data.documents if row.vendor_id == vendor_id]
    by_type = {row.doc_type: row for row in docs}
    gaps: list[Gap] = []
    for doc_type in REQUIRED_DOCUMENTS:
        label = DOC_LABELS[doc_type]
        document = by_type.get(doc_type)
        gaps.extend(_document_gap(document, label, data.as_of))
    return gaps


def _document_gap(document: Document | None, label: str, as_of: date) -> list[Gap]:
    if document is None or document.status == "missing":
        return [Gap("document", label, "missing")]
    if document.status in {"pending", "rejected"}:
        return [Gap("document", label, document.status)]
    if document.status == "expired" or (document.expires_on is not None and document.expires_on < as_of):
        return [Gap("document", label, "expired")]
    if document.status != "valid":
        return [Gap("document", label, document.status)]
    return []


def _certification_gaps(data: MasterData, vendor_id: str) -> list[Gap]:
    certs = [row for row in data.certifications if row.vendor_id == vendor_id]
    if any(_cert_is_valid(cert, data.as_of) for cert in certs):
        return []
    if not certs:
        return [Gap("certification", "Certification of record", "missing")]
    gaps: list[Gap] = []
    for cert in certs:
        if cert.expires_on is not None and cert.expires_on < data.as_of:
            issue = "expired"
        elif cert.status == "expired":
            issue = "expired"
        elif cert.status != "valid":
            issue = cert.status
        else:
            issue = "expired"
        gaps.append(Gap("certification", cert.name, issue))
    return gaps


def _cert_is_valid(cert: Certification, as_of: date) -> bool:
    if cert.status != "valid":
        return False
    return cert.expires_on is None or cert.expires_on >= as_of


def _cert_timing(data: MasterData, vendor_id: str) -> tuple[int | None, list[CertWatch]]:
    certs = [row for row in data.certifications if row.vendor_id == vendor_id]
    valid = [cert for cert in certs if _cert_is_valid(cert, data.as_of) and cert.expires_on is not None]
    if not valid and any(_cert_is_valid(cert, data.as_of) for cert in certs):
        return None, []
    if valid:
        watches = []
        for cert in sorted(valid, key=lambda item: item.expires_on or data.as_of):
            assert cert.expires_on is not None
            days = (cert.expires_on - data.as_of).days
            if 0 <= days <= CERT_SOON_DAYS:
                watches.append(CertWatch(cert.name, cert.issuer, days, cert.expires_on))
        soonest = min(valid, key=lambda item: item.expires_on or data.as_of)
        assert soonest.expires_on is not None
        return (soonest.expires_on - data.as_of).days, watches
    expired = [cert for cert in certs if cert.expires_on is not None and cert.expires_on < data.as_of]
    if not expired:
        return None, []
    latest = max(expired, key=lambda item: item.expires_on or data.as_of)
    assert latest.expires_on is not None
    return (latest.expires_on - data.as_of).days, []


def _expired_cert_name(data: MasterData, vendor_id: str) -> str | None:
    certs = [row for row in data.certifications if row.vendor_id == vendor_id and row.expires_on]
    expired = [cert for cert in certs if cert.expires_on and cert.expires_on < data.as_of]
    if not expired:
        return None
    latest = max(expired, key=lambda item: item.expires_on or data.as_of)
    return latest.name


def primary_contract(data: MasterData, vendor_id: str) -> Contract | None:
    rows = [row for row in data.contracts if row.vendor_id == vendor_id]
    if not rows:
        return None
    return max(rows, key=lambda row: (row.end_on, row.reference))


def _is_overdue(payment: Payment, as_of: date) -> bool:
    if payment.status == "paid" or payment.paid_on is not None:
        return False
    return payment.status == "overdue" or payment.due_on < as_of

