import unittest
from decimal import Decimal

from finance.analysis import FinancialPlan, FinancialScenario
from finance.spending_governance import (
    ProposalStatus,
    SpendingGovernance,
)


class SpendingGovernanceTests(unittest.TestCase):

    def setUp(self):
        self.governance = SpendingGovernance()
        self.plan = FinancialPlan(
            currency="INR",
            initial_investment=Decimal("10000"),
            starting_cash=Decimal("50000"),
            scenarios=(
                FinancialScenario(
                    "best", 30000, 5000, 5000
                ),
                FinancialScenario(
                    "expected", 20000, 5000, 5000
                ),
                FinancialScenario(
                    "worst", 5000, 5000, 2500
                ),
            ),
        )

    def create(self, **overrides):
        values = {
            "task_id": "task-001",
            "purpose": "Purchase business equipment",
            "target": "vendor-001",
            "amount": Decimal("10000"),
            "currency": "INR",
            "financial_plan": self.plan,
        }
        values.update(overrides)
        return self.governance.create_proposal(**values)

    def test_creates_pending_proposal_with_three_scenarios(self):
        assessment = self.create()

        self.assertEqual(
            assessment.proposal.status,
            ProposalStatus.PENDING,
        )
        self.assertEqual(
            {item["scenario"] for item in assessment.projections["results"]},
            {"best", "expected", "worst"},
        )
        self.assertTrue(assessment.projections["is_projection"])
        self.assertFalse(
            assessment.projections["actual_transactions_recorded"]
        )

    def test_reports_cash_shortfall_without_automatically_rejecting(self):
        plan = FinancialPlan(
            "INR",
            Decimal("10000"),
            Decimal("5000"),
            (
                FinancialScenario("best", 30000, 5000, 5000),
                FinancialScenario("expected", 20000, 5000, 5000),
                FinancialScenario("worst", 5000, 5000, 2500),
            ),
        )

        assessment = self.create(financial_plan=plan)

        self.assertEqual(
            assessment.cash_shortfall_scenarios,
            ("best", "expected", "worst"),
        )
        self.assertEqual(
            assessment.proposal.status,
            ProposalStatus.PENDING,
        )

    def test_rejects_missing_required_scenario(self):
        plan = FinancialPlan(
            "INR",
            10000,
            50000,
            (
                FinancialScenario("best", 30000, 5000, 5000),
                FinancialScenario("expected", 20000, 5000, 5000),
            ),
        )

        with self.assertRaises(ValueError):
            self.create(financial_plan=plan)

    def test_financial_plan_rejects_duplicate_scenario_names(self):
        with self.assertRaises(ValueError):
            FinancialPlan(
                "INR",
                10000,
                50000,
                (
                    FinancialScenario("best", 30000, 5000, 5000),
                    FinancialScenario("best", 20000, 5000, 5000),
                    FinancialScenario("worst", 5000, 5000, 2500),
                ),
            )

    def test_rejects_currency_mismatch(self):
        with self.assertRaises(ValueError):
            self.create(currency="USD")

    def test_rejects_amount_mismatch(self):
        with self.assertRaises(ValueError):
            self.create(amount=12000)

    def test_rejects_invalid_amounts(self):
        for amount in (0, -1, True, "NaN", "Infinity", "invalid"):
            with self.subTest(amount=amount):
                with self.assertRaises(ValueError):
                    self.create(amount=amount)

    def test_rejects_missing_required_text(self):
        for field in ("task_id", "purpose", "target", "currency"):
            with self.subTest(field=field):
                with self.assertRaises(ValueError):
                    self.create(**{field: " "})

    def test_approval_records_decision(self):
        proposal = self.create().proposal

        approved = self.governance.approve(
            proposal,
            decided_by="owner",
            reason="Financial review completed",
        )

        self.assertEqual(approved.status, ProposalStatus.APPROVED)
        self.assertEqual(approved.decided_by, "owner")
        self.assertEqual(
            approved.decision_reason,
            "Financial review completed",
        )
        self.assertEqual(proposal.status, ProposalStatus.PENDING)

    def test_rejection_requires_reason(self):
        proposal = self.create().proposal

        rejected = self.governance.reject(
            proposal,
            decided_by="owner",
            reason="Insufficient expected return",
        )

        self.assertEqual(rejected.status, ProposalStatus.REJECTED)
        self.assertEqual(rejected.decided_by, "owner")

    def test_cannot_decide_twice(self):
        proposal = self.create().proposal
        approved = self.governance.approve(proposal, "owner")

        with self.assertRaises(ValueError):
            self.governance.reject(
                approved, "owner", "Second decision"
            )

    def test_rejection_requires_reason(self):
        proposal = self.create().proposal

        with self.assertRaises(ValueError):
            self.governance.reject(proposal, "owner", " ")

    def test_approval_requires_decision_maker(self):
        proposal = self.create().proposal

        with self.assertRaises(ValueError):
            self.governance.approve(proposal, " ")

    def test_wrong_proposal_type_is_rejected(self):
        with self.assertRaises(TypeError):
            self.governance.approve({}, "owner")


if __name__ == "__main__":
    unittest.main()


