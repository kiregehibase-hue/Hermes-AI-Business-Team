import sqlite3
import tempfile
import unittest
from pathlib import Path

from orchestration.task_engine import Task, TaskStatus
from orchestration.task_store import TaskStore
from orchestration.automation_scheduler import ScheduleDefinition
from agents.registry import AgentDefinition


class TaskStoreTests(unittest.TestCase):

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

    def tearDown(self):
        self.store.close()
        self.temp_dir.cleanup()

    def test_claim_assigned_task_updates_status_and_attempts(self):
        self.store.save(self.task)
        self.task.status = TaskStatus.ASSIGNED
        self.task.assigned_agent = "research-agent"
        self.store.save(self.task)

        claimed = self.store.claim_assigned_task(self.task.task_id)

        self.assertEqual(claimed.status, TaskStatus.RUNNING)
        self.assertEqual(claimed.attempts, 1)
        self.assertEqual(
            self.store.get(self.task.task_id).status,
            TaskStatus.RUNNING,
        )

    def test_second_connection_cannot_claim_same_task(self):
        self.task.status = TaskStatus.ASSIGNED
        self.task.assigned_agent = "research-agent"
        self.store.save(self.task)
        second_store = TaskStore(self.database)

        try:
            first_claim = self.store.claim_assigned_task(self.task.task_id)
            second_claim = second_store.claim_assigned_task(self.task.task_id)

            self.assertIsNotNone(first_claim)
            self.assertIsNone(second_claim)
            self.assertEqual(first_claim.attempts, 1)
        finally:
            second_store.close()

    def test_pending_or_missing_task_cannot_be_claimed(self):
        self.store.save(self.task)

        self.assertIsNone(
            self.store.claim_assigned_task(self.task.task_id)
        )
        self.assertIsNone(
            self.store.claim_assigned_task("missing-task")
        )
        self.assertEqual(
            self.store.get(self.task.task_id).attempts,
            0,
        )
    def test_action_approvals_table_is_created(self):
        row = self.store._connection.execute(
            "SELECT name FROM sqlite_master "
            "WHERE type = 'table' AND name = 'action_approvals'"
        ).fetchone()

        self.assertIsNotNone(row)

    def test_action_approvals_table_survives_reopen(self):
        self.store.close()
        self.store = TaskStore(self.database)

        row = self.store._connection.execute(
            "SELECT name FROM sqlite_master "
            "WHERE type = 'table' AND name = 'action_approvals'"
        ).fetchone()

        self.assertIsNotNone(row)

    def _insert_scheduler_test_schedule(self):
        self.store._connection.execute(
            """
            INSERT INTO automation_schedules (
                schedule_id, title, description, agent_id,
                required_capabilities, recurrence_kind,
                interval_seconds, timezone_name, status,
                max_retries, next_run_at, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "schedule-test",
                "Test schedule",
                "Test description",
                "research-agent",
                '["market_analysis"]',
                "interval",
                3600,
                "UTC",
                "active",
                2,
                "2026-12-24T10:00:00+00:00",
                "2026-12-23T10:00:00+00:00",
                "2026-12-23T10:00:00+00:00",
            ),
        )

    def _insert_scheduler_test_run(self, schedule_id, task_id):
        self.store._connection.execute(
            """
            INSERT INTO automation_schedule_runs (
                schedule_id, scheduled_for, task_id, status, created_at
            )
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                schedule_id,
                "2026-12-24T10:00:00+00:00",
                task_id,
                "created",
                "2026-12-23T10:00:00+00:00",
            ),
        )

    def test_automation_schedule_tables_are_created(self):
        for table in (
            "automation_schedules",
            "automation_schedule_runs",
        ):
            row = self.store._connection.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type = 'table' AND name = ?",
                (table,),
            ).fetchone()
            self.assertIsNotNone(row, table)

    def test_automation_schedule_tables_survive_reopen(self):
        self.store.close()
        self.store = TaskStore(self.database)

        for table in (
            "automation_schedules",
            "automation_schedule_runs",
        ):
            row = self.store._connection.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type = 'table' AND name = ?",
                (table,),
            ).fetchone()
            self.assertIsNotNone(row, table)

    def test_automation_schedule_runs_reject_duplicate_occurrences(self):
        self._insert_scheduler_test_schedule()
        self.store.save(self.task)
        self._insert_scheduler_test_run("schedule-test", self.task.task_id)

        with self.assertRaises(sqlite3.IntegrityError):
            self._insert_scheduler_test_run(
                "schedule-test",
                "another-task",
            )

    def test_automation_schedule_runs_require_existing_schedule(self):
        self.store.save(self.task)

        with self.assertRaises(sqlite3.IntegrityError):
            self._insert_scheduler_test_run(
                "missing-schedule",
                self.task.task_id,
            )

    def test_automation_schedule_runs_require_existing_task(self):
        self._insert_scheduler_test_schedule()

        with self.assertRaises(sqlite3.IntegrityError):
            self._insert_scheduler_test_run(
                "schedule-test",
                "missing-task",
            )

    def test_save_and_reload(self):
        self.store.save(self.task)
        loaded = self.store.get("market-001")

        self.assertEqual(loaded.task_id, self.task.task_id)
        self.assertEqual(loaded.required_capabilities, self.task.required_capabilities)
        self.assertEqual(loaded.status, TaskStatus.PENDING)

    def test_reopen_recovers_tasks(self):
        self.store.save(self.task)
        self.store.close()

        self.store = TaskStore(self.database)
        loaded = self.store.get("market-001")

        self.assertEqual(loaded.title, "Research demand")

    def test_update_existing_task(self):
        self.store.save(self.task)
        self.task.status = TaskStatus.COMPLETED
        self.task.result = "Research completed"
        self.store.save(self.task)

        loaded = self.store.get("market-001")

        self.assertEqual(loaded.status, TaskStatus.COMPLETED)
        self.assertEqual(loaded.result, "Research completed")

    def test_missing_task_raises_key_error(self):
        with self.assertRaises(KeyError):
            self.store.get("missing-task")

    def test_all_returns_tasks_in_sorted_order(self):
        self.store.save(self.task)
        second = Task(
            "alpha-002",
            "Research pricing",
            "Find competitor pricing",
            ("market_analysis",),
        )
        self.store.save(second)

        self.assertEqual(
            [task.task_id for task in self.store.all()],
            ["alpha-002", "market-001"],
        )


    def test_create_team_with_multiple_agents(self):
        from agents.registry import AgentDefinition

        agents = (
            AgentDefinition(
                "design_team_research", "Research Specialist",
                "design_team", ("research", "team:design_team"),
            ),
            AgentDefinition(
                "design_team_sales", "Sales Specialist",
                "design_team", ("sales", "team:design_team"),
            ),
        )

        self.store.create_team_with_agents(
            "design_team", "Design Team", "creative services",
            "Create profitable design services", agents,
        )

        saved = self.store.all_agent_definitions()
        team_agents = tuple(agent for agent in saved if agent.team == "design_team")

        self.assertEqual(len(team_agents), 2)
        self.assertEqual(
            {agent.agent_id for agent in team_agents},
            {"design_team_research", "design_team_sales"},
        )

    def test_multiple_agents_survive_database_reopen(self):
        from agents.registry import AgentDefinition

        agents = (
            AgentDefinition(
                "craft_team_research", "Research",
                "craft_team", ("research",),
            ),
            AgentDefinition(
                "craft_team_delivery", "Delivery",
                "craft_team", ("delivery",),
            ),
        )
        self.store.create_team_with_agents(
            "craft_team", "Craft Team", "craft",
            "Build a profitable craft business", agents,
        )

        self.store.close()
        self.store = TaskStore(self.database)

        saved = [
            agent.agent_id for agent in self.store.all_agent_definitions()
            if agent.team == "craft_team"
        ]
        self.assertEqual(
            saved, ["craft_team_delivery", "craft_team_research"]
        )

    def test_create_team_with_agents_rolls_back_on_insert_failure(self):
        from agents.registry import AgentDefinition
        import sqlite3

        agents = (
            AgentDefinition(
                "rollback_team_first", "First",
                "rollback_team", ("first",),
            ),
            AgentDefinition(
                "rollback_team_second", "Second",
                "rollback_team", ("second",),
            ),
        )

        self.store._connection.execute(
            """
            CREATE TRIGGER reject_second_agent
            BEFORE INSERT ON team_agents
            WHEN NEW.agent_id = 'rollback_team_second'
            BEGIN
                SELECT RAISE(ABORT, 'forced test failure');
            END
            """
        )

        with self.assertRaises(sqlite3.IntegrityError):
            self.store.create_team_with_agents(
                "rollback_team", "Rollback Team", "testing",
                "Test atomic persistence", agents,
            )

        self.assertIsNone(self.store.get_team("rollback_team"))
        self.assertFalse(
            any(
                agent.team == "rollback_team"
                for agent in self.store.all_agent_definitions()
            )
        )

    def test_create_team_with_agents_rejects_duplicate_agent_ids(self):
        from agents.registry import AgentDefinition

        agents = (
            AgentDefinition(
                "duplicate_team_agent", "First",
                "duplicate_team", ("first",),
            ),
            AgentDefinition(
                "duplicate_team_agent", "Second",
                "duplicate_team", ("second",),
            ),
        )

        with self.assertRaisesRegex(ValueError, "Duplicate agent ID"):
            self.store.create_team_with_agents(
                "duplicate_team", "Duplicate Team", "testing",
                "Test duplicate rejection", agents,
            )

        self.assertIsNone(self.store.get_team("duplicate_team"))


    def _scheduled_occurrence_fixture(self, max_retries=2):
        from datetime import datetime, timezone, timedelta

        agent = AgentDefinition(
            "research-agent",
            "Research",
            "research-team",
            ("market_analysis",),
        )
        self.store.create_team_with_agents(
            "research-team",
            "Research Team",
            "research",
            "Research market opportunities",
            (agent,),
        )

        schedule = self._make_schedule(max_retries=max_retries)
        due = datetime(2026, 12, 24, 10, 0, tzinfo=timezone.utc)
        next_due = due + timedelta(hours=1)
        self.store.create_automation_schedule(schedule, due)

        task = Task(
            "scheduled-task-001",
            schedule.title,
            schedule.description,
            schedule.required_capabilities,
            max_retries=schedule.max_retries,
        )
        return schedule, due, next_due, task

    def test_scheduled_occurrence_atomically_creates_assigned_task(self):
        schedule, due, next_due, task = self._scheduled_occurrence_fixture()

        persisted, run, updated = self.store.create_scheduled_task_occurrence(
            schedule.schedule_id, due, next_due, task
        )

        self.assertEqual(persisted.task_id, task.task_id)
        self.assertEqual(persisted.status, TaskStatus.ASSIGNED)
        self.assertEqual(persisted.assigned_agent, schedule.agent_id)
        self.assertEqual(run["task_id"], task.task_id)
        self.assertEqual(run["status"], "created")
        self.assertEqual(updated["next_run_at"], next_due.isoformat())

    def test_scheduled_occurrence_exact_retry_is_idempotent(self):
        schedule, due, next_due, task = self._scheduled_occurrence_fixture()

        first = self.store.create_scheduled_task_occurrence(
            schedule.schedule_id, due, next_due, task
        )
        second = self.store.create_scheduled_task_occurrence(
            schedule.schedule_id, due, next_due, task
        )

        self.assertEqual(first[0].task_id, second[0].task_id)
        self.assertEqual(first[1]["run_id"], second[1]["run_id"])
        self.assertEqual(len(self.store.all()), 1)

    def test_scheduled_occurrence_rejects_conflicting_retry(self):
        schedule, due, next_due, task = self._scheduled_occurrence_fixture()

        self.store.create_scheduled_task_occurrence(
            schedule.schedule_id, due, next_due, task
        )
        conflicting = Task(
            "scheduled-task-002",
            schedule.title,
            schedule.description,
            schedule.required_capabilities,
            max_retries=schedule.max_retries,
        )

        with self.assertRaises(ValueError):
            self.store.create_scheduled_task_occurrence(
                schedule.schedule_id, due, next_due, conflicting
            )

        self.assertEqual(len(self.store.all()), 1)

    def test_scheduled_occurrence_rolls_back_task_and_schedule_on_run_failure(self):
        schedule, due, next_due, task = self._scheduled_occurrence_fixture()

        self.store._connection.execute(
            """
            CREATE TRIGGER reject_scheduled_run
            BEFORE INSERT ON automation_schedule_runs
            BEGIN
                SELECT RAISE(ABORT, 'forced scheduler test failure');
            END
            """
        )

        with self.assertRaises(sqlite3.IntegrityError):
            self.store.create_scheduled_task_occurrence(
                schedule.schedule_id, due, next_due, task
            )

        self.assertEqual(len(self.store.all()), 0)
        current = self.store.get_automation_schedule(schedule.schedule_id)
        self.assertEqual(current["next_run_at"], due.isoformat())

    def _make_schedule(self, schedule_id="schedule-persist", max_retries=2):
        return ScheduleDefinition(
            schedule_id=schedule_id,
            title="Research monitoring",
            description="Review market developments",
            agent_id="research-agent",
            required_capabilities=("market_analysis",),
            recurrence_kind="interval",
            interval_seconds=3600,
            timezone_name="UTC",
            max_retries=max_retries,
        )

    def test_scheduled_run_transitions_to_running_when_task_claimed(self):
        schedule, due, next_due, task = self._scheduled_occurrence_fixture()
        self.store.create_scheduled_task_occurrence(
            schedule.schedule_id, due, next_due, task
        )
        claimed = self.store.claim_assigned_task(
            task.task_id, lease_owner="worker-1"
        )
        self.assertIsNotNone(claimed)
        run = self.store._connection.execute(
            "SELECT * FROM automation_schedule_runs WHERE task_id = ?",
            (task.task_id,),
        ).fetchone()
        self.assertEqual(run["status"], "running")
        self.assertIsNotNone(run["started_at"])

    def test_scheduled_run_transitions_to_completed_when_task_completed(self):
        schedule, due, next_due, task = self._scheduled_occurrence_fixture()
        self.store.create_scheduled_task_occurrence(
            schedule.schedule_id, due, next_due, task
        )
        claimed = self.store.claim_assigned_task(
            task.task_id, lease_owner="worker-1"
        )
        completed = self.store.complete_task_for_lease(
            task.task_id, "completed successfully",
            claimed.lease_owner, claimed.lease_generation,
        )
        self.assertEqual(completed.status, TaskStatus.COMPLETED)
        run = self.store._connection.execute(
            "SELECT * FROM automation_schedule_runs WHERE task_id = ?",
            (task.task_id,),
        ).fetchone()
        self.assertEqual(run["status"], "completed")
        self.assertIsNone(run["error"])
        self.assertIsNotNone(run["finished_at"])

    def test_scheduled_run_transitions_to_failed_on_permanent_failure(self):
        schedule, due, next_due, task = self._scheduled_occurrence_fixture(
            max_retries=0
        )
        self.store.create_scheduled_task_occurrence(
            schedule.schedule_id, due, next_due, task
        )
        claimed = self.store.claim_assigned_task(
            task.task_id, lease_owner="worker-1"
        )
        failed = self.store.fail_task_for_lease(
            task.task_id, "permanent worker failure",
            claimed.lease_owner, claimed.lease_generation,
        )
        self.assertEqual(failed.status, TaskStatus.FAILED)
        run = self.store._connection.execute(
            "SELECT * FROM automation_schedule_runs WHERE task_id = ?",
            (task.task_id,),
        ).fetchone()
        self.assertEqual(run["status"], "failed")
        self.assertEqual(run["error"], "permanent worker failure")
        self.assertIsNotNone(run["finished_at"])

    def test_list_automation_schedules_includes_all_statuses(self):
        from datetime import datetime, timezone

        due = datetime(2026, 12, 24, 10, tzinfo=timezone.utc)
        self.store.create_automation_schedule(
            self._make_schedule("schedule-list-active"), due
        )
        self.store.create_automation_schedule(
            ScheduleDefinition(
                schedule_id="schedule-list-paused",
                title="Paused schedule",
                description="Paused test",
                agent_id="research-agent",
                required_capabilities=("market_analysis",),
                recurrence_kind="interval",
                interval_seconds=3600,
                status="paused",
            ),
            due,
        )

        found = self.store.list_automation_schedules()

        self.assertEqual(
            [item["schedule_id"] for item in found],
            ["schedule-list-active", "schedule-list-paused"],
        )
        self.assertEqual(found[0]["required_capabilities"], ("market_analysis",))
        self.assertEqual(found[1]["status"], "paused")

    def test_create_and_get_automation_schedule(self):
        from datetime import datetime, timezone

        schedule = self._make_schedule()
        saved = self.store.create_automation_schedule(
            schedule, datetime(2026, 12, 24, 10, tzinfo=timezone.utc)
        )

        self.assertEqual(saved["schedule_id"], schedule.schedule_id)
        self.assertEqual(saved["required_capabilities"], ("market_analysis",))
        self.assertEqual(saved["status"], "active")
        self.assertEqual(
            self.store.get_automation_schedule(schedule.schedule_id),
            saved,
        )

    def test_duplicate_automation_schedule_id_is_rejected(self):
        from datetime import datetime, timezone

        schedule = self._make_schedule()
        due = datetime(2026, 12, 24, 10, tzinfo=timezone.utc)

        self.store.create_automation_schedule(schedule, due)

        with self.assertRaises(sqlite3.IntegrityError):
            self.store.create_automation_schedule(schedule, due)

    def test_list_due_automation_schedules_filters_status_and_time(self):
        from datetime import datetime, timezone

        due = datetime(2026, 12, 24, 10, tzinfo=timezone.utc)
        self.store.create_automation_schedule(self._make_schedule(), due)
        self.store.create_automation_schedule(
            ScheduleDefinition(
                schedule_id="schedule-future",
                title="Future",
                description="Not due",
                agent_id="research-agent",
                required_capabilities=("market_analysis",),
                recurrence_kind="interval",
                interval_seconds=3600,
            ),
            datetime(2026, 12, 24, 12, tzinfo=timezone.utc),
        )
        self.store.create_automation_schedule(
            ScheduleDefinition(
                schedule_id="schedule-paused",
                title="Paused",
                description="Not active",
                agent_id="research-agent",
                required_capabilities=("market_analysis",),
                recurrence_kind="interval",
                interval_seconds=3600,
                status="paused",
            ),
            due,
        )

        found = self.store.list_due_automation_schedules(
            datetime(2026, 12, 24, 11, tzinfo=timezone.utc)
        )

        self.assertEqual(
            [item["schedule_id"] for item in found],
            ["schedule-persist"],
        )

    def test_schedule_status_pause_resume_and_cancel(self):
        from datetime import datetime, timezone

        schedule = self._make_schedule()
        due = datetime(2026, 12, 24, 10, tzinfo=timezone.utc)
        self.store.create_automation_schedule(schedule, due)

        self.assertTrue(
            self.store.set_automation_schedule_status(
                schedule.schedule_id, "paused"
            )
        )
        self.assertEqual(
            self.store.get_automation_schedule(schedule.schedule_id)["status"],
            "paused",
        )

        self.store.set_automation_schedule_status(
            schedule.schedule_id, "active"
        )
        self.store.set_automation_schedule_status(
            schedule.schedule_id, "cancelled"
        )

        with self.assertRaises(ValueError):
            self.store.set_automation_schedule_status(
                schedule.schedule_id, "active"
            )

        self.assertFalse(
            self.store.set_automation_schedule_status(
                "missing-schedule", "paused"
            )
        )

    def test_automation_schedule_persists_after_reopen(self):
        from datetime import datetime, timezone

        schedule = self._make_schedule()
        due = datetime(2026, 12, 24, 10, tzinfo=timezone.utc)
        self.store.create_automation_schedule(schedule, due)

        self.store.close()
        self.store = TaskStore(self.database)

        saved = self.store.get_automation_schedule(schedule.schedule_id)
        self.assertIsNotNone(saved)
        self.assertEqual(saved["required_capabilities"], ("market_analysis",))


if __name__ == "__main__":
    unittest.main()
