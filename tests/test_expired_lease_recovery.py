import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from orchestration.task_engine import Task, TaskStatus
from orchestration.task_store import TaskStore


class ExpiredLeaseRecoveryTests(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.store = TaskStore(Path(self.temp_dir.name) / "tasks.db")
        self.now = datetime(2026, 12, 18, 20, 0, tzinfo=timezone.utc)

    def tearDown(self):
        self.store.close()
        self.temp_dir.cleanup()

    def make_claimed_task(self, task_id, max_retries=2):
        task = Task(
            task_id,
            "Recovery test",
            "Test expired lease recovery",
            ("testing",),
            max_retries=max_retries,
        )
        task.status = TaskStatus.ASSIGNED
        task.assigned_agent = "test-agent"
        self.store.save(task)

        claimed = self.store.claim_assigned_task(
            task_id,
            lease_owner="worker-a",
            lease_seconds=300,
        )
        self.assertIsNotNone(claimed)

        future_expiry = (
            self.now + timedelta(minutes=5)
        ).isoformat(timespec="microseconds")

        self.store._connection.execute(
            "UPDATE tasks SET lease_expires_at = ? WHERE task_id = ?",
            (future_expiry, task_id),
        )
        self.store._connection.commit()

        return self.store.get(task_id)

    def expire_lease(self, task_id, expiry=None):
        if expiry is None:
            expiry = self.now - timedelta(seconds=1)

        self.store._connection.execute(
            "UPDATE tasks SET lease_expires_at = ? WHERE task_id = ?",
            (expiry.isoformat(timespec="microseconds"), task_id),
        )
        self.store._connection.commit()

    def test_expired_lease_returns_task_to_pending(self):
        claimed = self.make_claimed_task("recover-001")
        self.expire_lease(claimed.task_id)

        recovered = self.store.recover_expired_leases(now=self.now)

        self.assertEqual(len(recovered), 1)
        self.assertEqual(recovered[0].status, TaskStatus.PENDING)
        self.assertEqual(
            recovered[0].last_error,
            "Worker lease expired; task recovered",
        )

    def test_exhausted_retries_mark_task_failed(self):
        claimed = self.make_claimed_task("recover-002", max_retries=0)
        self.expire_lease(claimed.task_id)

        recovered = self.store.recover_expired_leases(now=self.now)

        self.assertEqual(len(recovered), 1)
        self.assertEqual(recovered[0].status, TaskStatus.FAILED)

    def test_recovery_clears_worker_ownership(self):
        claimed = self.make_claimed_task("recover-003")
        self.expire_lease(claimed.task_id)

        recovered = self.store.recover_expired_leases(now=self.now)
        task = recovered[0]

        self.assertIsNone(task.assigned_agent)
        self.assertIsNone(task.lease_owner)
        self.assertIsNone(task.lease_expires_at)

    def test_recovery_preserves_lease_generation(self):
        claimed = self.make_claimed_task("recover-004")
        self.expire_lease(claimed.task_id)

        recovered = self.store.recover_expired_leases(now=self.now)

        self.assertEqual(
            recovered[0].lease_generation,
            claimed.lease_generation,
        )

    def test_nonexpired_lease_is_not_recovered(self):
        claimed = self.make_claimed_task("recover-005")

        recovered = self.store.recover_expired_leases(now=self.now)

        self.assertEqual(recovered, ())
        self.assertEqual(
            self.store.get(claimed.task_id).status,
            TaskStatus.RUNNING,
        )

    def test_legacy_running_task_without_owner_is_ignored(self):
        task = Task(
            "recover-006",
            "Legacy task",
            "No fenced lease",
            ("testing",),
        )
        task.status = TaskStatus.RUNNING
        self.store.save(task)

        recovered = self.store.recover_expired_leases(now=self.now)

        self.assertEqual(recovered, ())
        self.assertEqual(
            self.store.get(task.task_id).status,
            TaskStatus.RUNNING,
        )

    def test_exact_expiry_boundary_is_recovered(self):
        claimed = self.make_claimed_task("recover-007")
        self.expire_lease(claimed.task_id, expiry=self.now)

        recovered = self.store.recover_expired_leases(now=self.now)

        self.assertEqual(len(recovered), 1)

    def test_naive_now_is_rejected(self):
        with self.assertRaises(ValueError):
            self.store.recover_expired_leases(
                now=datetime(2026, 12, 18, 20, 0)
            )

    def test_non_datetime_now_is_rejected(self):
        with self.assertRaises(TypeError):
            self.store.recover_expired_leases(now="2026-12-18")

    def test_non_utc_aware_now_is_normalized(self):
        claimed = self.make_claimed_task("recover-008")
        self.expire_lease(claimed.task_id)

        local_offset = timezone(timedelta(hours=5, minutes=30))
        local_now = self.now.astimezone(local_offset)

        recovered = self.store.recover_expired_leases(now=local_now)

        self.assertEqual(len(recovered), 1)
        self.assertEqual(recovered[0].status, TaskStatus.PENDING)

    def test_recovery_returns_empty_tuple_when_nothing_expired(self):
        self.make_claimed_task("recover-009")

        recovered = self.store.recover_expired_leases(now=self.now)

        self.assertIsInstance(recovered, tuple)
        self.assertEqual(recovered, ())


if __name__ == "__main__":
    unittest.main()