from __future__ import annotations

from ivm.domain import Finding, MasterData, Vendor
from ivm.metrics import DEFECT_SCALE, HIGH_BAND, VendorMetrics, assess

FIT_ON_TIME = 0.45
FIT_QUALITY = 0.35
FIT_COST = 0.20
MIN_ON_TIME = 0.90
MAX_DEFECT = 1.5


class ProcurementAgent:
    name = "procurement"

    def analyze(self, data: MasterData) -> list[Finding]:
        scored = assess(data)
        findings: list[Finding] = []
        for vendor in data.vendors:
            if vendor.status not in {"active", "watch"}:
                continue
            metrics = scored[vendor.id]
            if metrics.band not in {"medium", "high"} and not metrics.sla_breaches and metrics.open_critical == 0:
                continue
            ranked = _rank(vendor, data, scored)
            if not ranked:
                findings.append(
                    Finding(
                        id="",
                        agent="procurement",
                        vendor_id=vendor.id,
                        severity="medium",
                        title=f"No qualified alternate for {vendor.name}",
                        detail=(
                            f"No other active {vendor.category} vendor currently clears on-time delivery, "
                            "quality, capacity, and compliance filters."
                        ),
                        recommendation="Open a sourcing event before the next award.",
                        evidence={"alternates": [], "incumbent_unit_price": vendor.unit_price},
                    )
                )
                continue
            best = ranked[0]
            findings.append(
                Finding(
                    id="",
                    agent="procurement",
                    vendor_id=vendor.id,
                    severity="high" if metrics.band == "high" else "medium",
                    title=f"Alternate sources for {vendor.name}",
                    detail=_detail(ranked),
                    recommendation=(
                        f"Shift new purchase orders to {best['name']} while {vendor.name} is in remediation."
                    ),
                    evidence={"alternates": ranked, "incumbent_unit_price": vendor.unit_price},
                )
            )
        return findings


def _rank(vendor: Vendor, data: MasterData, scored: dict[str, VendorMetrics]) -> list[dict]:
    peers: list[Vendor] = []
    for other in data.vendors:
        if other.id == vendor.id or other.category != vendor.category:
            continue
        if other.status != "active" or not other.capacity_available:
            continue
        metrics = scored[other.id]
        if metrics.compliance_gaps or metrics.on_time_rate is None or metrics.on_time_rate < MIN_ON_TIME:
            continue
        if metrics.defect_rate is not None and metrics.defect_rate > MAX_DEFECT:
            continue
        if metrics.score >= HIGH_BAND:
            continue
        peers.append(other)
    if not peers:
        return []
    prices = [peer.unit_price for peer in peers]
    low, high = min(prices), max(prices)
    span = high - low
    ranked = []
    for peer in peers:
        metrics = scored[peer.id]
        on_time = metrics.on_time_rate or 0.0
        cost = 1.0 if span == 0 else 1 - (peer.unit_price - low) / span
        quality = 0.5 if metrics.defect_rate is None else max(0.0, 1 - (metrics.defect_rate / DEFECT_SCALE))
        fit = on_time * FIT_ON_TIME + quality * FIT_QUALITY + cost * FIT_COST
        ranked.append(
            {
                "vendor_id": peer.id,
                "name": peer.name,
                "fit": round(fit, 3),
                "unit_price": peer.unit_price,
                "on_time_rate": on_time,
                "defect_rate": metrics.defect_rate,
            }
        )
    ranked.sort(key=lambda item: (-item["fit"], item["unit_price"], item["name"]))
    return ranked


def _detail(ranked: list[dict]) -> str:
    parts = []
    for alt in ranked:
        on_time = f"{alt['on_time_rate'] * 100:.1f}%"
        defect = "n/a" if alt["defect_rate"] is None else f"{alt['defect_rate']:.1f}%"
        parts.append(
            f"{alt['name']} fit {alt['fit'] * 100:.0f}% "
            f"(unit price {alt['unit_price']:.2f}, on-time {on_time}, defect {defect})"
        )
    return "Qualified alternates: " + "; ".join(parts) + "."
