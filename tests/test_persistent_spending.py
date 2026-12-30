import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
import sqlite3

from finance.analysis import FinancialPlan, FinancialScenario
from finance.persistent_spending import PersistentSpendingGovernance
from orchestration.task_engine import Task
from orchestration.task_store import TaskStore


class PersistentSpendingTests(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database = Path(self.temp_dir.name) / "tasks.db"
        self.store = TaskStore(self.database)

        self.store.save(Task(
            "spend-001",
            "Spending test",
            "Test persistent spending governance",
            ("testing",),
        ))

        self.governance = PersistentSpendingGovernance(self.store)

        self.plan = FinancialPlan(
            currency="INR",
            initial_investment=Decimal("10000"),
            starting_cash=Decimal("50000"),
            scenarios=(
                FinancialScenario("best", 30000, 5000, 5000),
                FinancialScenario("expected", 20000, 5000, 5000),
                FinancialScenario("worst", 5000, 5000, 2500),
            ),
        )

    def tearDown(self):
        self.store.close()
        self.temp_dir.cleanup()

    def create(self, **overrides):
        values = {
            "task_id": "spend-001",
            "purpose": "Purchase business equipment",
            "target": "vendor-001",
            "amount": Decimal("10000"),
            "currency": "INR",
            "financial_plan": self.plan,
        }
        values.update(overrides)
        return self.governance.create_proposal(**values)

    def test_creates_persistent_pending_proposal(self):
        proposal = self.create()

        self.assertEqual(proposal["status"], "PENDING")
        self.assertEqual(proposal["task_id"], "spend-001")
        self.assertEqual(proposal["amount"], "10000")
        self.assertEqual(
            {item["scenario"] for item in proposal["projections"]["results"]},
            {"best", "expected", "worst"},
        )
        self.assertTrue(proposal["projections"]["is_projection"])

    def test_proposal_survives_store_restart(self):
        proposal = self.create()
        proposal_id = proposal["proposal_id"]

        self.store.close()
        self.store = TaskStore(self.database)
        self.governance = PersistentSpendingGovernance(self.store)

        restored = self.governance.get_proposal(proposal_id)

        self.assertEqual(restored["status"], "PENDING")
        self.assertEqual(restored["purpose"], "Purchase business equipment")
        self.assertEqual(restored["financial_plan"]["currency"], "INR")
        self.assertEqual(len(restored["financial_plan"]["scenarios"]), 3)

    def test_approval_decision_persists(self):
        proposal = self.create()

        approved = self.governance.approve_proposal(
            proposal["proposal_id"],
            approved_by="owner",
            reason="Reviewed expected return and cash flow",
        )

        self.assertEqual(approved["status"], "APPROVED")
        self.assertEqual(approved["decided_by"], "owner")

    def test_rejection_decision_persists(self):
        proposal = self.create()

        rejected = self.governance.reject_proposal(
            proposal["proposal_id"],
            rejected_by="owner",
            reason="Expected loss is unacceptable",
        )

        self.assertEqual(rejected["status"], "REJECTED")
        self.assertEqual(rejected["decision_reason"],
                         "Expected loss is unacceptable")

    def test_rejection_requires_reason(self):
        proposal = self.create()

        with self.assertRaises(ValueError):
            self.governance.reject_proposal(
                proposal["proposal_id"], "owner", " "
            )

    def test_decision_cannot_be_repeated_or_reversed(self):
        proposal = self.create()
        proposal_id = proposal["proposal_id"]

        self.governance.approve_proposal(proposal_id, "owner")

        with self.assertRaises(ValueError):
            self.governance.approve_proposal(proposal_id, "owner")

        with self.assertRaises(ValueError):
            self.governance.reject_proposal(
                proposal_id, "owner", "Change my mind"
            )

        self.assertEqual(
            self.governance.get_proposal(proposal_id)["status"],
            "APPROVED",
        )

    def test_missing_task_is_rejected_by_foreign_key(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.create(task_id="missing-task")

    def test_unknown_proposal_raises_key_error(self):
        with self.assertRaises(KeyError):
            self.governance.get_proposal("missing-proposal")


if __name__ == "__main__":
    unittest.main()
