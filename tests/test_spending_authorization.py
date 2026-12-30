import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from finance.analysis import FinancialPlan, FinancialScenario
from finance.persistent_spending import PersistentSpendingGovernance
from orchestration.task_engine import Task, TaskStatus
from orchestration.task_store import TaskStore
from orchestration.worker_runner import WorkerContext


class SpendingAuthorizationTests(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database = Path(self.temp_dir.name) / "tasks.db"
        self.store = TaskStore(self.database)

        task = Task(
            "spend-auth-001",
            "Spending authorization",
            "Test governed spending authorization",
            ("testing",),
        )
        task.status = TaskStatus.ASSIGNED
        task.assigned_agent = "test-agent"
        self.store.save(task)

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

        self.proposal = self.governance.create_proposal(
            task_id="spend-auth-001",
            purpose="Purchase business equipment",
            target="vendor-001",
            amount=Decimal("10000"),
            currency="INR",
            financial_plan=self.plan,
        )

    def tearDown(self):
        self.store.close()
        self.temp_dir.cleanup()

    def approve(self):
        return self.governance.approve_proposal(
            self.proposal["proposal_id"],
            approved_by="owner",
            reason="Reviewed financial projections",
        )

    def test_pending_proposal_cannot_issue_execution_approval(self):
        with self.assertRaises(ValueError):
            self.governance.issue_execution_approval(
                self.proposal["proposal_id"]
            )

    def test_approved_proposal_issues_execution_approval(self):
        self.approve()

        approval_id = self.governance.issue_execution_approval(
            self.proposal["proposal_id"]
        )

        self.assertIsInstance(approval_id, str)
        self.assertTrue(approval_id)

        restored = self.governance.get_proposal(
            self.proposal["proposal_id"]
        )
        self.assertEqual(restored["approval_id"], approval_id)

    def test_recovers_committed_unlinked_approval_after_interruption(self):
        self.approve()

        proposal_id = self.proposal["proposal_id"]
        proposal = self.governance.get_proposal(proposal_id)
        payload = self.governance._approval_payload(proposal)

        orphaned_id = self.store.create_action_approval(
            task_id=proposal["task_id"],
            action_type="spend",
            target=proposal["target"],
            payload=payload,
            approved_by=proposal["decided_by"],
            ttl_seconds=900,
        )

        self.assertIsNone(
            self.governance.get_proposal(proposal_id)["approval_id"]
        )

        recovered_id = self.governance.issue_execution_approval(proposal_id)

        self.assertEqual(recovered_id, orphaned_id)
        self.assertEqual(
            self.governance.get_proposal(proposal_id)["approval_id"],
            orphaned_id,
        )

        self.assertEqual(
            self.governance.issue_execution_approval(proposal_id),
            orphaned_id,
        )

        rows = self.store._connection.execute(
            """
            SELECT COUNT(*) AS total
            FROM action_approvals
            WHERE task_id = ? AND action_type = 'spend'
            """,
            (proposal["task_id"],),
        ).fetchone()

        self.assertEqual(rows["total"], 1)

    def test_expired_unlinked_approval_is_not_replaced(self):
        self.approve()
        proposal = self.governance.get_proposal(
            self.proposal["proposal_id"]
        )
        approval_id = self.store.create_action_approval(
            task_id=proposal["task_id"],
            action_type="spend",
            target=proposal["target"],
            payload=self.governance._approval_payload(proposal),
            approved_by=proposal["decided_by"],
            ttl_seconds=900,
        )
        self.store._connection.execute(
            "UPDATE action_approvals SET expires_at = 0 WHERE approval_id = ?",
            (approval_id,),
        )

        with self.assertRaisesRegex(ValueError, "expired or consumed"):
            self.governance.issue_execution_approval(
                self.proposal["proposal_id"]
            )

        restored = self.governance.get_proposal(
            self.proposal["proposal_id"]
        )
        self.assertIsNone(restored["approval_id"])

        count = self.store._connection.execute(
            "SELECT COUNT(*) FROM action_approvals WHERE task_id = ?",
            (proposal["task_id"],),
        ).fetchone()[0]
        self.assertEqual(count, 1)

    def test_consumed_unlinked_approval_is_not_replaced(self):
        self.approve()
        proposal = self.governance.get_proposal(
            self.proposal["proposal_id"]
        )
        approval_id = self.store.create_action_approval(
            task_id=proposal["task_id"],
            action_type="spend",
            target=proposal["target"],
            payload=self.governance._approval_payload(proposal),
            approved_by=proposal["decided_by"],
            ttl_seconds=900,
        )
        self.store._connection.execute(
            "UPDATE action_approvals SET consumed_at = 1 WHERE approval_id = ?",
            (approval_id,),
        )

        with self.assertRaisesRegex(ValueError, "expired or consumed"):
            self.governance.issue_execution_approval(
                self.proposal["proposal_id"]
            )

        restored = self.governance.get_proposal(
            self.proposal["proposal_id"]
        )
        self.assertIsNone(restored["approval_id"])

        count = self.store._connection.execute(
            "SELECT COUNT(*) FROM action_approvals WHERE task_id = ?",
            (proposal["task_id"],),
        ).fetchone()[0]
        self.assertEqual(count, 1)

    def test_repeated_issuance_reuses_same_approval(self):
        self.approve()

        first = self.governance.issue_execution_approval(
            self.proposal["proposal_id"]
        )
        second = self.governance.issue_execution_approval(
            self.proposal["proposal_id"]
        )

        self.assertEqual(first, second)

        rows = self.store._connection.execute(
            """
            SELECT COUNT(*) AS total
            FROM action_approvals
            WHERE task_id = ?
              AND action_type = 'spend'
            """,
            ("spend-auth-001",),
        ).fetchone()

        self.assertEqual(rows["total"], 1)

    def test_worker_authorizes_exact_approved_proposal(self):
        self.approve()
        self.store.claim_assigned_task(
            "spend-auth-001",
            lease_owner="worker-A",
            lease_seconds=300,
        )
        task = self.store.get("spend-auth-001")
        context = WorkerContext(
            self.store, task, "worker-A", 300
        )

        self.governance.issue_execution_approval(
            self.proposal["proposal_id"]
        )

        self.assertTrue(
            self.governance.authorize_proposal(
                context, self.proposal["proposal_id"]
            )
        )

    def test_consumed_approval_cannot_be_reused(self):
        self.approve()
        self.store.claim_assigned_task(
            "spend-auth-001",
            lease_owner="worker-A",
            lease_seconds=300,
        )
        task = self.store.get("spend-auth-001")
        context = WorkerContext(
            self.store, task, "worker-A", 300
        )

        self.governance.issue_execution_approval(
            self.proposal["proposal_id"]
        )

        self.assertTrue(
            self.governance.authorize_proposal(
                context, self.proposal["proposal_id"]
            )
        )

        with self.assertRaises(ValueError):
            self.governance.authorize_proposal(
                context, self.proposal["proposal_id"]
            )

    def test_reconcile_consumed_approval_after_interruption(self):
        self.approve()

        approval_id = self.governance.issue_execution_approval(
            self.proposal["proposal_id"]
        )

        self.store.claim_assigned_task(
            "spend-auth-001",
            lease_owner="worker-A",
            lease_seconds=300,
        )
        task = self.store.get("spend-auth-001")
        context = WorkerContext(self.store, task, "worker-A", 300)

        payload = self.governance._approval_payload(
            self.governance.get_proposal(self.proposal["proposal_id"])
        )

        self.assertTrue(
            context.authorize_action(
                approval_id,
                "spend",
                "vendor-001",
                payload,
            )
        )

        # Simulate interruption: approval consumed, proposal not updated.
        interrupted = self.governance.get_proposal(
            self.proposal["proposal_id"]
        )
        self.assertEqual(interrupted["status"], "APPROVED")

        recovered = self.governance.reconcile_proposal_authorization(
            self.proposal["proposal_id"]
        )

        self.assertEqual(
            recovered["status"],
            "EXECUTION_AUTHORIZED",
        )
        self.assertEqual(recovered["approval_id"], approval_id)
    def test_reconcile_consumed_approval_after_store_restart(self):
        self.approve()

        approval_id = self.governance.issue_execution_approval(
            self.proposal["proposal_id"]
        )

        self.store.claim_assigned_task(
            "spend-auth-001",
            lease_owner="worker-A",
            lease_seconds=300,
        )
        task = self.store.get("spend-auth-001")
        context = WorkerContext(self.store, task, "worker-A", 300)

        payload = self.governance._approval_payload(
            self.governance.get_proposal(self.proposal["proposal_id"])
        )

        self.assertTrue(
            context.authorize_action(
                approval_id,
                "spend",
                "vendor-001",
                payload,
            )
        )

        # Simulate process shutdown and a fresh database connection.
        self.store.close()
        self.store = TaskStore(self.database)
        self.governance = PersistentSpendingGovernance(self.store)

        recovered = self.governance.reconcile_proposal_authorization(
            self.proposal["proposal_id"]
        )

        self.assertEqual(
            recovered["status"],
            "EXECUTION_AUTHORIZED",
        )
        self.assertEqual(recovered["approval_id"], approval_id)


    def test_rejected_proposal_cannot_issue_execution_approval(self):
        self.governance.reject_proposal(
            self.proposal["proposal_id"],
            rejected_by="owner",
            reason="Risk exceeds acceptable threshold",
        )

        with self.assertRaises(ValueError):
            self.governance.issue_execution_approval(
                self.proposal["proposal_id"]
            )

        count = self.store._connection.execute(
            "SELECT COUNT(*) FROM action_approvals WHERE task_id = ?",
            ("spend-auth-001",),
        ).fetchone()[0]

        self.assertEqual(count, 0)


if __name__ == "__main__":
    unittest.main()


