from pathlib import Path
import tempfile
from datetime import datetime, timedelta, timezone

import unittest

from orchestration.task_engine import Task, TaskEngine, TaskStatus
from orchestration.task_store import TaskStore
from orchestration.automation_scheduler import ScheduleDefinition
from agents.registry import AgentDefinition


class TaskEngineTests(unittest.TestCase):

    def setUp(self):
        self.engine = TaskEngine()
        self.task = self.engine.create(
            Task(
                "market-001",
                "Research demand",
                "Find demand for a digital product",
                ("market_analysis",),
            )
        )

    def test_create_and_retrieve_task(self):
        self.assertIs(self.engine.get("market-001"), self.task)
        self.assertEqual(len(self.engine), 1)
        self.assertEqual(self.task.status, TaskStatus.PENDING)

    def test_task_lifecycle(self):
        self.engine.assign(self.task.task_id, "research-agent")
        self.engine.start(self.task.task_id)
        self.engine.complete(self.task.task_id, "Demand research completed")
        self.assertEqual(self.task.status, TaskStatus.COMPLETED)
        self.assertEqual(self.task.result, "Demand research completed")
        self.assertEqual(self.task.attempts, 1)

    def test_retry_limit(self):
        for attempt in range(3):
            self.engine.assign(self.task.task_id, "research-agent")
            self.engine.start(self.task.task_id)
            self.engine.fail(self.task.task_id, f"Failure {attempt + 1}")
        self.assertEqual(self.task.attempts, 3)
        self.assertEqual(self.task.status, TaskStatus.FAILED)

    def test_retry_returns_task_to_pending(self):
        self.engine.assign(self.task.task_id, "research-agent")
        self.engine.start(self.task.task_id)
        self.engine.fail(self.task.task_id, "Temporary failure")
        self.assertEqual(self.task.status, TaskStatus.PENDING)
        self.assertIsNone(self.task.assigned_agent)

    def test_duplicate_task_rejected(self):
        with self.assertRaises(ValueError):
            self.engine.create(self.task)

    def test_invalid_transition_rejected(self):
        with self.assertRaises(ValueError):
            self.engine.complete(self.task.task_id, "Invalid completion")

    def test_scheduled_occurrence_updates_persistent_engine_cache(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = TaskStore(Path(temp_dir) / "tasks.db")
            try:
                agent = AgentDefinition(
                    "research-agent", "Research", "research-team",
                    ("market_analysis",),
                )
                store.create_team_with_agents(
                    "research-team", "Research Team", "research",
                    "Research market opportunities", (agent,),
                )
                schedule = ScheduleDefinition(
                    schedule_id="schedule-engine-test",
                    title="Research monitoring",
                    description="Review market developments",
                    agent_id="research-agent",
                    required_capabilities=("market_analysis",),
                    recurrence_kind="interval",
                    interval_seconds=3600,
                )
                scheduled_for = datetime(
                    2026, 12, 24, 10, tzinfo=timezone.utc
                )
                next_run = scheduled_for + timedelta(seconds=3600)
                store.create_automation_schedule(schedule, scheduled_for)

                engine = TaskEngine(store=store)
                task = Task(
                    "scheduled-engine-test",
                    schedule.title,
                    schedule.description,
                    schedule.required_capabilities,
                    max_retries=schedule.max_retries,
                )
                cached, run, updated_schedule = engine.create_scheduled_occurrence(
                    schedule.schedule_id, scheduled_for, next_run, task
                )

                self.assertIs(engine.get(task.task_id), cached)
                self.assertEqual(cached.status, TaskStatus.ASSIGNED)
                self.assertEqual(cached.assigned_agent, "research-agent")
                self.assertEqual(run["task_id"], task.task_id)
                self.assertEqual(
                    updated_schedule["next_run_at"], next_run.isoformat()
                )
                self.assertEqual(
                    store.get(task.task_id).status, TaskStatus.ASSIGNED
                )
            finally:
                store.close()


if __name__ == "__main__":
    unittest.main()
