from __future__ import annotations

import logging
import math
import threading
from dataclasses import dataclass

from orchestration.task_engine import TaskStatus
from orchestration.worker_runner import WorkerOutcomeStatus


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class DispatchReport:
    scanned: int
    attempted: int
    outcomes: tuple
    errors: tuple


class WorkerDispatcher:
    """Polls persistent storage and dispatches assigned tasks."""

    def __init__(
        self,
        store,
        runner,
        poll_interval=5.0,
        max_tasks_per_cycle=10,
        stop_event=None,
        scheduler=None,
    ):
        if (
            isinstance(poll_interval, bool)
            or not isinstance(poll_interval, (int, float))
            or not math.isfinite(poll_interval)
            or poll_interval <= 0
        ):
            raise ValueError("poll_interval must be a positive finite number")

        if (
            isinstance(max_tasks_per_cycle, bool)
            or not isinstance(max_tasks_per_cycle, int)
            or max_tasks_per_cycle <= 0
        ):
            raise ValueError("max_tasks_per_cycle must be a positive integer")

        if store is None or runner is None:
            raise ValueError("store and runner are required")

        self.store = store
        self.runner = runner
        self.poll_interval = float(poll_interval)
        self.max_tasks_per_cycle = max_tasks_per_cycle
        self.stop_event = stop_event or threading.Event()
        self.scheduler = scheduler

    def run_once(self):
        """Run one bounded dispatch cycle."""
        tasks = self.store.all()
        assigned = [
            task for task in tasks
            if task.status == TaskStatus.ASSIGNED
        ]

        outcomes = []
        errors = []
        attempted = 0

        for task in assigned[:self.max_tasks_per_cycle]:
            if self.stop_event.is_set():
                break

            attempted += 1

            try:
                outcome = self.runner.run_task(task.task_id)
                outcomes.append(outcome)
            except Exception as exc:
                errors.append(
                    (task.task_id, f"{type(exc).__name__}: {exc}")
                )

        return DispatchReport(
            scanned=len(tasks),
            attempted=attempted,
            outcomes=tuple(outcomes),
            errors=tuple(errors),
        )

    def run_forever(self):
        """Schedule due tasks and dispatch work until stopped."""
        while not self.stop_event.is_set():
            if self.scheduler is not None:
                try:
                    self.scheduler.run_once()
                except Exception:
                    import logging
                    logging.getLogger(__name__).exception(
                        "Automation scheduler cycle failed"
                    )

            if self.stop_event.is_set():
                break

            self.run_once()
            self.stop_event.wait(self.poll_interval)

    def stop(self):
        """Request graceful dispatcher shutdown."""
        self.stop_event.set()


