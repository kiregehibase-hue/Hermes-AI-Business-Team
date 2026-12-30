import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from orchestration.task_engine import Task, TaskStatus
from orchestration.task_store import TaskStore


class FencedCheckpointTests(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database = Path(self.temp_dir.name) / "tasks.db"
        self.store = TaskStore(self.database)

        task = Task(
            "checkpoint-001",
            "Save checkpoint",
            "Test fenced checkpoint saving",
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

    def test_current_owner_can_save_checkpoint(self):
        payload = {"step": 2, "progress": "research complete"}

        saved = self.store.save_checkpoint_for_lease(
            self.claimed.task_id,
            payload,
            "worker-a",
            self.claimed.lease_generation,
        )

        self.assertIsNotNone(saved)
        self.assertEqual(saved["task_id"], self.claimed.task_id)
        self.assertEqual(saved["checkpoint_number"], 1)
        self.assertEqual(saved["payload"], payload)

        latest = self.store.get_latest_checkpoint(self.claimed.task_id)
        self.assertEqual(latest["payload"], payload)

    def test_wrong_owner_cannot_save_checkpoint(self):
        saved = self.store.save_checkpoint_for_lease(
            self.claimed.task_id,
            {"step": 2},
            "worker-b",
            self.claimed.lease_generation,
        )

        self.assertIsNone(saved)
        self.assertIsNone(
            self.store.get_latest_checkpoint(self.claimed.task_id)
        )

    def test_wrong_generation_cannot_save_checkpoint(self):
        saved = self.store.save_checkpoint_for_lease(
            self.claimed.task_id,
            {"step": 2},
            "worker-a",
            self.claimed.lease_generation + 1,
        )

        self.assertIsNone(saved)
        self.assertIsNone(
            self.store.get_latest_checkpoint(self.claimed.task_id)
        )

    def test_expired_lease_cannot_save_checkpoint(self):
        expired_at = (
            datetime.now(timezone.utc) - timedelta(seconds=10)
        ).isoformat(timespec="microseconds")

        self.store._connection.execute(
            "UPDATE tasks SET lease_expires_at = ? WHERE task_id = ?",
            (expired_at, self.claimed.task_id),
        )
        self.store._connection.commit()

        saved = self.store.save_checkpoint_for_lease(
            self.claimed.task_id,
            {"step": 2},
            "worker-a",
            self.claimed.lease_generation,
        )

        self.assertIsNone(saved)
        self.assertIsNone(
            self.store.get_latest_checkpoint(self.claimed.task_id)
        )

    def test_invalid_payload_is_rejected(self):
        invalid_payloads = (
            None,
            [],
            "not a dictionary",
            {"invalid": object()},
            {"invalid": float("nan")},
        )

        for payload in invalid_payloads:
            with self.subTest(payload=repr(payload)):
                with self.assertRaises(ValueError):
                    self.store.save_checkpoint_for_lease(
                        self.claimed.task_id,
                        payload,
                        "worker-a",
                        self.claimed.lease_generation,
                    )

    def test_invalid_owner_is_rejected(self):
        for owner in ("", "   ", None):
            with self.subTest(owner=owner):
                with self.assertRaises(ValueError):
                    self.store.save_checkpoint_for_lease(
                        self.claimed.task_id,
                        {"step": 2},
                        owner,
                        self.claimed.lease_generation,
                    )

    def test_invalid_generation_is_rejected(self):
        for generation in (0, -1, True, 1.5, "1"):
            with self.subTest(generation=generation):
                with self.assertRaises(ValueError):
                    self.store.save_checkpoint_for_lease(
                        self.claimed.task_id,
                        {"step": 2},
                        "worker-a",
                        generation,
                    )


if __name__ == "__main__":
    unittest.main()