import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from orchestration.task_engine import Task, TaskStatus
from orchestration.task_store import TaskStore


class ActionApprovalTests(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database = Path(self.temp_dir.name) / "tasks.db"
        self.store = TaskStore(self.database)

        task = Task(
            "approval-001",
            "Approval test",
            "Test restricted action authorization",
            ("testing",),
        )
        task.status = TaskStatus.ASSIGNED
        task.assigned_agent = "test-agent"
        self.store.save(task)

        claimed = self.store.claim_assigned_task(
            "approval-001",
            lease_owner="worker-A",
            lease_seconds=300,
        )
        self.assertIsNotNone(claimed)
        self.lease_generation = claimed.lease_generation

        self.payload = {"amount": 100, "currency": "INR"}
        self.approval_id = self.create_approval()

    def tearDown(self):
        self.store.close()
        self.temp_dir.cleanup()

    def create_approval(self, payload=None):
        return self.store.create_action_approval(
            task_id="approval-001",
            action_type="spend",
            target="vendor-001",
            payload=self.payload if payload is None else payload,
            approved_by="test-approver",
            ttl_seconds=60,
        )

    def consume(self, store=None, **overrides):
        store = store or self.store
        args = {
            "approval_id": self.approval_id,
            "task_id": "approval-001",
            "action_type": "spend",
            "target": "vendor-001",
            "payload": self.payload,
            "lease_owner": "worker-A",
            "lease_generation": self.lease_generation,
        }
        args.update(overrides)
        return store.consume_action_approval_for_lease(**args)

    def test_exact_approval_is_consumed(self):
        self.assertTrue(self.consume())

    def test_modified_payload_is_rejected(self):
        self.assertFalse(
            self.consume(payload={"amount": 1000, "currency": "INR"})
        )

    def test_modified_target_is_rejected(self):
        self.assertFalse(self.consume(target="vendor-002"))

    def test_approval_cannot_be_reused(self):
        self.assertTrue(self.consume())
        self.assertFalse(self.consume())

    def test_expired_approval_is_rejected(self):
        self.store._connection.execute(
            "UPDATE action_approvals SET expires_at = ? WHERE approval_id = ?",
            ("2000-01-01T00:00:00+00:00", self.approval_id),
        )
        self.store._connection.commit()

        self.assertFalse(self.consume())

    def test_invalid_lease_is_rejected(self):
        self.assertFalse(self.consume(lease_generation=999))

    def test_expired_worker_lease_is_rejected(self):
        self.store._connection.execute(
            "UPDATE tasks SET lease_expires_at = ? WHERE task_id = ?",
            ("2000-01-01T00:00:00+00:00", "approval-001"),
        )
        self.store._connection.commit()

        self.assertFalse(self.consume())

    def test_concurrent_consumption_succeeds_only_once(self):
        barrier = threading.Barrier(2)

        def attempt():
            with TaskStore(self.database) as other_store:
                barrier.wait()
                return self.consume(store=other_store)

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(lambda _: attempt(), range(2)))

        self.assertEqual(results.count(True), 1)
        self.assertEqual(results.count(False), 1)

    def test_approval_decisions_are_audited(self):
        self.assertFalse(self.consume(target="wrong-target"))

        row = self.store._connection.execute(
            """
            SELECT decision, reason
            FROM action_approval_events
            WHERE approval_id = ?
            ORDER BY event_id DESC
            LIMIT 1
            """,
            (self.approval_id,),
        ).fetchone()

        self.assertEqual(row["decision"], "DENIED")
        self.assertEqual(row["reason"], "target_mismatch")


if __name__ == "__main__":
    unittest.main()
