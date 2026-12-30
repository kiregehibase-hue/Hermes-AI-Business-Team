import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from orchestration.task_engine import Task, TaskEngine, TaskStatus
from orchestration.task_store import TaskStore


class FencedFinalizationTests(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database = Path(self.temp_dir.name) / "tasks.db"
        self.store = TaskStore(self.database)

        task = Task(
            "finalize-001",
            "Test finalization",
            "Test fenced completion and failure",
            ("testing",),
        )
        task.status = TaskStatus.ASSIGNED
        task.assigned_agent = "test-agent"
        self.store.save(task)

        self.engine = TaskEngine(store=self.store)
        self.claimed = self.store.claim_assigned_task(
            task.task_id,
            lease_owner="worker-a",
            lease_seconds=300,
        )

    def tearDown(self):
        self.store.close()
        self.temp_dir.cleanup()

    def expire_lease(self):
        expired_at = (
            datetime.now(timezone.utc) - timedelta(seconds=10)
        ).isoformat(timespec="microseconds")

        self.store._connection.execute(
            "UPDATE tasks SET lease_expires_at = ? WHERE task_id = ?",
            (expired_at, self.claimed.task_id),
        )
        self.store._connection.commit()

    def test_current_owner_can_complete(self):
        completed = self.engine.complete_for_lease(
            self.claimed.task_id,
            "Research complete",
            "worker-a",
            self.claimed.lease_generation,
        )

        self.assertIsNotNone(completed)
        self.assertEqual(completed.status, TaskStatus.COMPLETED)
        self.assertEqual(completed.result, "Research complete")
        self.assertIsNone(completed.last_error)
        self.assertIsNone(completed.lease_owner)
        self.assertIsNone(completed.lease_expires_at)
        self.assertEqual(
            completed.lease_generation,
            self.claimed.lease_generation,
        )
        self.assertEqual(
            self.store.get(self.claimed.task_id).status,
            TaskStatus.COMPLETED,
        )

    def test_wrong_owner_cannot_complete(self):
        result = self.engine.complete_for_lease(
            self.claimed.task_id,
            "Unauthorized result",
            "worker-b",
            self.claimed.lease_generation,
        )

        self.assertIsNone(result)
        current = self.store.get(self.claimed.task_id)
        self.assertEqual(current.status, TaskStatus.RUNNING)
        self.assertEqual(current.lease_owner, "worker-a")
        self.assertIsNone(current.result)

    def test_wrong_generation_cannot_complete(self):
        result = self.engine.complete_for_lease(
            self.claimed.task_id,
            "Stale result",
            "worker-a",
            self.claimed.lease_generation + 1,
        )

        self.assertIsNone(result)
        self.assertEqual(
            self.store.get(self.claimed.task_id).status,
            TaskStatus.RUNNING,
        )

    def test_expired_lease_cannot_complete(self):
        self.expire_lease()

        result = self.engine.complete_for_lease(
            self.claimed.task_id,
            "Late result",
            "worker-a",
            self.claimed.lease_generation,
        )

        self.assertIsNone(result)
        self.assertEqual(
            self.store.get(self.claimed.task_id).status,
            TaskStatus.RUNNING,
        )

    def test_current_owner_can_fail_and_retry(self):
        failed = self.engine.fail_for_lease(
            self.claimed.task_id,
            "Temporary failure",
            "worker-a",
            self.claimed.lease_generation,
        )

        self.assertIsNotNone(failed)
        self.assertEqual(failed.status, TaskStatus.PENDING)
        self.assertEqual(failed.last_error, "Temporary failure")
        self.assertIsNone(failed.assigned_agent)
        self.assertIsNone(failed.lease_owner)
        self.assertIsNone(failed.lease_expires_at)
        self.assertEqual(
            failed.lease_generation,
            self.claimed.lease_generation,
        )

    def test_failure_exhausting_retries_becomes_terminal(self):
        self.store._connection.execute(
            "UPDATE tasks SET max_retries = 0 WHERE task_id = ?",
            (self.claimed.task_id,),
        )
        self.store._connection.commit()

        failed = self.store.fail_task_for_lease(
            self.claimed.task_id,
            "Retries exhausted",
            "worker-a",
            self.claimed.lease_generation,
        )

        self.assertIsNotNone(failed)
        self.assertEqual(failed.status, TaskStatus.FAILED)
        self.assertEqual(failed.last_error, "Retries exhausted")

    def test_wrong_owner_cannot_fail(self):
        result = self.engine.fail_for_lease(
            self.claimed.task_id,
            "Unauthorized failure",
            "worker-b",
            self.claimed.lease_generation,
        )

        self.assertIsNone(result)
        current = self.store.get(self.claimed.task_id)
        self.assertEqual(current.status, TaskStatus.RUNNING)
        self.assertEqual(current.lease_owner, "worker-a")
        self.assertIsNone(current.last_error)

    def test_wrong_generation_cannot_fail(self):
        result = self.engine.fail_for_lease(
            self.claimed.task_id,
            "Stale failure",
            "worker-a",
            self.claimed.lease_generation + 1,
        )

        self.assertIsNone(result)
        self.assertEqual(
            self.store.get(self.claimed.task_id).status,
            TaskStatus.RUNNING,
        )

    def test_expired_lease_cannot_fail(self):
        self.expire_lease()

        result = self.engine.fail_for_lease(
            self.claimed.task_id,
            "Late failure",
            "worker-a",
            self.claimed.lease_generation,
        )

        self.assertIsNone(result)
        self.assertEqual(
            self.store.get(self.claimed.task_id).status,
            TaskStatus.RUNNING,
        )

    def test_old_worker_cannot_finalize_after_reclaim(self):
        old_generation = self.claimed.lease_generation
        expired_at = (
            datetime.now(timezone.utc) - timedelta(seconds=10)
        ).isoformat(timespec="microseconds")

        self.store._connection.execute(
            """
            UPDATE tasks
            SET status = ?,
                lease_owner = NULL,
                lease_expires_at = ?,
                assigned_agent = ?
            WHERE task_id = ?
            """,
            (
                TaskStatus.ASSIGNED.value,
                expired_at,
                "test-agent",
                self.claimed.task_id,
            ),
        )
        self.store._connection.commit()

        new_claim = self.store.claim_assigned_task(
            self.claimed.task_id,
            lease_owner="worker-b",
            lease_seconds=300,
        )

        self.assertIsNotNone(new_claim)
        self.assertGreater(new_claim.lease_generation, old_generation)
        self.assertEqual(new_claim.lease_owner, "worker-b")

        old_completion = self.store.complete_task_for_lease(
            self.claimed.task_id,
            "Old worker result",
            "worker-a",
            old_generation,
        )
        old_failure = self.store.fail_task_for_lease(
            self.claimed.task_id,
            "Old worker failure",
            "worker-a",
            old_generation,
        )

        self.assertIsNone(old_completion)
        self.assertIsNone(old_failure)

        current = self.store.get(self.claimed.task_id)
        self.assertEqual(current.status, TaskStatus.RUNNING)
        self.assertEqual(current.lease_owner, "worker-b")
        self.assertEqual(current.lease_generation, new_claim.lease_generation)
        self.assertIsNone(current.result)
        self.assertIsNone(current.last_error)

    def test_invalid_completion_inputs_are_rejected(self):
        invalid_generations = (0, -1, True, 1.5, "1")

        for generation in invalid_generations:
            with self.subTest(generation=generation):
                with self.assertRaises(ValueError):
                    self.store.complete_task_for_lease(
                        self.claimed.task_id,
                        "Result",
                        "worker-a",
                        generation,
                    )

        with self.assertRaises(ValueError):
            self.store.complete_task_for_lease(
                self.claimed.task_id,
                None,
                "worker-a",
                self.claimed.lease_generation,
            )

        with self.assertRaises(ValueError):
            self.store.complete_task_for_lease(
                self.claimed.task_id,
                "Result",
                " ",
                self.claimed.lease_generation,
            )

    def test_invalid_failure_inputs_are_rejected(self):
        with self.assertRaises(ValueError):
            self.store.fail_task_for_lease(
                self.claimed.task_id,
                " ",
                "worker-a",
                self.claimed.lease_generation,
            )

        with self.assertRaises(ValueError):
            self.store.fail_task_for_lease(
                self.claimed.task_id,
                "Failure",
                "",
                self.claimed.lease_generation,
            )

        with self.assertRaises(ValueError):
            self.store.fail_task_for_lease(
                self.claimed.task_id,
                "Failure",
                "worker-a",
                True,
            )


if __name__ == "__main__":
    unittest.main()