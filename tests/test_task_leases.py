import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from orchestration.task_engine import Task, TaskStatus
from orchestration.task_store import TaskStore


class TaskLeaseRenewalTests(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database = Path(self.temp_dir.name) / "tasks.db"
        self.store = TaskStore(self.database)

        task = Task(
            "lease-001",
            "Renew lease",
            "Test fenced lease renewal",
            ("testing",),
        )
        task.status = TaskStatus.ASSIGNED
        task.assigned_agent = "test-agent"
        self.store.save(task)

        self.claimed = self.store.claim_assigned_task(
            task.task_id,
            lease_owner="worker-a",
            lease_seconds=300,
        )

    def tearDown(self):
        self.store.close()
        self.temp_dir.cleanup()

    def test_current_owner_can_renew_active_lease(self):
        renewed = self.store.renew_lease(
            self.claimed.task_id,
            "worker-a",
            self.claimed.lease_generation,
            lease_seconds=600,
        )

        self.assertIsNotNone(renewed)
        self.assertEqual(renewed.status, TaskStatus.RUNNING)
        self.assertEqual(renewed.lease_owner, "worker-a")
        self.assertEqual(
            renewed.lease_generation,
            self.claimed.lease_generation,
        )
        self.assertGreater(
            datetime.fromisoformat(renewed.lease_expires_at),
            datetime.fromisoformat(self.claimed.lease_expires_at),
        )

    def test_wrong_owner_cannot_renew_lease(self):
        renewed = self.store.renew_lease(
            self.claimed.task_id,
            "worker-b",
            self.claimed.lease_generation,
        )

        self.assertIsNone(renewed)
        self.assertEqual(
            self.store.get(self.claimed.task_id).lease_owner,
            "worker-a",
        )

    def test_wrong_generation_cannot_renew_lease(self):
        renewed = self.store.renew_lease(
            self.claimed.task_id,
            "worker-a",
            self.claimed.lease_generation + 1,
        )

        self.assertIsNone(renewed)

    def test_expired_lease_cannot_be_renewed(self):
        expired_at = (
            datetime.now(timezone.utc) - timedelta(seconds=10)
        ).isoformat(timespec="microseconds")

        self.store._connection.execute(
            "UPDATE tasks SET lease_expires_at = ? WHERE task_id = ?",
            (expired_at, self.claimed.task_id),
        )
        self.store._connection.commit()

        renewed = self.store.renew_lease(
            self.claimed.task_id,
            "worker-a",
            self.claimed.lease_generation,
        )

        self.assertIsNone(renewed)

    def test_invalid_owner_is_rejected(self):
        for owner in ("", "   ", None):
            with self.subTest(owner=owner):
                with self.assertRaises(ValueError):
                    self.store.renew_lease(
                        self.claimed.task_id,
                        owner,
                        self.claimed.lease_generation,
                    )

    def test_invalid_generation_is_rejected(self):
        for generation in (0, -1, True, 1.5, "1"):
            with self.subTest(generation=generation):
                with self.assertRaises(ValueError):
                    self.store.renew_lease(
                        self.claimed.task_id,
                        "worker-a",
                        generation,
                    )

    def test_invalid_lease_duration_is_rejected(self):
        for duration in (0, -1, True, float("nan"), float("inf")):
            with self.subTest(duration=duration):
                with self.assertRaises(ValueError):
                    self.store.renew_lease(
                        self.claimed.task_id,
                        "worker-a",
                        self.claimed.lease_generation,
                        lease_seconds=duration,
                    )


if __name__ == "__main__":
    unittest.main()