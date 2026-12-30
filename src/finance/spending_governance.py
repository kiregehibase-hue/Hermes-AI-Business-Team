from dataclasses import dataclass, replace
from decimal import Decimal, InvalidOperation
from enum import Enum
from uuid import uuid4

from finance.analysis import (
    FinancialPlan,
    analyze_financial_plan,
)


class ProposalStatus(str, Enum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


@dataclass(frozen=True)
class SpendingProposal:
    proposal_id: str
    task_id: str
    purpose: str
    target: str
    amount: Decimal
    currency: str
    financial_plan: FinancialPlan
    status: ProposalStatus = ProposalStatus.PENDING
    decided_by: str | None = None
    decision_reason: str | None = None


@dataclass(frozen=True)
class SpendingAssessment:
    proposal: SpendingProposal
    projections: dict
    cash_shortfall_scenarios: tuple[str, ...]


class SpendingGovernance:

    REQUIRED_SCENARIOS = {"best", "expected", "worst"}

    @staticmethod
    def _required_text(value, field):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field} must be a non-empty string")
        return value.strip()

    @staticmethod
    def _positive_amount(value):
        if isinstance(value, bool):
            raise ValueError("amount must be a positive finite number")

        try:
            amount = Decimal(str(value))
        except (InvalidOperation, TypeError, ValueError):
            raise ValueError("amount must be a positive finite number") from None

        if not amount.is_finite() or amount <= 0:
            raise ValueError("amount must be a positive finite number")

        return amount

    def create_proposal(
        self,
        task_id,
        purpose,
        target,
        amount,
        currency,
        financial_plan,
    ):
        task_id = self._required_text(task_id, "task_id")
        purpose = self._required_text(purpose, "purpose")
        target = self._required_text(target, "target")
        currency = self._required_text(currency, "currency").upper()
        amount = self._positive_amount(amount)

        if len(currency) != 3 or not currency.isalpha():
            raise ValueError("currency must be a three-letter code")

        if not isinstance(financial_plan, FinancialPlan):
            raise TypeError("financial_plan must be a FinancialPlan")

        if financial_plan.currency.upper() != currency:
            raise ValueError("proposal and financial plan currencies must match")

        plan_investment = self._positive_amount(
            financial_plan.initial_investment
        )
        if amount != plan_investment:
            raise ValueError(
                "proposal amount must match financial plan initial_investment"
            )

        scenario_names = [
            scenario.name.strip().lower()
            for scenario in financial_plan.scenarios
        ]

        if (
            len(scenario_names) != 3
            or set(scenario_names) != self.REQUIRED_SCENARIOS
        ):
            raise ValueError(
                "financial plan must contain exactly best, expected, "
                "and worst scenarios"
            )

        projections = analyze_financial_plan(financial_plan)

        shortfalls = tuple(
            result["scenario"]
            for result in projections["results"]
            if result["cash_available_after_investment"] < 0
        )

        proposal = SpendingProposal(
            proposal_id=str(uuid4()),
            task_id=task_id,
            purpose=purpose,
            target=target,
            amount=amount,
            currency=currency,
            financial_plan=financial_plan,
        )

        return SpendingAssessment(
            proposal=proposal,
            projections=projections,
            cash_shortfall_scenarios=shortfalls,
        )

    @staticmethod
    def approve(proposal, decided_by, reason=None):
        SpendingGovernance._require_pending(proposal)
        decided_by = SpendingGovernance._required_text(
            decided_by, "decided_by"
        )

        if reason is not None:
            reason = SpendingGovernance._required_text(reason, "reason")

        return replace(
            proposal,
            status=ProposalStatus.APPROVED,
            decided_by=decided_by,
            decision_reason=reason,
        )

    @staticmethod
    def reject(proposal, decided_by, reason):
        SpendingGovernance._require_pending(proposal)
        decided_by = SpendingGovernance._required_text(
            decided_by, "decided_by"
        )
        reason = SpendingGovernance._required_text(reason, "reason")

        return replace(
            proposal,
            status=ProposalStatus.REJECTED,
            decided_by=decided_by,
            decision_reason=reason,
        )

    @staticmethod
    def _require_pending(proposal):
        if not isinstance(proposal, SpendingProposal):
            raise TypeError("proposal must be a SpendingProposal")

        if proposal.status is not ProposalStatus.PENDING:
            raise ValueError("only pending proposals can receive a decision")

