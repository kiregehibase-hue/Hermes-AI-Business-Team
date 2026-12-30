from __future__ import annotations

from dataclasses import dataclass, field, fields
from enum import Enum
from datetime import datetime, timezone
import re
from typing import TYPE_CHECKING, Callable

if TYPE_CHECKING:
    from agents.registry import AgentRegistry
    from orchestration.task_store import TaskStore


_ID_PATTERN = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$")


class TaskStatus(str, Enum):
    PENDING = "pending"
    ASSIGNED = "assigned"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


@dataclass
class Task:
    task_id: str
    title: str
    description: str
    required_capabilities: tuple[str, ...]
    max_retries: int = 2
    status: TaskStatus = TaskStatus.PENDING
    assigned_agent: str | None = None
    attempts: int = 0
    result: str | None = None
    last_error: str | None = None
    created_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    updated_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    lease_owner: str | None = None
    lease_generation: int = 0
    lease_expires_at: str | None = None

    def __post_init__(self):
        if not _ID_PATTERN.fullmatch(self.task_id):
            raise ValueError("Invalid task_id")
        if not self.title.strip() or not self.description.strip():
            raise ValueError("Task title and description are required")
        if not self.required_capabilities:
            raise ValueError("Task requires at least one capability")
        if self.max_retries < 0:
            raise ValueError("max_retries cannot be negative")


class TaskEngine:
    """Task lifecycle manager with optional SQLite persistence."""

    def __init__(
        self,
        store: TaskStore | None = None,
        registry: AgentRegistry | None = None,
    ):
        self._tasks: dict[str, Task] = {}
        self._store = store
        self._registry = registry

        if self._store is not None:
            for task in self._store.all():
                if task.task_id in self._tasks:
                    raise ValueError(
                        f"Duplicate task in storage: {task.task_id}"
                    )
                self._tasks[task.task_id] = task

    def create(self, task: Task) -> Task:
        if task.task_id in self._tasks:
            raise ValueError(f"Duplicate task: {task.task_id}")

        if self._store is not None:
            self._store.save(task)

        self._tasks[task.task_id] = task
        return task

    def create_scheduled_occurrence(
        self, schedule_id, scheduled_for, next_run_at, task
    ):
        """Atomically create a scheduled task and synchronize the task cache."""
        if self._store is None:
            raise RuntimeError(
                "Scheduled occurrence creation requires a persistent TaskStore."
            )
        if not isinstance(task, Task):
            raise TypeError("task must be a Task instance.")

        persisted, run, schedule = self._store.create_scheduled_task_occurrence(
            schedule_id, scheduled_for, next_run_at, task
        )

        cached = self._tasks.get(persisted.task_id)
        if cached is None:
            self._tasks[persisted.task_id] = persisted
            cached = persisted
        else:
            for item in fields(Task):
                setattr(cached, item.name, getattr(persisted, item.name))

        return cached, run, schedule

    def create_and_assign_for_workflow_stage(
        self,
        workflow_id: str,
        stage: str,
        task: Task,
        agent_id: str,
    ) -> tuple[Task, dict]:
        """Atomically create, assign, and bind a task to a workflow stage."""
        if self._store is None:
            raise RuntimeError(
                "Workflow-stage task creation requires persistent storage"
            )
        if not isinstance(task, Task):
            raise TypeError("task must be a Task instance")

        persisted, workflow = (
            self._store.create_and_bind_business_workflow_stage_task(
                workflow_id, stage, task, agent_id
            )
        )

        cached = self._tasks.get(persisted.task_id)
        if cached is None:
            self._tasks[persisted.task_id] = persisted
            cached = persisted
        else:
            for item in fields(Task):
                setattr(cached, item.name, getattr(persisted, item.name))

        return cached, workflow

    def get(self, task_id: str) -> Task:
        return self._tasks[task_id]

    def all(self) -> tuple[Task, ...]:
        return tuple(self._tasks[key] for key in sorted(self._tasks))

    def _persist_change(
        self, task: Task, change: Callable[[], None]
    ) -> Task:
        previous = {
            item.name: getattr(task, item.name)
            for item in fields(Task)
        }

        change()

        try:
            if self._store is not None:
                self._store.save(task)
        except Exception:
            for name, value in previous.items():
                setattr(task, name, value)
            raise

        return task

    def assign(self, task_id: str, agent_id: str) -> Task:
        task = self.get(task_id)

        if task.status != TaskStatus.PENDING:
            raise ValueError("Only pending tasks can be assigned")
        if not agent_id.strip():
            raise ValueError("Agent ID is required")

        if self._registry is not None:
            try:
                agent = self._registry.get(agent_id)
            except KeyError:
                raise ValueError(f"Unknown agent: {agent_id}") from None

            if not agent.enabled:
                raise ValueError(f"Agent is disabled: {agent_id}")

            missing = (
                set(task.required_capabilities) - set(agent.capabilities)
            )
            if missing:
                raise ValueError(
                    f"Agent lacks required capabilities: {sorted(missing)}"
                )

            active_count = sum(
                1
                for other in self._tasks.values()
                if other.assigned_agent == agent_id
                and other.status in (
                    TaskStatus.ASSIGNED,
                    TaskStatus.RUNNING,
                )
            )

            if active_count >= agent.max_concurrency:
                raise ValueError(
                    f"Agent concurrency limit reached: {agent_id}"
                )

        def change():
            task.assigned_agent = agent_id
            task.status = TaskStatus.ASSIGNED
            self._touch(task)

        return self._persist_change(task, change)

    def claim(self, task_id: str) -> Task | None:
        """Atomically claim an assigned task using persistent storage."""
        if self._store is None:
            raise RuntimeError(
                "Atomic claiming requires persistent task storage"
            )

        task = self.get(task_id)
        claimed = self._store.claim_assigned_task(task_id)

        if claimed is None:
            return None

        for item in fields(Task):
            setattr(task, item.name, getattr(claimed, item.name))

        return task
    def start(self, task_id: str) -> Task:
        task = self.get(task_id)

        if task.status != TaskStatus.ASSIGNED:
            raise ValueError("Only assigned tasks can start")

        def change():
            task.status = TaskStatus.RUNNING
            task.attempts += 1
            self._touch(task)

        return self._persist_change(task, change)

    def complete(self, task_id: str, result: str) -> Task:
        task = self.get(task_id)

        if task.status != TaskStatus.RUNNING:
            raise ValueError("Only running tasks can complete")

        def change():
            task.result = result
            task.last_error = None
            task.status = TaskStatus.COMPLETED
            self._touch(task)

        return self._persist_change(task, change)

    def fail(self, task_id: str, error: str) -> Task:
        task = self.get(task_id)

        if task.status != TaskStatus.RUNNING:
            raise ValueError("Only running tasks can fail")
        if not error.strip():
            raise ValueError("Failure reason is required")

        def change():
            task.last_error = error
            task.assigned_agent = None

            if task.attempts <= task.max_retries:
                task.status = TaskStatus.PENDING
            else:
                task.status = TaskStatus.FAILED

            self._touch(task)

        return self._persist_change(task, change)

    def complete_for_lease(
        self,
        task_id: str,
        result: str,
        lease_owner: str,
        lease_generation: int,
    ) -> Task | None:
        """Complete a task using its current worker lease."""
        self.get(task_id)

        if self._store is None:
            raise RuntimeError("Task storage is not configured")

        updated_task = self._store.complete_task_for_lease(
            task_id,
            result,
            lease_owner,
            lease_generation,
        )

        if updated_task is None:
            return None

        self._tasks[task_id] = updated_task
        return updated_task

    def fail_for_lease(
        self,
        task_id: str,
        error: str,
        lease_owner: str,
        lease_generation: int,
    ) -> Task | None:
        """Fail a task using its current worker lease."""
        self.get(task_id)

        if self._store is None:
            raise RuntimeError("Task storage is not configured")

        updated_task = self._store.fail_task_for_lease(
            task_id,
            error,
            lease_owner,
            lease_generation,
        )

        if updated_task is None:
            return None

        self._tasks[task_id] = updated_task
        return updated_task
    def recover_business_workflow_stage_task(
        self,
        workflow_id: str,
        stage: str,
        task_id: str,
        now: datetime | None = None,
    ) -> tuple[Task | None, str]:
        """Recover one expired, mapped workflow-stage task."""
        if self._store is None:
            raise RuntimeError(
                "Workflow-stage recovery requires persistent storage"
            )
        if self._registry is None:
            return None, "registry_unavailable"

        workflow = self._store.get_business_workflow(workflow_id)
        if workflow is None:
            return None, "workflow_unavailable"

        if workflow["stage_task_ids"].get(stage) != task_id:
            return None, "mapping_mismatch"

        spec = workflow["stage_specs"].get(stage)
        if not isinstance(spec, dict):
            return None, "stage_spec_unavailable"

        blueprint = self._store.get_team_blueprint(workflow["team_id"])
        if blueprint is None:
            return None, "blueprint_unavailable"

        role = next(
            (
                item for item in blueprint.roles
                if item.role_id == spec.get("role_id")
            ),
            None,
        )
        if role is None:
            return None, "specialist_unavailable"

        agent_id = blueprint.agent_id_for(role)

        try:
            agent = self._registry.get(agent_id)
        except KeyError:
            return None, "specialist_unregistered"

        if agent.team != workflow["team_id"]:
            return None, "specialist_unavailable"
        if not agent.enabled:
            return None, "specialist_disabled"
        if not set(spec["required_capabilities"]).issubset(
            set(agent.capabilities)
        ):
            return None, "specialist_missing_capabilities"

        recovered, status = (
            self._store.recover_business_workflow_stage_task(
                workflow_id, stage, task_id, now=now
            )
        )

        if recovered is not None:
            if status in ("reassigned", "already_assigned"):
                if recovered.assigned_agent != agent_id:
                    raise RuntimeError(
                        "Recovered task specialist does not match registry"
                    )

            cached = self._tasks.get(recovered.task_id)
            if cached is None:
                self._tasks[recovered.task_id] = recovered
            else:
                for item in fields(Task):
                    setattr(
                        cached,
                        item.name,
                        getattr(recovered, item.name),
                    )
                recovered = cached

        return recovered, status
    def recover_expired_leases(
        self,
        now: datetime | None = None,
    ) -> tuple[Task, ...]:
        """Recover expired worker leases and synchronize in-memory tasks."""
        if self._store is None:
            raise RuntimeError("Task storage is not configured")

        recovered = self._store.recover_expired_leases(now)

        for task in recovered:
            self._tasks[task.task_id] = task

        return recovered
    def save_checkpoint(self, task_id: str, payload: dict) -> dict:
        task = self.get(task_id)

        if task.status != TaskStatus.RUNNING:
            raise ValueError("Only running tasks can save checkpoints")
        if self._store is None:
            raise RuntimeError("Checkpoint storage is not configured")

        return self._store.save_checkpoint(task_id, payload)

    def get_latest_checkpoint(self, task_id: str) -> dict | None:
        self.get(task_id)

        if self._store is None:
            raise RuntimeError("Checkpoint storage is not configured")

        return self._store.get_latest_checkpoint(task_id)

    def list_stale_tasks(
        self,
        timeout_seconds: int | float,
        now: datetime | None = None,
    ) -> tuple[dict, ...]:
        """List inactive assigned/running tasks without changing their state."""
        import math

        if (
            isinstance(timeout_seconds, bool)
            or not isinstance(timeout_seconds, (int, float))
            or not math.isfinite(timeout_seconds)
            or timeout_seconds <= 0
        ):
            raise ValueError("timeout_seconds must be a positive finite number")

        current_time = now or datetime.now(timezone.utc)

        if not isinstance(current_time, datetime):
            raise ValueError("now must be a datetime")

        if current_time.tzinfo is None or current_time.utcoffset() is None:
            raise ValueError("now must include timezone information")

        current_time = current_time.astimezone(timezone.utc)
        stale = []

        def parse_timestamp(value: str) -> datetime:
            try:
                parsed = datetime.fromisoformat(value)
            except (TypeError, ValueError) as exc:
                raise ValueError("Task activity timestamp is invalid") from exc

            if parsed.tzinfo is None or parsed.utcoffset() is None:
                raise ValueError("Task activity timestamp must include timezone")

            return parsed.astimezone(timezone.utc)

        for task in self.all():
            if task.status not in (TaskStatus.ASSIGNED, TaskStatus.RUNNING):
                continue

            last_activity = parse_timestamp(task.updated_at)
            checkpoint = None

            if self._store is not None:
                checkpoint = self._store.get_latest_checkpoint(task.task_id)

            if checkpoint is not None:
                checkpoint_time = parse_timestamp(checkpoint["created_at"])
                if checkpoint_time > last_activity:
                    last_activity = checkpoint_time

            idle_seconds = (
                current_time - last_activity
            ).total_seconds()

            if idle_seconds >= timeout_seconds:
                stale.append({
                    "task_id": task.task_id,
                    "status": task.status.value,
                    "assigned_agent": task.assigned_agent,
                    "last_activity_at": last_activity.isoformat(),
                    "idle_seconds": idle_seconds,
                    "checkpoint_number": (
                        checkpoint["checkpoint_number"]
                        if checkpoint is not None else None
                    ),
                })

        return tuple(stale)

    @staticmethod
    def _touch(task: Task) -> None:
        task.updated_at = datetime.now(timezone.utc).isoformat()

    def __len__(self) -> int:
        return len(self._tasks)
