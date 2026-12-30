import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from orchestration.task_engine import TaskStatus
from orchestration.worker_dispatcher import WorkerDispatcher
from orchestration.worker_runner import WorkerOutcomeStatus


class WorkerDispatcherTests(unittest.TestCase):

    def setUp(self):
        self.tasks = [
            SimpleNamespace(task_id="task-1", status=TaskStatus.ASSIGNED),
            SimpleNamespace(task_id="task-2", status=TaskStatus.PENDING),
            SimpleNamespace(task_id="task-3", status=TaskStatus.ASSIGNED),
            SimpleNamespace(task_id="task-4", status=TaskStatus.COMPLETED),
        ]
        self.store = Mock()
        self.store.all.return_value = tuple(self.tasks)
        self.runner = Mock()
        self.runner.run_task.return_value = SimpleNamespace(
            status=WorkerOutcomeStatus.COMPLETED
        )

    def test_dispatches_only_assigned_tasks(self):
        dispatcher = WorkerDispatcher(self.store, self.runner)

        report = dispatcher.run_once()

        self.assertEqual(report.scanned, 4)
        self.assertEqual(report.attempted, 2)
        self.assertEqual(
            [call.args[0] for call in self.runner.run_task.call_args_list],
            ["task-1", "task-3"],
        )

    def test_cycle_respects_maximum_task_limit(self):
        dispatcher = WorkerDispatcher(
            self.store, self.runner, max_tasks_per_cycle=1
        )

        report = dispatcher.run_once()

        self.assertEqual(report.attempted, 1)
        self.runner.run_task.assert_called_once_with("task-1")

    def test_runner_error_does_not_stop_later_tasks(self):
        self.runner.run_task.side_effect = [
            RuntimeError("temporary failure"),
            SimpleNamespace(status=WorkerOutcomeStatus.COMPLETED),
        ]
        dispatcher = WorkerDispatcher(self.store, self.runner)

        report = dispatcher.run_once()

        self.assertEqual(report.attempted, 2)
        self.assertEqual(len(report.errors), 1)
        self.assertEqual(report.errors[0][0], "task-1")
        self.assertEqual(len(report.outcomes), 1)

    def test_stop_during_cycle_prevents_next_task(self):
        event = threading.Event()

        def stop_after_first(task_id):
            event.set()
            return SimpleNamespace(status=WorkerOutcomeStatus.COMPLETED)

        self.runner.run_task.side_effect = stop_after_first
        dispatcher = WorkerDispatcher(
            self.store, self.runner, stop_event=event
        )

        report = dispatcher.run_once()

        self.assertEqual(report.attempted, 1)
        self.runner.run_task.assert_called_once_with("task-1")

    def test_stop_sets_stop_event(self):
        event = threading.Event()
        dispatcher = WorkerDispatcher(
            self.store, self.runner, stop_event=event
        )

        dispatcher.stop()

        self.assertTrue(event.is_set())

    def test_invalid_poll_interval_is_rejected(self):
        for value in (0, -1, True, float("nan"), float("inf")):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    WorkerDispatcher(
                        self.store, self.runner, poll_interval=value
                    )

    def test_invalid_cycle_limit_is_rejected(self):
        for value in (0, -1, True, 1.5):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    WorkerDispatcher(
                        self.store, self.runner,
                        max_tasks_per_cycle=value
                    )

    def test_missing_dependencies_are_rejected(self):
        with self.assertRaises(ValueError):
            WorkerDispatcher(None, self.runner)

        with self.assertRaises(ValueError):
            WorkerDispatcher(self.store, None)


    def test_scheduler_failure_does_not_stop_dispatcher(self):
        event = threading.Event()

        class StopAfterWaitEvent:
            def is_set(self):
                return event.is_set()

            def wait(self, timeout=None):
                event.set()
                return True

            def set(self):
                event.set()

        scheduler = Mock()
        scheduler.run_once.side_effect = RuntimeError("scheduler failure")

        dispatcher = WorkerDispatcher(
            self.store,
            self.runner,
            stop_event=StopAfterWaitEvent(),
            scheduler=scheduler,
        )

        dispatcher.run_forever()

        scheduler.run_once.assert_called_once_with()
        self.store.all.assert_called_once_with()
        self.assertEqual(self.runner.run_task.call_count, 2)

    def test_scheduler_runs_before_task_dispatch(self):
        event = threading.Event()
        order = []

        class StopAfterWaitEvent:
            def is_set(self):
                return event.is_set()

            def wait(self, timeout=None):
                event.set()
                return True

            def set(self):
                event.set()

        scheduler = Mock()
        scheduler.run_once.side_effect = lambda: order.append("scheduler")
        self.store.all.side_effect = lambda: (
            order.append("dispatch") or tuple(self.tasks)
        )

        dispatcher = WorkerDispatcher(
            self.store,
            self.runner,
            stop_event=StopAfterWaitEvent(),
            scheduler=scheduler,
        )

        dispatcher.run_forever()

        self.assertEqual(order, ["scheduler", "dispatch"])


if __name__ == "__main__":
    unittest.main()

