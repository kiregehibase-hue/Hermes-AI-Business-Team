import tempfile
import unittest
from pathlib import Path

from orchestration.task_engine import Task, TaskEngine, TaskStatus
from orchestration.task_store import TaskStore


class TaskEngineCheckpointTests(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database = Path(self.temp_dir.name) / "tasks.db"
        self.store = TaskStore(self.database)
        self.engine = TaskEngine(store=self.store)
        self.task = self.engine.create(
            Task(
                "market-001",
                "Research demand",
                "Find market demand",
                ("market_analysis",),
            )
        )

    def tearDown(self):
        self.store.close()
        self.temp_dir.cleanup()

    def start_task(self):
        self.engine.assign(self.task.task_id, "research-agent")
        self.engine.start(self.task.task_id)

    def test_running_task_can_save_checkpoint(self):
        self.start_task()

        saved = self.engine.save_checkpoint(
            self.task.task_id,
            {"progress": 40, "stage": "research"},
        )

        self.assertEqual(saved["checkpoint_number"], 1)
        self.assertEqual(saved["payload"]["progress"], 40)

    def test_pending_task_cannot_save_checkpoint(self):
        with self.assertRaises(ValueError):
            self.engine.save_checkpoint(
                self.task.task_id, {"progress": 10}
            )

    def test_assigned_task_cannot_save_checkpoint(self):
        self.engine.assign(self.task.task_id, "research-agent")

        with self.assertRaises(ValueError):
            self.engine.save_checkpoint(
                self.task.task_id, {"progress": 10}
            )

    def test_completed_task_cannot_save_checkpoint(self):
        self.start_task()
        self.engine.complete(self.task.task_id, "Finished")

        with self.assertRaises(ValueError):
            self.engine.save_checkpoint(
                self.task.task_id, {"progress": 100}
            )

    def test_latest_checkpoint_can_be_recovered_after_engine_restart(self):
        self.start_task()
        self.engine.save_checkpoint(
            self.task.task_id, {"progress": 25}
        )
        self.engine.save_checkpoint(
            self.task.task_id, {"progress": 80}
        )

        recovered_engine = TaskEngine(store=self.store)
        latest = recovered_engine.get_latest_checkpoint(
            self.task.task_id
        )

        self.assertEqual(latest["checkpoint_number"], 2)
        self.assertEqual(latest["payload"]["progress"], 80)
        self.assertEqual(
            recovered_engine.get(self.task.task_id).status,
            TaskStatus.RUNNING,
        )

    def test_checkpoint_operations_require_persistent_storage(self):
        engine = TaskEngine()
        task = engine.create(
            Task(
                "local-001",
                "Local task",
                "Task without persistent storage",
                ("testing",),
            )
        )
        engine.assign(task.task_id, "test-agent")
        engine.start(task.task_id)

        with self.assertRaises(RuntimeError):
            engine.save_checkpoint(task.task_id, {"progress": 10})

        with self.assertRaises(RuntimeError):
            engine.get_latest_checkpoint(task.task_id)

    def test_unknown_task_checkpoint_lookup_raises_key_error(self):
        with self.assertRaises(KeyError):
            self.engine.get_latest_checkpoint("missing-task")


if __name__ == "__main__":
    unittest.main()
