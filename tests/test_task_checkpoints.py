import sqlite3
import tempfile
import unittest
from pathlib import Path

from orchestration.task_engine import Task
from orchestration.task_store import TaskStore


class TaskCheckpointTests(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database = Path(self.temp_dir.name) / "tasks.db"
        self.store = TaskStore(self.database)
        self.task = Task(
            "market-001",
            "Research demand",
            "Find market demand",
            ("market_analysis",),
        )
        self.store.save(self.task)

    def tearDown(self):
        self.store.close()
        self.temp_dir.cleanup()

    def test_save_and_load_checkpoint(self):
        saved = self.store.save_checkpoint(
            self.task.task_id,
            {"progress": 50, "stage": "research"},
        )

        loaded = self.store.get_latest_checkpoint(self.task.task_id)

        self.assertEqual(saved["checkpoint_number"], 1)
        self.assertEqual(loaded["payload"]["progress"], 50)
        self.assertEqual(loaded["payload"]["stage"], "research")

    def test_checkpoint_numbers_are_sequential(self):
        first = self.store.save_checkpoint(
            self.task.task_id, {"progress": 25}
        )
        second = self.store.save_checkpoint(
            self.task.task_id, {"progress": 75}
        )

        self.assertEqual(first["checkpoint_number"], 1)
        self.assertEqual(second["checkpoint_number"], 2)

        latest = self.store.get_latest_checkpoint(self.task.task_id)
        self.assertEqual(latest["payload"]["progress"], 75)

    def test_checkpoint_survives_database_reopen(self):
        self.store.save_checkpoint(
            self.task.task_id, {"progress": 75}
        )
        self.store.close()
        self.store = TaskStore(self.database)

        loaded = self.store.get_latest_checkpoint(self.task.task_id)
        self.assertEqual(loaded["payload"]["progress"], 75)

    def test_invalid_payload_is_rejected(self):
        with self.assertRaises(ValueError):
            self.store.save_checkpoint(
                self.task.task_id, {"value": float("nan")}
            )

        with self.assertRaises(ValueError):
            self.store.save_checkpoint(
                self.task.task_id, "not a dictionary"
            )

        with self.assertRaises(ValueError):
            self.store.save_checkpoint(
                self.task.task_id, {"value": object()}
            )

    def test_unknown_task_checkpoint_is_rejected(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.save_checkpoint(
                "missing-task", {"progress": 1}
            )

    def test_missing_checkpoint_returns_none(self):
        self.assertIsNone(
            self.store.get_latest_checkpoint(self.task.task_id)
        )


if __name__ == "__main__":
    unittest.main()
