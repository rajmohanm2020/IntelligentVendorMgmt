from __future__ import annotations

from datetime import date, timedelta

from ivm.domain import (
    Certification,
    Contract,
    Delivery,
    Document,
    MasterData,
    Payment,
    PurchaseOrder,
    QualityIssue,
    SlaMetric,
    Vendor,
)


def build_demo(as_of: date) -> MasterData:
    """Eight vendors with onboarding gaps, a disruption case, and clean alternates."""
    vendors = (
        _vendor("v-northline", "Northline Logistics", "Logistics", "active", "United States", 9.00),
        _vendor("v-harbor", "Harbor Packaging Co", "Packaging", "onboarding", "Canada", 4.50),
        _vendor("v-apex", "Apex Components", "Electronics", "active", "Mexico", 12.40),
        _vendor("v-bright", "Brightcircuit Electronics", "Electronics", "active", "United States", 13.10),
        _vendor("v-redhawk", "Redhawk Carriers", "Logistics", "active", "United States", 8.50),
        _vendor("v-summit", "Summit Freight", "Logistics", "active", "Germany", 9.40),
        _vendor("v-kelso", "Kelso Packaging", "Packaging", "active", "United States", 4.20),
        _vendor("v-orion", "Orion Safety Supply", "Raw Materials", "onboarding", "United States", 6.80),
    )
    documents: list[Document] = []
    certifications: list[Certification] = []
    contracts: list[Contract] = []
    purchase_orders: list[PurchaseOrder] = []
    deliveries: list[Delivery] = []
    slas: list[SlaMetric] = []
    for vendor in vendors:
        if vendor.id == "v-harbor":
            documents.extend(_harbor_documents(as_of))
            continue
        documents.extend(_standard_documents(vendor.id, as_of))
        if vendor.id == "v-orion":
            certifications.append(
                Certification(
                    "v-orion-soc2",
                    "v-orion",
                    "SOC 2",
                    "AICPA",
                    "expired",
                    as_of - timedelta(days=10),
                )
            )
            continue
        certifications.append(_iso(vendor.id, as_of, 20 if vendor.id == "v-apex" else 400))
    contracts.extend(
        [
            _contract("v-northline", "CTR-NL-19", as_of, 420, 900_000),
            _contract(
                "v-apex",
                "CTR-441",
                as_of,
                30,
                2_400_000,
                payment_terms_days=75,
                termination_notice_days=10,
                liability_cap=None,
                auto_renew=True,
                exclusivity=True,
                review_window_days=0,
            ),
            _contract("v-bright", "CTR-BE-12", as_of, 380, 1_800_000),
            _contract("v-redhawk", "CTR-RH-7", as_of, 200, 640_000),
            _contract("v-summit", "CTR-SF-4", as_of, 260, 710_000),
            _contract("v-kelso", "CTR-218", as_of, 18, 320_000),
        ]
    )
    _extend_flow(purchase_orders, deliveries, slas, "v-northline", "PO-NL", as_of, 8, 0, 0.2, 8)
    _extend_flow(purchase_orders, deliveries, slas, "v-apex", "PO-AX", as_of, 10, 4, 6.0, 72)
    _extend_flow(purchase_orders, deliveries, slas, "v-bright", "PO-BE", as_of, 8, 0, 0.3, 8)
    _extend_flow(purchase_orders, deliveries, slas, "v-redhawk", "PO-RH", as_of, 10, 5, 0.5, 18)
    _extend_flow(purchase_orders, deliveries, slas, "v-summit", "PO-SF", as_of, 8, 0, 0.3, 10)
    _extend_flow(purchase_orders, deliveries, slas, "v-kelso", "PO-KP", as_of, 6, 0, 0.4, 12)
    quality = (
        QualityIssue(
            "QI-204",
            "v-apex",
            "critical",
            "open",
            as_of - timedelta(days=12),
            "Solder defect on lot 441; 600 units quarantined.",
        ),
    )
    payments = (
        Payment(
            "v-redhawk-inv-88",
            "v-redhawk",
            "INV-88",
            18400,
            as_of - timedelta(days=12),
            None,
            "overdue",
        ),
    )
    return MasterData(
        as_of=as_of,
        vendors=vendors,
        documents=tuple(documents),
        certifications=tuple(certifications),
        contracts=tuple(contracts),
        purchase_orders=tuple(purchase_orders),
        deliveries=tuple(deliveries),
        quality_issues=quality,
        slas=tuple(slas),
        payments=payments,
    )


def _vendor(
    vendor_id: str,
    name: str,
    category: str,
    status: str,
    country: str,
    unit_price: float,
) -> Vendor:
    slug = vendor_id.removeprefix("v-")
    owner = category.split()[0].lower()
    return Vendor(
        id=vendor_id,
        name=name,
        category=category,
        status=status,
        country=country,
        contact_email=f"ap@{slug}.vendor.example",
        owner_email=f"{owner}.owner@enterprise.example",
        unit_price=unit_price,
        capacity_available=True,
    )


def _standard_documents(vendor_id: str, as_of: date) -> list[Document]:
    expiry = as_of + timedelta(days=365)
    return [
        Document(f"{vendor_id}-tax", vendor_id, "tax_registration", "valid", expiry),
        Document(f"{vendor_id}-ins", vendor_id, "insurance_certificate", "valid", expiry),
        Document(f"{vendor_id}-bank", vendor_id, "bank_verification", "valid", expiry),
    ]


def _harbor_documents(as_of: date) -> list[Document]:
    return [
        Document("v-harbor-tax", "v-harbor", "tax_registration", "pending", None),
        Document("v-harbor-ins", "v-harbor", "insurance_certificate", "missing", None),
        Document(
            "v-harbor-bank",
            "v-harbor",
            "bank_verification",
            "valid",
            as_of + timedelta(days=365),
        ),
    ]


def _iso(vendor_id: str, as_of: date, days: int) -> Certification:
    return Certification(
        f"{vendor_id}-iso",
        vendor_id,
        "ISO 9001",
        "BSI",
        "valid",
        as_of + timedelta(days=days),
    )


def _contract(
    vendor_id: str,
    reference: str,
    as_of: date,
    end_days: int,
    annual_value: float,
    payment_terms_days: int = 30,
    termination_notice_days: int = 60,
    liability_cap: float | None = 1_000_000,
    auto_renew: bool = False,
    exclusivity: bool = False,
    review_window_days: int = 60,
) -> Contract:
    return Contract(
        id=f"{vendor_id}-contract",
        vendor_id=vendor_id,
        title=f"{reference} master agreement",
        reference=reference,
        start_on=as_of - timedelta(days=200),
        end_on=as_of + timedelta(days=end_days),
        annual_value=annual_value,
        payment_terms_days=payment_terms_days,
        termination_notice_days=termination_notice_days,
        liability_cap=liability_cap,
        auto_renew=auto_renew,
        exclusivity=exclusivity,
        review_window_days=review_window_days,
    )


def _extend_flow(
    purchase_orders: list[PurchaseOrder],
    deliveries: list[Delivery],
    slas: list[SlaMetric],
    vendor_id: str,
    prefix: str,
    as_of: date,
    count: int,
    late_count: int,
    defect: float,
    response_hours: float,
) -> None:
    for index in range(count):
        promised = as_of - timedelta(days=14 + index * 9)
        late = index < late_count
        actual = promised + timedelta(days=5 if late else 0)
        po_id = f"{vendor_id}-po-{index + 1}"
        purchase_orders.append(
            PurchaseOrder(
                po_id,
                vendor_id,
                f"{prefix}-{index + 1:02d}",
                1000 + index * 50,
                promised,
                "received",
            )
        )
        deliveries.append(
            Delivery(
                f"{vendor_id}-del-{index + 1}",
                vendor_id,
                po_id,
                promised,
                actual,
                100,
                100,
            )
        )
    slas.extend(
        [
            SlaMetric(f"{vendor_id}-otd", vendor_id, "on_time_delivery_pct", 95, None, True),
            SlaMetric(f"{vendor_id}-def", vendor_id, "defect_rate_pct", 1.0, defect, False),
            SlaMetric(f"{vendor_id}-rsp", vendor_id, "response_time_hours", 24, response_hours, False),
        ]
    )
