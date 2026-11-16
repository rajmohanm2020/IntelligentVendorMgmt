from __future__ import annotations

from ivm.domain import Finding, MasterData
from ivm.metrics import assess, format_score


class RiskAgent:
    name = "risk"

    def analyze(self, data: MasterData) -> list[Finding]:
        scored = assess(data)
        findings: list[Finding] = []
        for vendor in data.vendors:
            if vendor.status not in {"active", "watch"}:
                continue
            metrics = scored[vendor.id]
            if metrics.band == "low":
                continue
            detail = ". ".join(metrics.drivers) + "." if metrics.drivers else (
                f"Disruption score is {format_score(metrics.score)}/100 ({metrics.band})."
            )
            recommendation = (
                "Limit new awards, confirm safety stock, and open a remediation call this week."
                if metrics.band == "high"
                else "Assign an owner and review the drivers before the next order cycle."
            )
            findings.append(
                Finding(
                    id="",
                    agent="risk",
                    vendor_id=vendor.id,
                    severity="high" if metrics.band == "high" else "medium",
                    title=f"{vendor.name} disruption score {format_score(metrics.score)}/100",
                    detail=detail,
                    recommendation=recommendation,
                    evidence={
                        "score": metrics.score,
                        "band": metrics.band,
                        "drivers": list(metrics.drivers),
                        "on_time_rate": metrics.on_time_rate,
                        "defect_rate": metrics.defect_rate,
                    },
                )
            )
        return findings
