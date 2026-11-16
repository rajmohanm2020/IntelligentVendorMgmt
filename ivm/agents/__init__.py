from ivm.agents.communication import CommunicationAgent
from ivm.agents.contracts import ContractAgent
from ivm.agents.onboarding import OnboardingAgent
from ivm.agents.performance import PerformanceAgent
from ivm.agents.procurement import ProcurementAgent
from ivm.agents.risk import RiskAgent

__all__ = [
    "CommunicationAgent",
    "ContractAgent",
    "OnboardingAgent",
    "PerformanceAgent",
    "ProcurementAgent",
    "RiskAgent",
]


def specialists():
    return [
        OnboardingAgent(),
        RiskAgent(),
        PerformanceAgent(),
        ContractAgent(),
        ProcurementAgent(),
    ]
