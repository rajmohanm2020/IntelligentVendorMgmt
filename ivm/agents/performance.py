from __future__ import annotations

from ivm.domain import Finding, MasterData
from ivm.metrics import SlaBreach, VendorMetrics, assess


class PerformanceAgent:
    name = "performance"

    def analyze(self, data: MasterData) -> list[Finding]:
        scored = assess(data)
        findings: list[Finding] = []
        for vendor in data.vendors:
            if vendor.status not in {"active", "watch"}:
                continue
            metrics = scored[vendor.id]
            if not metrics.sla_breaches and not metrics.open_issue_summaries:
                continue
            if metrics.open_critical:
                severity = "critical"
            elif metrics.sla_breaches:
                severity = "high"
            else:
                severity = "medium"
            if metrics.sla_breaches and metrics.open_critical:
                title = f"{vendor.name} missed its SLA and has a critical quality issue"
            elif metrics.sla_breaches:
                title = f"{vendor.name} is outside its service levels"
            else:
                title = f"{vendor.name} has open quality issues"
            recommendation = (
                "Stop new releases, confirm containment on the open quality issue, and agree a dated recovery plan."
                if severity == "critical"
                else "Ask the vendor for a dated recovery plan before the next order is placed."
            )
            findings.append(
                Finding(
                    id="",
                    agent="performance",
                    vendor_id=vendor.id,
                    severity=severity,
                    title=title,
                    detail=_detail(metrics),
                    recommendation=recommendation,
                    evidence={
                        "breaches": [
                            {"metric": item.metric, "actual": item.actual, "target": item.target}
                            for item in metrics.sla_breaches
                        ],
                        "open_issues": list(metrics.open_issue_summaries),
                        "late_purchase_orders": list(metrics.late_po_refs),
                    },
                )
            )
        return findings


def _detail(metrics: VendorMetrics) -> str:
    sentences = [_breach_sentence(metrics, breach) for breach in metrics.sla_breaches]
    for summary in metrics.open_issue_summaries:
        sentences.append(summary if summary.endswith(".") else f"{summary}.")
    return " ".join(sentences)


def _breach_sentence(metrics: VendorMetrics, breach: SlaBreach) -> str:
    if breach.metric == "on_time_delivery_pct":
        sentence = (
            f"On-time delivery is {breach.actual:.1f}% against a {breach.target:.0f}% target "
            f"({metrics.late_count} of {metrics.delivery_count} deliveries were late)."
        )
        if metrics.late_po_refs:
            shown = ", ".join(metrics.late_po_refs[:5])
            extra = "" if len(metrics.late_po_refs) <= 5 else f" and {len(metrics.late_po_refs) - 5} more"
            sentence += f" Late orders: {shown}{extra}."
        return sentence
    if breach.metric == "defect_rate_pct":
        return f"Defect rate is {breach.actual:.1f}% against a {breach.target:.1f}% target."
    if breach.metric == "response_time_hours":
        return (
            f"Response time is {breach.actual:.0f} hours against a {breach.target:.0f} hour target."
        )
    return f"{breach.metric} is {breach.actual} against a target of {breach.target}."
