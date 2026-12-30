import unittest
import tempfile
from pathlib import Path
from datetime import datetime, timedelta, timezone

from orchestration.task_engine import TaskEngine, TaskStatus
from orchestration.task_store import TaskStore
from agents.registry import AgentDefinition

from orchestration.automation_scheduler import (
    ScheduleDefinition,
    ScheduleValidationError,
    calculate_due_occurrences,
    first_due_at,
    next_due_at,
    normalize_utc,
    AutomationScheduler,
)


class AutomationSchedulerTests(unittest.TestCase):
    def setUp(self):
        self.start = datetime(2026, 12, 23, 10, 0, tzinfo=timezone.utc)

    def make_schedule(self, **overrides):
        values = {
            "schedule_id": "schedule-001",
            "title": "Daily research",
            "description": "Research market developments",
            "agent_id": "research-agent",
            "required_capabilities": ("market_research",),
            "recurrence_kind": "interval",
            "interval_seconds": 3600,
            "timezone_name": "Asia/Kolkata",
        }
        values.update(overrides)
        return ScheduleDefinition(**values)

    def test_valid_schedule(self):
        schedule = self.make_schedule()
        self.assertEqual(schedule.status, "active")
        self.assertEqual(schedule.interval_seconds, 3600)

    def test_rejects_empty_schedule_id(self):
        with self.assertRaises(ScheduleValidationError):
            self.make_schedule(schedule_id=" ")

    def test_rejects_empty_capabilities(self):
        with self.assertRaises(ScheduleValidationError):
            self.make_schedule(required_capabilities=())

    def test_rejects_invalid_capability(self):
        with self.assertRaises(ScheduleValidationError):
            self.make_schedule(required_capabilities=("research", ""))

    def test_rejects_unsupported_recurrence(self):
        with self.assertRaises(ScheduleValidationError):
            self.make_schedule(recurrence_kind="cron")

    def test_rejects_boolean_interval(self):
        with self.assertRaises(ScheduleValidationError):
            self.make_schedule(interval_seconds=True)

    def test_rejects_zero_interval(self):
        with self.assertRaises(ScheduleValidationError):
            self.make_schedule(interval_seconds=0)

    def test_timezone_name_is_retained_as_metadata(self):
        schedule = self.make_schedule(timezone_name="Asia/Kolkata")
        self.assertEqual(schedule.timezone_name, "Asia/Kolkata")

    def test_rejects_negative_retries(self):
        with self.assertRaises(ScheduleValidationError):
            self.make_schedule(max_retries=-1)

    def test_normalize_utc(self):
        local = datetime.fromisoformat("2026-12-23T15:30:00+05:30")
        self.assertEqual(
            normalize_utc(local),
            datetime(2026, 12, 23, 10, 0, tzinfo=timezone.utc),
        )

    def test_rejects_naive_datetime(self):
        with self.assertRaises(ScheduleValidationError):
            normalize_utc(datetime(2026, 12, 23, 10, 0))

    def test_first_due_at_normalizes_timezone(self):
        local = datetime.fromisoformat("2026-12-23T15:30:00+05:30")
        self.assertEqual(
            first_due_at(local, 60),
            datetime(2026, 12, 23, 10, 0, tzinfo=timezone.utc),
        )

    def test_next_due_at(self):
        self.assertEqual(
            next_due_at(self.start, 3600),
            self.start + timedelta(hours=1),
        )

    def test_next_due_rejects_invalid_interval(self):
        with self.assertRaises(ScheduleValidationError):
            next_due_at(self.start, -1)

    def test_no_occurrence_before_due(self):
        occurrences, next_run = calculate_due_occurrences(
            self.start, 3600, self.start - timedelta(seconds=1)
        )
        self.assertEqual(occurrences, ())
        self.assertEqual(next_run, self.start)

    def test_single_due_occurrence(self):
        occurrences, next_run = calculate_due_occurrences(
            self.start, 3600, self.start + timedelta(minutes=5)
        )
        self.assertEqual(occurrences, (self.start,))
        self.assertEqual(next_run, self.start + timedelta(hours=1))

    def test_bounded_catch_up_skips_excess_missed_runs(self):
        now = self.start + timedelta(hours=5)
        occurrences, next_run = calculate_due_occurrences(
            self.start, 3600, now, max_catch_up=2
        )
        self.assertEqual(
            occurrences,
            (self.start, self.start + timedelta(hours=1)),
        )
        self.assertGreater(next_run, now)

    def test_zero_catch_up_skips_all_missed_runs(self):
        now = self.start + timedelta(hours=5)
        occurrences, next_run = calculate_due_occurrences(
            self.start, 3600, now, max_catch_up=0
        )
        self.assertEqual(occurrences, ())
        self.assertGreater(next_run, now)

    def test_rejects_negative_catch_up(self):
        with self.assertRaises(ScheduleValidationError):
            calculate_due_occurrences(
                self.start, 3600, self.start, max_catch_up=-1
            )

    def test_rejects_naive_scheduler_clock(self):
        with self.assertRaises(ScheduleValidationError):
            calculate_due_occurrences(
                self.start, 3600, datetime(2026, 12, 23, 10, 0)
            )


    def make_persistent_scheduler(self, extra_invalid_schedule=False):
        temp_dir = tempfile.TemporaryDirectory()
        store = TaskStore(Path(temp_dir.name) / "scheduler.db")

        agent = AgentDefinition(
            "research-agent",
            "Research",
            "research-team",
            ("market_analysis",),
        )
        store.create_team_with_agents(
            "research-team",
            "Research Team",
            "research",
            "Research market opportunities",
            (agent,),
        )

        schedule = self.make_schedule(
            schedule_id="schedule-valid",
            agent_id="research-agent",
            required_capabilities=("market_analysis",),
        )
        store.create_automation_schedule(schedule, self.start)

        if extra_invalid_schedule:
            invalid = self.make_schedule(
                schedule_id="schedule-invalid",
                agent_id="missing-agent",
                required_capabilities=("market_analysis",),
            )
            store.create_automation_schedule(invalid, self.start)

        now = self.start + timedelta(minutes=5)
        engine = TaskEngine(store=store)
        scheduler = AutomationScheduler(
            engine,
            store,
            clock=lambda: now,
        )
        return temp_dir, store, engine, scheduler

    def test_run_once_creates_assigned_task(self):
        temp_dir, store, engine, scheduler = (
            self.make_persistent_scheduler()
        )
        try:
            result = scheduler.run_once()

            self.assertEqual(result.created, 1)
            self.assertEqual(result.failed, 0)
            self.assertEqual(len(result.task_ids), 1)

            task = engine.get(result.task_ids[0])
            self.assertIsNotNone(task)
            self.assertEqual(task.status, TaskStatus.ASSIGNED)
            self.assertEqual(task.assigned_agent, "research-agent")
        finally:
            store.close()
            temp_dir.cleanup()

    def test_second_cycle_does_not_duplicate_occurrence(self):
        temp_dir, store, engine, scheduler = (
            self.make_persistent_scheduler()
        )
        try:
            first = scheduler.run_once()
            second = scheduler.run_once()

            self.assertEqual(first.created, 1)
            self.assertEqual(second.created, 0)
            self.assertEqual(second.failed, 0)
            self.assertEqual(len(store.all()), 1)
        finally:
            store.close()
            temp_dir.cleanup()

    def test_failure_in_one_schedule_does_not_block_another(self):
        temp_dir, store, engine, scheduler = (
            self.make_persistent_scheduler(extra_invalid_schedule=True)
        )
        try:
            result = scheduler.run_once()

            self.assertEqual(result.created, 1)
            self.assertEqual(result.failed, 1)
            self.assertEqual(len(result.task_ids), 1)
            self.assertTrue(
                any("schedule-invalid" in error for error in result.errors)
            )
            task = engine.get(result.task_ids[0])
            self.assertEqual(task.assigned_agent, "research-agent")
        finally:
            store.close()
            temp_dir.cleanup()


if __name__ == "__main__":
    unittest.main()


