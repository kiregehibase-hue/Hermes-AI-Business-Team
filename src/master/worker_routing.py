"""Worker lifecycle and handler routing for the Hermes master agent."""

from __future__ import annotations

import math
import threading
from pathlib import Path

from orchestration.automation_scheduler import AutomationScheduler
from orchestration.handler_registry import HandlerRegistry
from orchestration.task_engine import TaskEngine
from orchestration.task_store import TaskStore
from orchestration.worker_dispatcher import WorkerDispatcher
from orchestration.worker_runner import WorkerRunner
from agents.registry import AgentRegistry


class WorkerRoutingService:
    """Manages worker threads, dispatchers, and handler registration."""

    def __init__(self, store, registry, handler_registry, database_path, config):
        self.store = store
        self.registry = registry
        self.handler_registry = handler_registry
        self.database_path = Path(database_path)
        self.config = config
        self._closed = False
        self.worker_runner = None
        self.worker_dispatcher = None
        self._worker_thread = None

    @property
    def workers_running(self) -> bool:
        return (
            self._worker_thread is not None
            and self._worker_thread.is_alive()
        )

    def register_handler(self, team, handler) -> None:
        """Register one explicit handler for a configured team."""
        if self._closed:
            raise RuntimeError("WorkerRoutingService is closed")
        if self.workers_running:
            raise RuntimeError("Stop workers before changing handlers")
        self.handler_registry.register_team(team, handler)

        try:
            agent = self.registry.get(team)
        except KeyError:
            agent = None
        if agent is not None and agent.agent_id == team and agent.team == team:
            self.handler_registry.register_agent(team, handler)

    def register_agent_handler(self, agent_id, handler) -> None:
        """Register a handler for exactly one enabled specialist."""
        if self._closed:
            raise RuntimeError("WorkerRoutingService is closed")
        if self.workers_running:
            raise RuntimeError("Stop workers before changing handlers")

        try:
            agent = self.registry.get(agent_id)
        except (KeyError, TypeError):
            raise ValueError(f"Unknown agent: {agent_id}") from None

        if not agent.enabled:
            raise ValueError(f"Agent is disabled: {agent_id}")

        self.handler_registry.register_agent(agent_id, handler)

    def start_workers(
        self,
        handlers=None,
        worker_id=None,
        lease_seconds=300,
        poll_interval=5.0,
        max_tasks_per_cycle=10,
    ) -> WorkerDispatcher:
        """Start a dispatcher with a SQLite connection owned by its thread."""
        if self._closed:
            raise RuntimeError("WorkerRoutingService is closed")

        if self._worker_thread is not None:
            if self._worker_thread.is_alive():
                raise RuntimeError("Workers are already running")
            self._worker_thread = None
            self.worker_dispatcher = None
            self.worker_runner = None

        if handlers is not None:
            for capability, handler in handlers.items():
                if isinstance(capability, str) and capability.startswith("team:"):
                    self.register_handler(capability[5:], handler)
                else:
                    self.handler_registry.register(capability, handler)

        handler_snapshot = dict(self.handler_registry.handlers)
        agent_handler_snapshot = dict(self.handler_registry.agent_handlers)
        stop_event = threading.Event()

        placeholder_runner = WorkerRunner(
            store=self.store,
            handlers=handler_snapshot,
            agent_handlers=agent_handler_snapshot,
            worker_id=worker_id,
            lease_seconds=lease_seconds,
        )
        dispatcher = WorkerDispatcher(
            store=self.store,
            runner=placeholder_runner,
            poll_interval=poll_interval,
            max_tasks_per_cycle=max_tasks_per_cycle,
            stop_event=stop_event,
        )

        def run_worker():
            worker_store = None
            try:
                worker_store = TaskStore(self.database_path)
                worker_runner = WorkerRunner(
                    store=worker_store,
                    handlers=handler_snapshot,
                    agent_handlers=agent_handler_snapshot,
                    worker_id=worker_id,
                    lease_seconds=lease_seconds,
                )
                worker_engine = TaskEngine(
                    store=worker_store,
                    registry=self.registry,
                )
                scheduler = AutomationScheduler(
                    task_engine=worker_engine,
                    task_store=worker_store,
                )
                dispatcher.store = worker_store
                dispatcher.runner = worker_runner
                dispatcher.scheduler = scheduler
                self.worker_runner = worker_runner
                dispatcher.run_forever()
            finally:
                if worker_store is not None:
                    worker_store.close()

        thread = threading.Thread(
            target=run_worker,
            name="hermes-business-worker-dispatcher",
            daemon=True,
        )
        self.worker_runner = placeholder_runner
        self.worker_dispatcher = dispatcher
        self._worker_thread = thread

        try:
            thread.start()
        except Exception:
            self._worker_thread = None
            self.worker_dispatcher = None
            self.worker_runner = None
            raise

        return dispatcher

    def stop_workers(self, timeout=30.0) -> bool:
        """Request worker shutdown and wait; return False if still running."""
        if (
            isinstance(timeout, bool)
            or not isinstance(timeout, (int, float))
            or not math.isfinite(timeout)
            or timeout < 0
        ):
            raise ValueError("timeout must be a non-negative finite number")

        thread = self._worker_thread
        dispatcher = self.worker_dispatcher

        if thread is None:
            return True

        if thread is threading.current_thread():
            raise RuntimeError("Workers cannot join their own thread")

        if dispatcher is not None:
            dispatcher.stop()

        thread.join(timeout)

        if thread.is_alive():
            return False

        self._worker_thread = None
        self.worker_dispatcher = None
        self.worker_runner = None
        return True

    def close(self) -> None:
        if self._closed:
            return

        if not self.stop_workers():
            raise TimeoutError(
                "Workers did not stop; TaskStore remains open"
            )

        self._closed = True
