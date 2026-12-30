"""Persistent automation scheduling primitives for Hermes Business Team Maker."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
from datetime import datetime, timedelta, timezone
from typing import Callable, Literal


ScheduleStatus = Literal["active", "paused", "cancelled"]
RecurrenceKind = Literal["interval"]


class ScheduleValidationError(ValueError):
    """Raised when an automation schedule is invalid."""


@dataclass(frozen=True)
class ScheduleDefinition:
    schedule_id: str
    title: str
    description: str
    agent_id: str
    required_capabilities: tuple[str, ...]
    recurrence_kind: RecurrenceKind
    interval_seconds: int
    timezone_name: str = "UTC"
    status: ScheduleStatus = "active"
    max_retries: int = 2

    def __post_init__(self) -> None:
        text_fields = {
            "schedule_id": self.schedule_id,
            "title": self.title,
            "description": self.description,
            "agent_id": self.agent_id,
            "timezone_name": self.timezone_name,
        }
        for name, value in text_fields.items():
            if not isinstance(value, str) or not value.strip():
                raise ScheduleValidationError(
                    f"{name} must be a non-empty string"
                )

        if not isinstance(self.required_capabilities, tuple):
            raise ScheduleValidationError(
                "required_capabilities must be a tuple"
            )
        if not self.required_capabilities:
            raise ScheduleValidationError(
                "at least one required capability is required"
            )
        if any(
            not isinstance(item, str) or not item.strip()
            for item in self.required_capabilities
        ):
            raise ScheduleValidationError(
                "capabilities must be non-empty strings"
            )

        if self.recurrence_kind != "interval":
            raise ScheduleValidationError(
                "only interval recurrence is currently supported"
            )
        if (
            isinstance(self.interval_seconds, bool)
            or not isinstance(self.interval_seconds, int)
            or self.interval_seconds <= 0
        ):
            raise ScheduleValidationError(
                "interval_seconds must be a positive integer"
            )
        if self.status not in ("active", "paused", "cancelled"):
            raise ScheduleValidationError("invalid schedule status")
        if (
            isinstance(self.max_retries, bool)
            or not isinstance(self.max_retries, int)
            or self.max_retries < 0
        ):
            raise ScheduleValidationError(
                "max_retries must be a non-negative integer"
            )

        # Timezone is descriptive metadata in this UTC-interval version.
        # It is not resolved or verified without an IANA timezone database.


def normalize_utc(value: datetime) -> datetime:
    """Require an aware datetime and normalize it to UTC."""
    if not isinstance(value, datetime):
        raise ScheduleValidationError("timestamp must be a datetime")
    if value.tzinfo is None or value.utcoffset() is None:
        raise ScheduleValidationError("timestamp must be timezone-aware")
    return value.astimezone(timezone.utc)


def first_due_at(
    start_at: datetime,
    interval_seconds: int,
) -> datetime:
    """Return the first due instant, normalized to UTC."""
    if (
        isinstance(interval_seconds, bool)
        or not isinstance(interval_seconds, int)
        or interval_seconds <= 0
    ):
        raise ScheduleValidationError(
            "interval_seconds must be a positive integer"
        )
    return normalize_utc(start_at)


def next_due_at(
    previous_due_at: datetime,
    interval_seconds: int,
) -> datetime:
    """Calculate the next occurrence from the previous scheduled instant."""
    previous = normalize_utc(previous_due_at)
    if (
        isinstance(interval_seconds, bool)
        or not isinstance(interval_seconds, int)
        or interval_seconds <= 0
    ):
        raise ScheduleValidationError(
            "interval_seconds must be a positive integer"
        )
    return previous + timedelta(seconds=interval_seconds)


def calculate_due_occurrences(
    next_run_at: datetime,
    interval_seconds: int,
    now: datetime,
    *,
    max_catch_up: int = 1,
) -> tuple[tuple[datetime, ...], datetime]:
    """Return bounded due occurrences and the next future scheduled instant.

    Missed occurrences beyond max_catch_up are skipped. The returned next
    instant always advances beyond now, preventing an unbounded backlog.
    """
    due = normalize_utc(next_run_at)
    current = normalize_utc(now)

    if (
        isinstance(interval_seconds, bool)
        or not isinstance(interval_seconds, int)
        or interval_seconds <= 0
    ):
        raise ScheduleValidationError(
            "interval_seconds must be a positive integer"
        )
    if (
        isinstance(max_catch_up, bool)
        or not isinstance(max_catch_up, int)
        or max_catch_up < 0
    ):
        raise ScheduleValidationError(
            "max_catch_up must be a non-negative integer"
        )

    if due > current:
        return (), due

    occurrences: list[datetime] = []
    interval = timedelta(seconds=interval_seconds)

    while due <= current and len(occurrences) < max_catch_up:
        occurrences.append(due)
        due += interval

    if due <= current:
        missed = (current - due) // interval + 1
        due += missed * interval

    return tuple(occurrences), due


@dataclass(frozen=True)
class SchedulerCycleResult:
    created: int
    failed: int
    task_ids: tuple[str, ...]
    errors: tuple[str, ...]


class AutomationScheduler:
    """Create due scheduled tasks through the existing TaskEngine."""

    def __init__(
        self,
        task_engine,
        task_store,
        *,
        clock: Callable[[], datetime] | None = None,
    ):
        if task_engine is None or task_store is None:
            raise ScheduleValidationError(
                "task_engine and task_store are required"
            )
        self.task_engine = task_engine
        self.task_store = task_store
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    def run_once(self, *, max_schedules: int = 100) -> SchedulerCycleResult:
        if (
            isinstance(max_schedules, bool)
            or not isinstance(max_schedules, int)
            or max_schedules < 1
        ):
            raise ScheduleValidationError(
                "max_schedules must be a positive integer"
            )

        now = normalize_utc(self.clock())
        schedules = self.task_store.list_due_automation_schedules(
            now, limit=max_schedules
        )

        created_ids: list[str] = []
        errors: list[str] = []

        for schedule in schedules:
            schedule_id = schedule["schedule_id"]

            try:
                scheduled_for = datetime.fromisoformat(
                    schedule["next_run_at"]
                )
                occurrences, next_run = calculate_due_occurrences(
                    scheduled_for,
                    schedule["interval_seconds"],
                    now,
                    max_catch_up=1,
                )
                if not occurrences:
                    continue

                occurrence = occurrences[0]
                identity = (
                    f"{schedule_id}:{occurrence.isoformat()}"
                )
                digest = hashlib.sha256(
                    identity.encode("utf-8")
                ).hexdigest()[:32]

                # Local import avoids a module-level circular dependency.
                from orchestration.task_engine import Task

                task = Task(
                    f"sched-{digest}",
                    schedule["title"],
                    schedule["description"],
                    tuple(schedule["required_capabilities"]),
                    max_retries=schedule["max_retries"],
                )

                persisted, run, updated_schedule = (
                    self.task_engine.create_scheduled_occurrence(
                        schedule_id,
                        occurrence,
                        next_run,
                        task,
                    )
                )
                created_ids.append(persisted.task_id)

            except Exception as exc:
                errors.append(
                    f"{schedule_id}: {type(exc).__name__}: {exc}"
                )

        return SchedulerCycleResult(
            created=len(created_ids),
            failed=len(errors),
            task_ids=tuple(created_ids),
            errors=tuple(errors),
        )
