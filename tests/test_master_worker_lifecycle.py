import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from master.agent import MasterAgent


class FakeDispatcher:
    def __init__(self, store, runner, **kwargs):
        self.store = store
        self.runner = runner
        self.started = threading.Event()
        self.release = threading.Event()
        self.ignore_stop = False

    def run_forever(self):
        self.started.set()
        self.release.wait()

    def stop(self):
        if not self.ignore_stop:
            self.release.set()


class MasterWorkerLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(__file__).resolve().parents[1]
        self.config_path = self.root / "config" / "business_team.json"
        self.temp_dir = __import__("tempfile").TemporaryDirectory()
        self.database_path = Path(self.temp_dir.name) / "tasks.db"

    def tearDown(self):
        self.temp_dir.cleanup()

    def make_master(self):
        return MasterAgent.load(self.config_path, self.database_path)

    def test_workers_do_not_start_automatically(self):
        with self.make_master() as master:
            self.assertIsNone(master.worker_dispatcher)
            self.assertFalse(master.status()["workers_running"])

    def test_explicit_start_starts_dispatcher(self):
        with patch("master.agent.WorkerDispatcher", FakeDispatcher):
            master = self.make_master()
            try:
                dispatcher = master.start_workers()
                self.assertIs(dispatcher, master.worker_dispatcher)
                self.assertTrue(dispatcher.started.wait(2))
                self.assertTrue(master.status()["workers_running"])
            finally:
                master.close()

    def test_duplicate_start_is_rejected(self):
        with patch("master.agent.WorkerDispatcher", FakeDispatcher):
            master = self.make_master()
            try:
                master.start_workers()
                with self.assertRaises(RuntimeError):
                    master.start_workers()
            finally:
                master.close()

    def test_stop_workers_waits_for_thread(self):
        with patch("master.agent.WorkerDispatcher", FakeDispatcher):
            master = self.make_master()
            master.start_workers()
            self.assertTrue(master.worker_dispatcher.started.wait(2))

            self.assertTrue(master.stop_workers(timeout=2))
            self.assertIsNone(master._worker_thread)
            master.close()

    def test_timeout_keeps_store_open(self):
        with patch("master.agent.WorkerDispatcher", FakeDispatcher):
            master = self.make_master()
            dispatcher = master.start_workers()
            self.assertTrue(dispatcher.started.wait(2))
            dispatcher.ignore_stop = True

            try:
                with self.assertRaises(TimeoutError):
                    master.close()
                self.assertFalse(master._closed)
                self.assertIsNotNone(master._worker_thread)
                self.assertTrue(master.database_path.exists())
            finally:
                dispatcher.release.set()
                self.assertTrue(master.stop_workers(timeout=2))
                master.close()

    def test_close_stops_workers_before_closing_store(self):
        with patch("master.agent.WorkerDispatcher", FakeDispatcher):
            master = self.make_master()
            master.start_workers()
            self.assertTrue(master.worker_dispatcher.started.wait(2))

            worker_thread = master._worker_thread
            original_close = master.store.close
            close_calls = []

            def checked_close():
                self.assertFalse(worker_thread.is_alive())
                close_calls.append(True)
                original_close()

            with patch.object(master.store, "close", side_effect=checked_close):
                master.close()
                master.close()

            self.assertEqual(len(close_calls), 1)
            self.assertTrue(master._closed)

    def test_invalid_startup_settings_leave_no_thread(self):
        master = self.make_master()
        try:
            with self.assertRaises(ValueError):
                master.start_workers(poll_interval=0)
            self.assertIsNone(master._worker_thread)
            self.assertIsNone(master.worker_dispatcher)
        finally:
            master.close()


if __name__ == "__main__":
    unittest.main()

