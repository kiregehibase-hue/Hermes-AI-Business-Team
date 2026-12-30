import tempfile
import unittest
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from finance.analysis import FinancialPlan, FinancialScenario
from finance.ledger import FinancialLedger
from finance.persistent_spending import PersistentSpendingGovernance
from orchestration.task_engine import Task, TaskStatus
from orchestration.task_store import TaskStore
from orchestration.worker_runner import WorkerContext


class SpendingCompletionTests(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database = Path(self.temp_dir.name) / "tasks.db"
        self.store = TaskStore(self.database)

        task = Task(
            "spend-complete-001",
            "Spending completion",
            "Test governed spending completion",
            ("testing",),
        )
        task.status = TaskStatus.ASSIGNED
        task.assigned_agent = "test-agent"
        self.store.save(task)

        self.governance = PersistentSpendingGovernance(self.store)
        self.ledger = FinancialLedger(self.store._connection)

        plan = FinancialPlan(
            currency="INR",
            initial_investment=Decimal("10000"),
            starting_cash=Decimal("50000"),
            scenarios=(
                FinancialScenario("best", 30000, 5000, 5000),
                FinancialScenario("expected", 20000, 5000, 5000),
                FinancialScenario("worst", 5000, 5000, 2500),
            ),
        )

        self.proposal = self.governance.create_proposal(
            task_id="spend-complete-001",
            purpose="Purchase business equipment",
            target="vendor-001",
            amount=Decimal("10000"),
            currency="INR",
            financial_plan=plan,
        )
        self.proposal_id = self.proposal["proposal_id"]

    def tearDown(self):
        self.store.close()
        self.temp_dir.cleanup()

    def authorize_proposal(self):
        self.governance.approve_proposal(
            self.proposal_id,
            approved_by="owner",
            reason="Reviewed financial projections",
        )

        self.governance.issue_execution_approval(self.proposal_id)

        self.store.claim_assigned_task(
            "spend-complete-001",
            lease_owner="worker-A",
            lease_seconds=300,
        )

        task = self.store.get("spend-complete-001")
        context = WorkerContext(self.store, task, "worker-A", 300)

        self.assertTrue(
            self.governance.authorize_proposal(
                context, self.proposal_id
            )
        )

    def record_expense(
        self,
        transaction_id="expense-001",
        amount=Decimal("8500"),
        currency="INR",
        source_id=None,
        entry_type="expense",
    ):
        self.ledger.record_actual(
            transaction_id=transaction_id,
            entry_type=entry_type,
            amount=amount,
            currency=currency,
            occurred_at=datetime.now(timezone.utc).isoformat(),
            evidence_ref=f"receipt://{transaction_id}",
            source_id=source_id or self.proposal_id,
            verified=True,
            notes="Test business transaction",
        )

    def test_pending_proposal_cannot_be_completed(self):
        self.record_expense()

        with self.assertRaises(ValueError):
            self.governance.complete_proposal(
                self.proposal_id, "expense-001"
            )

    def test_approved_but_unauthorized_proposal_cannot_be_completed(self):
        self.governance.approve_proposal(
            self.proposal_id,
            approved_by="owner",
            reason="Reviewed financial projections",
        )
        self.record_expense()

        with self.assertRaises(ValueError):
            self.governance.complete_proposal(
                self.proposal_id, "expense-001"
            )

    def test_missing_ledger_transaction_is_rejected(self):
        self.authorize_proposal()

        with self.assertRaises(ValueError):
            self.governance.complete_proposal(
                self.proposal_id, "missing-expense"
            )

    def test_non_expense_transaction_is_rejected(self):
        self.authorize_proposal()
        self.record_expense(entry_type="revenue")

        with self.assertRaises(ValueError):
            self.governance.complete_proposal(
                self.proposal_id, "expense-001"
            )

    def test_currency_mismatch_is_rejected(self):
        self.authorize_proposal()
        self.record_expense(currency="USD")

        with self.assertRaises(ValueError):
            self.governance.complete_proposal(
                self.proposal_id, "expense-001"
            )

    def test_wrong_proposal_source_is_rejected(self):
        self.authorize_proposal()
        self.record_expense(source_id="another-proposal")

        with self.assertRaises(ValueError):
            self.governance.complete_proposal(
                self.proposal_id, "expense-001"
            )

    def test_expense_above_approved_amount_is_rejected(self):
        self.authorize_proposal()
        self.record_expense(amount=Decimal("10000.01"))

        with self.assertRaises(ValueError):
            self.governance.complete_proposal(
                self.proposal_id, "expense-001"
            )

    def test_valid_expense_completes_proposal(self):
        self.authorize_proposal()
        self.record_expense()

        completed = self.governance.complete_proposal(
            self.proposal_id, "expense-001"
        )

        self.assertEqual(completed["status"], "COMPLETED")
        self.assertEqual(
            completed["completion_transaction_id"], "expense-001"
        )
        self.assertEqual(
            completed["completion_evidence_ref"],
            "receipt://expense-001",
        )

    def test_same_completion_retry_is_idempotent(self):
        self.authorize_proposal()
        self.record_expense()

        first = self.governance.complete_proposal(
            self.proposal_id, "expense-001"
        )
        second = self.governance.complete_proposal(
            self.proposal_id, "expense-001"
        )

        self.assertEqual(first["status"], "COMPLETED")
        self.assertEqual(second["status"], "COMPLETED")
        self.assertEqual(
            second["completion_transaction_id"], "expense-001"
        )

    def test_completed_proposal_rejects_different_transaction(self):
        self.authorize_proposal()
        self.record_expense()
        self.record_expense(transaction_id="expense-002")

        self.governance.complete_proposal(
            self.proposal_id, "expense-001"
        )

        with self.assertRaises(ValueError):
            self.governance.complete_proposal(
                self.proposal_id, "expense-002"
            )

    def test_completion_survives_database_reopen(self):
        self.authorize_proposal()
        self.record_expense()

        self.governance.complete_proposal(
            self.proposal_id, "expense-001"
        )

        self.store.close()
        self.store = TaskStore(self.database)
        self.governance = PersistentSpendingGovernance(self.store)

        restored = self.governance.get_proposal(self.proposal_id)

        self.assertEqual(restored["status"], "COMPLETED")
        self.assertEqual(
            restored["completion_transaction_id"], "expense-001"
        )
        self.assertEqual(
            restored["completion_evidence_ref"],
            "receipt://expense-001",
        )


if __name__ == "__main__":
    unittest.main()
