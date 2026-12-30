import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from orchestration.task_engine import Task, TaskEngine, TaskStatus
from orchestration.task_store import TaskStore


class PersistentTaskEngineTests(unittest.TestCase):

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

    def test_claim_updates_engine_task_after_database_claim(self):
        self.engine.assign("market-001", "research-agent")

        claimed = self.engine.claim("market-001")

        self.assertIs(claimed, self.task)
        self.assertEqual(claimed.status, TaskStatus.RUNNING)
        self.assertEqual(claimed.attempts, 1)
        self.assertEqual(self.store.get("market-001").status, TaskStatus.RUNNING)

    def test_second_engine_cannot_claim_same_task(self):
        self.engine.assign("market-001", "research-agent")
        second_store = TaskStore(self.database)
        second_engine = TaskEngine(store=second_store)

        try:
            first_claim = self.engine.claim("market-001")
            second_claim = second_engine.claim("market-001")

            self.assertIsNotNone(first_claim)
            self.assertIsNone(second_claim)
            self.assertEqual(first_claim.attempts, 1)
            self.assertEqual(second_engine.get("market-001").status, TaskStatus.ASSIGNED)
        finally:
            second_store.close()

    def test_expired_lease_recovery_updates_engine_memory(self):
        from datetime import datetime, timedelta, timezone

        self.engine.assign("market-001", "research-agent")
        claimed = self.engine.claim("market-001")
        self.assertIsNotNone(claimed)

        now = datetime.now(timezone.utc)
        self.store._connection.execute(
            """
            UPDATE tasks
            SET lease_expires_at = ?
            WHERE task_id = ?
            """,
            ((now - timedelta(seconds=1)).isoformat(), "market-001"),
        )
        self.store._connection.commit()

        recovered = self.engine.recover_expired_leases(now)

        self.assertEqual(len(recovered), 1)
        self.assertEqual(recovered[0].status, TaskStatus.PENDING)
        self.assertEqual(self.engine.get("market-001").status, TaskStatus.PENDING)
        self.assertIs(self.engine.get("market-001"), recovered[0])

    def test_expired_lease_recovery_requires_persistent_storage(self):
        memory_engine = TaskEngine()

        with self.assertRaises(RuntimeError):
            memory_engine.recover_expired_leases()
    def test_claim_requires_persistent_storage(self):
        memory_engine = TaskEngine()
        memory_engine.create(
            Task(
                "memory-001",
                "Test claim",
                "Test without database",
                ("testing",),
            )
        )

        with self.assertRaises(RuntimeError):
            memory_engine.claim("memory-001")
    def test_completed_task_survives_reopen(self):
        self.engine.assign("market-001", "research-agent")
        self.engine.start("market-001")
        self.engine.complete("market-001", "Research complete")

        self.store.close()
        self.store = TaskStore(self.database)
        restored = TaskEngine(store=self.store).get("market-001")

        self.assertEqual(restored.status, TaskStatus.COMPLETED)
        self.assertEqual(restored.result, "Research complete")
        self.assertEqual(restored.attempts, 1)

    def test_retry_state_survives_reopen(self):
        self.engine.assign("market-001", "research-agent")
        self.engine.start("market-001")
        self.engine.fail("market-001", "Temporary failure")

        self.store.close()
        self.store = TaskStore(self.database)
        restored = TaskEngine(store=self.store).get("market-001")

        self.assertEqual(restored.status, TaskStatus.PENDING)
        self.assertEqual(restored.attempts, 1)
        self.assertEqual(restored.last_error, "Temporary failure")
        self.assertIsNone(restored.assigned_agent)

    def test_failed_database_write_rolls_back_memory(self):
        self.engine.assign("market-001", "research-agent")

        with patch.object(
            self.store, "save", side_effect=OSError("Simulated disk failure")
        ):
            with self.assertRaises(OSError):
                self.engine.start("market-001")

        self.assertEqual(self.task.status, TaskStatus.ASSIGNED)
        self.assertEqual(self.task.attempts, 0)
        self.assertEqual(self.task.assigned_agent, "research-agent")

        restored = self.store.get("market-001")
        self.assertEqual(restored.status, TaskStatus.ASSIGNED)
        self.assertEqual(restored.attempts, 0)


    def _create_workflow_fixture(self):
        from agents.registry import AgentDefinition

        agent = AgentDefinition(
            "persistent_workflow_research",
            "Research Specialist",
            "persistent_workflow_team",
            ("market_analysis",),
        )
        self.store.create_team_with_agents(
            "persistent_workflow_team",
            "Persistent Workflow Team",
            "testing",
            "Persistent engine integration tests",
            (agent,),
        )
        self.store.create_business_workflow(
            "persistent-workflow-001",
            "persistent_workflow_team",
            "Test persistent workflow task creation",
            ["research", "delivery"],
        )
        return "persistent_workflow_research"

    def test_workflow_stage_creation_updates_database_and_engine_cache(self):
        agent_id = self._create_workflow_fixture()
        task = Task(
            "workflow-task-001",
            "Research market",
            "Research market demand",
            ("market_analysis",),
        )

        created, workflow = self.engine.create_and_assign_for_workflow_stage(
            "persistent-workflow-001", "research", task, agent_id
        )

        self.assertIs(self.engine.get(task.task_id), created)
        self.assertEqual(created.status, TaskStatus.ASSIGNED)
        self.assertEqual(created.assigned_agent, agent_id)
        self.assertEqual(self.store.get(task.task_id).status, TaskStatus.ASSIGNED)
        self.assertEqual(
            workflow["stage_task_ids"]["research"], task.task_id
        )
        self.assertEqual(workflow["stage_progress"]["research"], "running")

    def test_workflow_stage_retry_preserves_persisted_task_progress(self):
        agent_id = self._create_workflow_fixture()
        task = Task(
            "workflow-task-002",
            "Research market",
            "Research market demand",
            ("market_analysis",),
        )

        original, _ = self.engine.create_and_assign_for_workflow_stage(
            "persistent-workflow-001", "research", task, agent_id
        )
        self.engine.start(task.task_id)
        self.engine.complete(task.task_id, "Research complete")

        retry_task = Task(
            "workflow-task-002",
            "Research market",
            "Research market demand",
            ("market_analysis",),
        )
        retried, workflow = self.engine.create_and_assign_for_workflow_stage(
            "persistent-workflow-001", "research", retry_task, agent_id
        )

        self.assertIs(retried, original)
        self.assertEqual(retried.status, TaskStatus.COMPLETED)
        self.assertEqual(retried.result, "Research complete")
        self.assertEqual(self.store.get(task.task_id).status, TaskStatus.COMPLETED)
        self.assertEqual(workflow["stage_task_ids"]["research"], task.task_id)

    def test_workflow_stage_store_failure_does_not_mutate_engine_cache(self):
        agent_id = self._create_workflow_fixture()
        task = Task(
            "workflow-task-003",
            "Research market",
            "Research market demand",
            ("market_analysis",),
        )

        with patch.object(
            self.store,
            "create_and_bind_business_workflow_stage_task",
            side_effect=OSError("Simulated database failure"),
        ):
            with self.assertRaises(OSError):
                self.engine.create_and_assign_for_workflow_stage(
                    "persistent-workflow-001", "research", task, agent_id
                )

        self.assertNotIn(task.task_id, {item.task_id for item in self.engine.all()})
        with self.assertRaises(KeyError):
            self.store.get(task.task_id)
        workflow = self.store.get_business_workflow("persistent-workflow-001")
        self.assertEqual(workflow["stage_task_ids"], {})

    def test_workflow_stage_creation_requires_persistent_storage(self):
        memory_engine = TaskEngine()
        task = Task(
            "workflow-task-004",
            "Research market",
            "Research market demand",
            ("market_analysis",),
        )

        with self.assertRaises(RuntimeError):
            memory_engine.create_and_assign_for_workflow_stage(
                "persistent-workflow-001",
                "research",
                task,
                "persistent_workflow_research",
            )

        self.assertEqual(len(memory_engine), 0)


if __name__ == "__main__":
    unittest.main()
