import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from orchestration.task_engine import Task, TaskEngine, TaskStatus
from orchestration.task_store import TaskStore


class StaleTaskDetectionTests(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.store = TaskStore(Path(self.temp_dir.name) / "tasks.db")
        self.engine = TaskEngine(store=self.store)
        self.now = datetime(2026, 12, 17, 20, 0, tzinfo=timezone.utc)

    def tearDown(self):
        self.store.close()
        self.temp_dir.cleanup()

    def make_task(self, task_id, status):
        task = self.engine.create(Task(
            task_id, "Test task", "Test description", ("testing",)
        ))
        task.status = status
        task.assigned_agent = "test-agent" if status in (
            TaskStatus.ASSIGNED, TaskStatus.RUNNING
        ) else None
        task.updated_at = (
            self.now - timedelta(hours=5)
        ).isoformat()
        self.store.save(task)
        return task

    def test_old_running_task_is_detected(self):
        self.make_task("running-001", TaskStatus.RUNNING)

        result = self.engine.list_stale_tasks(14400, now=self.now)

        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["task_id"], "running-001")
        self.assertEqual(result[0]["status"], "running")
        self.assertEqual(result[0]["assigned_agent"], "test-agent")

    def test_old_assigned_task_is_detected(self):
        self.make_task("assigned-001", TaskStatus.ASSIGNED)

        result = self.engine.list_stale_tasks(14400, now=self.now)

        self.assertEqual([item["task_id"] for item in result], ["assigned-001"])

    def test_recent_task_is_not_detected(self):
        task = self.make_task("recent-001", TaskStatus.RUNNING)
        task.updated_at = (self.now - timedelta(minutes=30)).isoformat()
        self.store.save(task)

        self.assertEqual(
            self.engine.list_stale_tasks(14400, now=self.now), ()
        )

    def test_checkpoint_activity_prevents_false_stale_detection(self):
        task = self.make_task("checkpoint-001", TaskStatus.RUNNING)
        checkpoint = self.store.save_checkpoint(
            task.task_id, {"progress": 50}
        )
        checkpoint_time = datetime.fromisoformat(
            checkpoint["created_at"]
        )
        test_now = checkpoint_time + timedelta(seconds=1)

        self.assertEqual(
            self.engine.list_stale_tasks(14400, now=test_now), ()
        )

    def test_completed_and_pending_tasks_are_ignored(self):
        self.make_task("pending-001", TaskStatus.PENDING)
        self.make_task("completed-001", TaskStatus.COMPLETED)

        self.assertEqual(
            self.engine.list_stale_tasks(14400, now=self.now), ()
        )

    def test_exact_timeout_boundary_is_stale(self):
        task = self.make_task("boundary-001", TaskStatus.RUNNING)
        task.updated_at = (self.now - timedelta(seconds=14400)).isoformat()
        self.store.save(task)

        result = self.engine.list_stale_tasks(14400, now=self.now)

        self.assertEqual(len(result), 1)

    def test_invalid_timeout_is_rejected(self):
        for value in (0, -1, float("inf"), float("nan"), True):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    self.engine.list_stale_tasks(value, now=self.now)

    def test_naive_now_is_rejected(self):
        with self.assertRaises(ValueError):
            self.engine.list_stale_tasks(
                14400, now=datetime(2026, 12, 17, 20, 0)
            )

    def test_detection_does_not_change_task_state(self):
        task = self.make_task("unchanged-001", TaskStatus.RUNNING)
        before = self.store.get(task.task_id)

        self.engine.list_stale_tasks(14400, now=self.now)

        after = self.store.get(task.task_id)
        self.assertEqual(after.status, before.status)
        self.assertEqual(after.assigned_agent, before.assigned_agent)
        self.assertEqual(after.updated_at, before.updated_at)

    def test_latest_checkpoint_timestamp_is_reported(self):
        task = self.make_task("checkpoint-002", TaskStatus.RUNNING)
        checkpoint = self.store.save_checkpoint(
            task.task_id, {"progress": 10}
        )

        checkpoint_time = datetime.fromisoformat(checkpoint["created_at"])
        test_now = checkpoint_time + timedelta(minutes=5)
        result = self.engine.list_stale_tasks(1, now=test_now)

        self.assertEqual(result[0]["checkpoint_number"], 1)
        self.assertEqual(
            result[0]["last_activity_at"], checkpoint["created_at"]
        )


if __name__ == "__main__":
    unittest.main()
