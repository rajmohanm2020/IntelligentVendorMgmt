from __future__ import annotations

from ivm.domain import Finding, MasterData
from ivm.metrics import primary_contract, unfavorable_terms


class ContractAgent:
    name = "contract"

    def analyze(self, data: MasterData) -> list[Finding]:
        findings: list[Finding] = []
        for vendor in data.vendors:
            contract = primary_contract(data, vendor.id)
            if contract is None:
                if vendor.status in {"active", "watch"}:
                    findings.append(
                        Finding(
                            id="",
                            agent="contract",
                            vendor_id=vendor.id,
                            severity="high",
                            title=f"{vendor.name} has no contract on file",
                            detail="An active vendor needs a current agreement before further orders.",
                            recommendation="Issue a contract before the next purchase order.",
                            evidence={"reference": None, "unfavorable": []},
                        )
                    )
                continue
            days = (contract.end_on - data.as_of).days
            reasons = unfavorable_terms(contract)
            if days > 60 and not reasons:
                continue
            if days < 0:
                severity = "critical"
                title = f"Contract {contract.reference} ended {-days} days ago"
            elif days <= 30:
                severity = "high"
                title = f"Contract {contract.reference} ends in {days} days"
            elif days <= 60:
                severity = "medium"
                title = f"Contract {contract.reference} ends in {days} days"
            else:
                severity = "medium"
                title = f"Contract {contract.reference} has unfavorable terms"
            if reasons and days <= 60:
                recommendation = (
                    "Do not let this contract auto-renew. Renegotiate the flagged terms or move volume."
                )
            elif days <= 60:
                recommendation = (
                    "Open the renewal with the business owner and confirm price, volume, and service levels."
                )
            else:
                recommendation = "Schedule a contract review to remove the flagged terms at the next amendment."
            detail = (
                f"{contract.reference} runs through {contract.end_on.isoformat()} "
                f"with annual value ${contract.annual_value:,.0f}."
            )
            if reasons:
                detail += " Unfavorable terms: " + "; ".join(reasons) + "."
            else:
                detail += (
                    " Payment terms, liability, termination notice, and renewal window are within policy."
                )
            findings.append(
                Finding(
                    id="",
                    agent="contract",
                    vendor_id=vendor.id,
                    severity=severity,
                    title=title,
                    detail=detail,
                    recommendation=recommendation,
                    evidence={
                        "reference": contract.reference,
                        "end_on": contract.end_on.isoformat(),
                        "days_to_end": days,
                        "unfavorable": reasons,
                        "auto_renew": contract.auto_renew,
                    },
                )
            )
        return findings
