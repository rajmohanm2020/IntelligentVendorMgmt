from __future__ import annotations

from ivm.domain import Finding, MasterData
from ivm.metrics import assess


class OnboardingAgent:
    name = "onboarding"

    def analyze(self, data: MasterData) -> list[Finding]:
        scored = assess(data)
        findings: list[Finding] = []
        for vendor in data.vendors:
            metrics = scored[vendor.id]
            if metrics.compliance_gaps:
                findings.append(_gap_finding(vendor.name, vendor.id, metrics.compliance_gaps))
            if metrics.cert_watches:
                findings.append(_watch_finding(vendor.name, vendor.id, metrics.cert_watches))
        return findings


def _gap_finding(name: str, vendor_id: str, gaps) -> Finding:
    return Finding(
        id="",
        agent="onboarding",
        vendor_id=vendor_id,
        severity=_gap_severity(gaps),
        title=f"{name} is not clear to onboard",
        detail="; ".join(gap.label for gap in gaps) + ".",
        recommendation="Collect the missing items and record the expiry dates before activating the vendor.",
        evidence={"gaps": [gap.label for gap in gaps]},
    )


def _gap_severity(gaps) -> str:
    for gap in gaps:
        if gap.kind == "certification" and gap.issue in {"missing", "expired", "rejected"}:
            return "high"
        lowered = gap.name.lower()
        if gap.issue in {"missing", "rejected", "expired"} and ("insurance" in lowered or "tax" in lowered):
            return "high"
    return "medium"


def _watch_finding(name: str, vendor_id: str, watches) -> Finding:
    soonest = min(watch.days for watch in watches)
    detail = " ".join(
        f"{watch.name} ({watch.issuer}) expires on {watch.expires_on.isoformat()} "
        f"({watch.days} days from the review date)."
        for watch in watches
    )
    return Finding(
        id="",
        agent="onboarding",
        vendor_id=vendor_id,
        severity="high" if soonest <= 30 else "medium",
        title=f"{watches[0].name} for {name} expires in {soonest} days",
        detail=detail,
        recommendation="Request the renewed certificate before expiry and block new awards if it lapses.",
        evidence={
            "certifications": [
                {
                    "name": watch.name,
                    "issuer": watch.issuer,
                    "days": watch.days,
                    "expires_on": watch.expires_on.isoformat(),
                }
                for watch in watches
            ]
        },
    )
