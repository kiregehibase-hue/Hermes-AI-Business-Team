import tempfile
import unittest
from pathlib import Path

from orchestration.task_engine import Task, TaskStatus
from orchestration.task_store import TaskStore
from orchestration.worker_runner import (
    LeaseLostError,
    WorkerOutcomeStatus,
    WorkerRunner,
)


class WorkerRunnerTests(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.store = TaskStore(Path(self.temp_dir.name) / "tasks.db")

        task = Task(
            "worker-001",
            "Worker test",
            "Test registered worker execution",
            ("testing",),
        )
        task.status = TaskStatus.ASSIGNED
        task.assigned_agent = "test-agent"
        self.store.save(task)

    def tearDown(self):
        self.store.close()
        self.temp_dir.cleanup()

    def make_runner(self, handler, **kwargs):
        return WorkerRunner(
            self.store,
            handlers={"testing": handler},
            worker_id="worker-test",
            **kwargs,
        )

    def reassign(self):
        task = self.store.get("worker-001")
        task.status = TaskStatus.ASSIGNED
        task.assigned_agent = "test-agent"
        self.store.save(task)

    def test_success_completes_task_with_fenced_lease(self):
        runner = self.make_runner(lambda task, context: "completed result")

        outcome = runner.run_task("worker-001")

        self.assertEqual(outcome.status, WorkerOutcomeStatus.COMPLETED)
        self.assertEqual(outcome.task.result, "completed result")
        self.assertEqual(outcome.task.status, TaskStatus.COMPLETED)
        self.assertEqual(outcome.task.lease_owner, None)
        self.assertEqual(outcome.task.attempts, 1)

    def test_handler_failure_returns_task_to_pending_for_retry(self):
        runner = self.make_runner(
            lambda task, context: (_ for _ in ()).throw(
                RuntimeError("temporary failure")
            )
        )

        outcome = runner.run_task("worker-001")

        self.assertEqual(outcome.status, WorkerOutcomeStatus.FAILED)
        stored = self.store.get("worker-001")
        self.assertEqual(stored.status, TaskStatus.PENDING)
        self.assertIsNone(stored.lease_owner)
        self.assertIsNone(stored.lease_expires_at)
        self.assertIn("temporary failure", stored.last_error)

    def test_retry_can_succeed_after_reassignment(self):
        calls = []

        def handler(task, context):
            calls.append(task.attempts)
            if len(calls) == 1:
                raise RuntimeError("retry me")
            return "second attempt succeeded"

        runner = self.make_runner(handler)

        first = runner.run_task("worker-001")
        self.assertEqual(first.status, WorkerOutcomeStatus.FAILED)
        self.assertEqual(
            self.store.get("worker-001").status,
            TaskStatus.PENDING,
        )

        self.reassign()
        second = runner.run_task("worker-001")

        self.assertEqual(second.status, WorkerOutcomeStatus.COMPLETED)
        self.assertEqual(second.task.result, "second attempt succeeded")
        self.assertEqual(second.task.attempts, 2)

    def test_assigned_specialist_never_falls_back_to_another_handler(self):
        calls = []

        def wrong_handler(task, context):
            calls.append(task.assigned_agent)
            return "wrong specialist executed"

        runner = WorkerRunner(
            self.store,
            handlers={
                "testing": lambda task, context: "capability fallback executed"
            },
            agent_handlers={"other-agent": wrong_handler},
            worker_id="worker-test",
        )

        outcome = runner.run_task("worker-001")

        self.assertEqual(outcome.status, WorkerOutcomeStatus.NO_HANDLER)
        self.assertEqual(calls, [])
        stored = self.store.get("worker-001")
        self.assertEqual(stored.status, TaskStatus.ASSIGNED)
        self.assertEqual(stored.assigned_agent, "test-agent")

    def test_unregistered_capability_does_not_claim_task(self):
        runner = WorkerRunner(
            self.store,
            handlers={},
            worker_id="worker-test",
        )

        outcome = runner.run_task("worker-001")

        self.assertEqual(outcome.status, WorkerOutcomeStatus.NO_HANDLER)
        self.assertEqual(
            self.store.get("worker-001").status,
            TaskStatus.ASSIGNED,
        )

    def test_partial_capability_match_does_not_claim_task(self):
        task = self.store.get("worker-001")
        task.required_capabilities = ("testing", "unregistered")
        self.store.save(task)

        runner = self.make_runner(lambda task, context: "must not execute")
        outcome = runner.run_task("worker-001")

        self.assertEqual(outcome.status, WorkerOutcomeStatus.NO_HANDLER)
        self.assertEqual(
            self.store.get("worker-001").status,
            TaskStatus.ASSIGNED,
        )

    def test_multiple_registered_capabilities_are_rejected(self):
        task = self.store.get("worker-001")
        task.required_capabilities = ("testing", "quality")
        self.store.save(task)

        runner = WorkerRunner(
            self.store,
            handlers={
                "testing": lambda task, context: "first",
                "quality": lambda task, context: "second",
            },
            worker_id="worker-test",
        )

        outcome = runner.run_task("worker-001")

        self.assertEqual(outcome.status, WorkerOutcomeStatus.NO_HANDLER)
        self.assertEqual(
            self.store.get("worker-001").status,
            TaskStatus.ASSIGNED,
        )

    def test_already_claimed_task_is_not_claimed_again(self):
        claimed = self.store.claim_assigned_task(
            "worker-001", "other-worker", 300
        )
        self.assertIsNotNone(claimed)

        runner = self.make_runner(lambda task, context: "unexpected")
        outcome = runner.run_task("worker-001")

        self.assertEqual(outcome.status, WorkerOutcomeStatus.NOT_CLAIMED)

    def test_lost_lease_prevents_completion(self):
        def handler(task, context):
            self.store._connection.execute(
                """
                UPDATE tasks
                SET lease_expires_at = '2000-01-01T00:00:00+00:00'
                WHERE task_id = ?
                """,
                (task.task_id,),
            )
            self.store._connection.commit()
            return "must not complete"

        runner = self.make_runner(handler)
        outcome = runner.run_task("worker-001")

        self.assertEqual(outcome.status, WorkerOutcomeStatus.LEASE_LOST)
        self.assertEqual(
            self.store.get("worker-001").status,
            TaskStatus.RUNNING,
        )

    def test_handler_can_renew_lease_and_save_checkpoint(self):
        def handler(task, context):
            renewed = context.renew()
            self.assertEqual(renewed.lease_owner, "worker-test")

            checkpoint = context.checkpoint(
                {"stage": "research", "progress": 50}
            )
            self.assertEqual(checkpoint["payload"]["stage"], "research")
            return "finished"

        runner = self.make_runner(handler)
        outcome = runner.run_task("worker-001")

        self.assertEqual(outcome.status, WorkerOutcomeStatus.COMPLETED)
        saved = self.store.get_latest_checkpoint("worker-001")
        self.assertEqual(saved["payload"]["progress"], 50)

    def test_handler_can_read_latest_checkpoint_under_valid_lease(self):
        def handler(task, context):
            context.checkpoint({"stage": "planning", "progress": 40})
            latest = context.latest_checkpoint()
            self.assertEqual(latest["payload"]["stage"], "planning")
            self.assertEqual(latest["payload"]["progress"], 40)
            return "recovered"

        runner = self.make_runner(handler)
        outcome = runner.run_task("worker-001")

        self.assertEqual(outcome.status, WorkerOutcomeStatus.COMPLETED)

    def test_latest_checkpoint_rejects_lost_lease(self):
        def handler(task, context):
            context.checkpoint({"stage": "saved"})
            self.store._connection.execute(
                """
                UPDATE tasks
                SET lease_expires_at = '2000-01-01T00:00:00+00:00'
                WHERE task_id = ?
                """,
                (task.task_id,),
            )
            self.store._connection.commit()

            with self.assertRaises(LeaseLostError):
                context.latest_checkpoint()

            return "not accepted"

        runner = self.make_runner(handler)
        outcome = runner.run_task("worker-001")

        self.assertEqual(outcome.status, WorkerOutcomeStatus.LEASE_LOST)

    def test_workflow_binding_uses_valid_lease(self):
        expected = {
            "workflow_id": "workflow-001",
            "stage": "market_definition",
        }
        lookups = []
        self.store.find_business_workflow_stage_for_task = (
            lambda task_id: lookups.append(task_id) or expected
        )

        def handler(task, context):
            binding = context.workflow_binding()
            self.assertEqual(binding, expected)
            return "binding verified"

        outcome = self.make_runner(handler).run_task("worker-001")

        self.assertEqual(outcome.status, WorkerOutcomeStatus.COMPLETED)
        self.assertEqual(lookups, ["worker-001"])

    def test_workflow_binding_returns_none_when_unmapped(self):
        lookups = []
        self.store.find_business_workflow_stage_for_task = (
            lambda task_id: lookups.append(task_id) or None
        )

        def handler(task, context):
            self.assertIsNone(context.workflow_binding())
            return "unmapped task"

        outcome = self.make_runner(handler).run_task("worker-001")

        self.assertEqual(outcome.status, WorkerOutcomeStatus.COMPLETED)
        self.assertEqual(lookups, ["worker-001"])

    def test_workflow_binding_rejects_lost_lease_before_lookup(self):
        lookups = []

        def lookup(task_id):
            lookups.append(task_id)
            return {"workflow_id": "workflow-001", "stage": "market_definition"}

        self.store.find_business_workflow_stage_for_task = lookup

        def handler(task, context):
            self.store._connection.execute(
                """
                UPDATE tasks
                SET lease_expires_at = '2000-01-01T00:00:00+00:00'
                WHERE task_id = ?
                """,
                (task.task_id,),
            )
            self.store._connection.commit()

            with self.assertRaises(LeaseLostError):
                context.workflow_binding()

            return "must not complete"

        outcome = self.make_runner(handler).run_task("worker-001")

        self.assertEqual(outcome.status, WorkerOutcomeStatus.LEASE_LOST)
        self.assertEqual(lookups, [])

    def test_workflow_stage_checkpoint_reads_completed_upstream_checkpoint(self):
        source = Task(
            "upstream-001",
            "Upstream script",
            "Create the initial script",
            ("testing",),
        )
        source.status = TaskStatus.COMPLETED
        source.assigned_agent = "script-agent"
        self.store.save(source)

        payload = {
            "schema_version": 1,
            "kind": "youtube_production_stage",
            "workflow": "youtube_production",
            "workflow_id": "workflow-001",
            "task_id": "upstream-001",
            "stage": "script",
            "status": "completed",
        }
        saved = self.store.save_checkpoint("upstream-001", payload)

        self.store.find_business_workflow_stage_for_task = lambda task_id: {
            "workflow_id": "workflow-001",
            "stage": "script_analysis",
        }
        self.store.get_business_workflow = lambda workflow_id: {
            "workflow_id": workflow_id,
            "stages": ["script", "script_analysis"],
            "stage_task_ids": {
                "script": "upstream-001",
                "script_analysis": "worker-001",
            },
            "stage_progress": {
                "script": "completed",
                "script_analysis": "pending",
            },
        }

        def handler(task, context):
            checkpoint = context.workflow_stage_checkpoint("script")
            self.assertEqual(checkpoint["task_id"], "upstream-001")
            self.assertEqual(checkpoint["checkpoint_number"], saved["checkpoint_number"])
            self.assertEqual(checkpoint["payload"], payload)
            return "upstream checkpoint verified"

        outcome = self.make_runner(handler).run_task("worker-001")
        self.assertEqual(outcome.status, WorkerOutcomeStatus.COMPLETED)

    def test_workflow_stage_checkpoint_rejects_incomplete_upstream_stage(self):
        self.store.find_business_workflow_stage_for_task = lambda task_id: {
            "workflow_id": "workflow-001",
            "stage": "script_analysis",
        }
        self.store.get_business_workflow = lambda workflow_id: {
            "workflow_id": workflow_id,
            "stages": ["script", "script_analysis"],
            "stage_task_ids": {
                "script": "upstream-001",
                "script_analysis": "worker-001",
            },
            "stage_progress": {
                "script": "pending",
                "script_analysis": "pending",
            },
        }

        def handler(task, context):
            self.assertIsNone(context.workflow_stage_checkpoint("script"))
            return "incomplete stage rejected"

        outcome = self.make_runner(handler).run_task("worker-001")
        self.assertEqual(outcome.status, WorkerOutcomeStatus.COMPLETED)

    def test_workflow_stage_checkpoint_rejects_wrong_current_task_mapping(self):
        self.store.find_business_workflow_stage_for_task = lambda task_id: {
            "workflow_id": "workflow-001",
            "stage": "script_analysis",
        }
        self.store.get_business_workflow = lambda workflow_id: {
            "workflow_id": workflow_id,
            "stages": ["script", "script_analysis"],
            "stage_task_ids": {
                "script": "upstream-001",
                "script_analysis": "another-task",
            },
            "stage_progress": {"script": "completed"},
        }

        def handler(task, context):
            self.assertIsNone(context.workflow_stage_checkpoint("script"))
            return "incorrect task mapping rejected"

        outcome = self.make_runner(handler).run_task("worker-001")
        self.assertEqual(outcome.status, WorkerOutcomeStatus.COMPLETED)

    def test_workflow_stage_checkpoint_rejects_missing_upstream_checkpoint(self):
        source = Task(
            "upstream-001",
            "Upstream script",
            "Create the initial script",
            ("testing",),
        )
        source.status = TaskStatus.COMPLETED
        source.assigned_agent = "script-agent"
        self.store.save(source)

        self.store.find_business_workflow_stage_for_task = lambda task_id: {
            "workflow_id": "workflow-001",
            "stage": "script_analysis",
        }
        self.store.get_business_workflow = lambda workflow_id: {
            "workflow_id": workflow_id,
            "stages": ["script", "script_analysis"],
            "stage_task_ids": {
                "script": "upstream-001",
                "script_analysis": "worker-001",
            },
            "stage_progress": {"script": "completed"},
        }

        def handler(task, context):
            self.assertIsNone(context.workflow_stage_checkpoint("script"))
            return "missing checkpoint rejected"

        outcome = self.make_runner(handler).run_task("worker-001")
        self.assertEqual(outcome.status, WorkerOutcomeStatus.COMPLETED)

    def test_workflow_stage_checkpoint_rejects_lost_lease_before_workflow_lookup(self):
        workflow_reads = []
        self.store.find_business_workflow_stage_for_task = lambda task_id: {
            "workflow_id": "workflow-001",
            "stage": "script_analysis",
        }
        self.store.get_business_workflow = (
            lambda workflow_id: workflow_reads.append(workflow_id)
        )

        def handler(task, context):
            self.store._connection.execute(
                """
                UPDATE tasks
                SET lease_expires_at = '2000-01-01T00:00:00+00:00'
                WHERE task_id = ?
                """,
                (task.task_id,),
            )
            self.store._connection.commit()

            with self.assertRaises(LeaseLostError):
                context.workflow_stage_checkpoint("script")

            return "must not complete"

        outcome = self.make_runner(handler).run_task("worker-001")
        self.assertEqual(outcome.status, WorkerOutcomeStatus.LEASE_LOST)
        self.assertEqual(workflow_reads, [])
    def test_workflow_stage_spec_returns_valid_persisted_spec(self):
        expected = {
            "role_id": "researcher",
            "title": "Market definition",
            "instructions": "Define the target market.",
            "required_capabilities": ["youtube:production"],
            "max_retries": 2,
        }
        self.store.find_business_workflow_stage_for_task = lambda task_id: {
            "workflow_id": "workflow-001",
            "stage": "market_definition",
        }
        self.store.get_business_workflow = lambda workflow_id: {
            "workflow_id": workflow_id,
            "stages": ["market_definition"],
            "stage_task_ids": {"market_definition": "worker-001"},
            "stage_specs": {"market_definition": expected},
        }

        def handler(task, context):
            self.assertEqual(context.workflow_stage_spec(), expected)
            return "stage specification verified"

        outcome = self.make_runner(handler).run_task("worker-001")
        self.assertEqual(outcome.status, WorkerOutcomeStatus.COMPLETED)

    def test_workflow_stage_spec_returns_none_when_unmapped(self):
        workflow_reads = []
        self.store.find_business_workflow_stage_for_task = lambda task_id: None
        self.store.get_business_workflow = (
            lambda workflow_id: workflow_reads.append(workflow_id)
        )

        def handler(task, context):
            self.assertIsNone(context.workflow_stage_spec())
            return "unmapped"

        outcome = self.make_runner(handler).run_task("worker-001")
        self.assertEqual(outcome.status, WorkerOutcomeStatus.COMPLETED)
        self.assertEqual(workflow_reads, [])

    def test_workflow_stage_spec_rejects_wrong_task_mapping(self):
        self.store.find_business_workflow_stage_for_task = lambda task_id: {
            "workflow_id": "workflow-001",
            "stage": "market_definition",
        }
        self.store.get_business_workflow = lambda workflow_id: {
            "workflow_id": workflow_id,
            "stages": ["market_definition"],
            "stage_task_ids": {"market_definition": "another-task"},
            "stage_specs": {},
        }

        def handler(task, context):
            self.assertIsNone(context.workflow_stage_spec())
            return "wrong task mapping rejected"

        outcome = self.make_runner(handler).run_task("worker-001")
        self.assertEqual(outcome.status, WorkerOutcomeStatus.COMPLETED)

    def test_workflow_stage_spec_rejects_invalid_specification(self):
        invalid_specs = [
            {"role_id": "researcher"},
            {
                "role_id": "researcher",
                "title": "Market definition",
                "instructions": "Define the market.",
                "required_capabilities": ["youtube:production", "youtube:production"],
                "max_retries": 1,
            },
            {
                "role_id": "researcher",
                "title": "Market definition",
                "instructions": "Define the market.",
                "required_capabilities": ["youtube:production"],
                "max_retries": True,
            },
        ]

        for invalid_spec in invalid_specs:
            with self.subTest(invalid_spec=invalid_spec):
                self.store.find_business_workflow_stage_for_task = lambda task_id: {
                    "workflow_id": "workflow-001",
                    "stage": "market_definition",
                }
                self.store.get_business_workflow = lambda workflow_id: {
                    "workflow_id": workflow_id,
                    "stages": ["market_definition"],
                    "stage_task_ids": {"market_definition": "worker-001"},
                    "stage_specs": {"market_definition": invalid_spec},
                }

                def handler(task, context):
                    self.assertIsNone(context.workflow_stage_spec())
                    return "invalid specification rejected"

                self.reassign()
                outcome = self.make_runner(handler).run_task("worker-001")
                self.assertEqual(outcome.status, WorkerOutcomeStatus.COMPLETED)

    def test_workflow_stage_spec_rejects_lost_lease_before_lookup(self):
        workflow_reads = []
        self.store.find_business_workflow_stage_for_task = lambda task_id: {
            "workflow_id": "workflow-001",
            "stage": "market_definition",
        }
        self.store.get_business_workflow = (
            lambda workflow_id: workflow_reads.append(workflow_id)
        )

        def handler(task, context):
            self.store._connection.execute(
                """
                UPDATE tasks
                SET lease_expires_at = '2000-01-01T00:00:00+00:00'
                WHERE task_id = ?
                """,
                (task.task_id,),
            )
            self.store._connection.commit()

            with self.assertRaises(LeaseLostError):
                context.workflow_stage_spec()

            return "must not complete"

        outcome = self.make_runner(handler).run_task("worker-001")
        self.assertEqual(outcome.status, WorkerOutcomeStatus.LEASE_LOST)
        self.assertEqual(workflow_reads, [])

    def test_workflow_request_payload_returns_persisted_payload(self):
        expected = {
            "workflow": "youtube_production",
            "topic": "AI education",
            "target_duration_minutes": 10,
        }
        self.store.find_business_workflow_stage_for_task = lambda task_id: {
            "workflow_id": "workflow-001",
            "stage": "script",
        }
        self.store.get_business_workflow = lambda workflow_id: {
            "workflow_id": workflow_id,
            "stages": ["script"],
            "stage_task_ids": {"script": "worker-001"},
            "request_payload": expected,
        }

        def handler(task, context):
            result = context.workflow_request_payload()
            self.assertEqual(result, expected)
            self.assertIsNot(result, expected)
            return "request payload verified"

        outcome = self.make_runner(handler).run_task("worker-001")
        self.assertEqual(outcome.status, WorkerOutcomeStatus.COMPLETED)

    def test_workflow_request_payload_returns_none_when_unmapped(self):
        workflow_reads = []
        self.store.find_business_workflow_stage_for_task = lambda task_id: None
        self.store.get_business_workflow = (
            lambda workflow_id: workflow_reads.append(workflow_id)
        )

        def handler(task, context):
            self.assertIsNone(context.workflow_request_payload())
            return "unmapped request rejected"

        outcome = self.make_runner(handler).run_task("worker-001")
        self.assertEqual(outcome.status, WorkerOutcomeStatus.COMPLETED)
        self.assertEqual(workflow_reads, [])

    def test_workflow_request_payload_rejects_wrong_task_mapping(self):
        self.store.find_business_workflow_stage_for_task = lambda task_id: {
            "workflow_id": "workflow-001",
            "stage": "script",
        }
        self.store.get_business_workflow = lambda workflow_id: {
            "workflow_id": workflow_id,
            "stages": ["script"],
            "stage_task_ids": {"script": "another-task"},
            "request_payload": {"topic": "Must not be exposed"},
        }

        def handler(task, context):
            self.assertIsNone(context.workflow_request_payload())
            return "wrong task mapping rejected"

        outcome = self.make_runner(handler).run_task("worker-001")
        self.assertEqual(outcome.status, WorkerOutcomeStatus.COMPLETED)

    def test_workflow_request_payload_rejects_malformed_payload(self):
        invalid_payloads = [None, [], "invalid", 123]

        for payload in invalid_payloads:
            with self.subTest(payload=payload):
                self.store.find_business_workflow_stage_for_task = (
                    lambda task_id: {
                        "workflow_id": "workflow-001",
                        "stage": "script",
                    }
                )
                self.store.get_business_workflow = lambda workflow_id: {
                    "workflow_id": workflow_id,
                    "stages": ["script"],
                    "stage_task_ids": {"script": "worker-001"},
                    "request_payload": payload,
                }

                def handler(task, context):
                    self.assertIsNone(context.workflow_request_payload())
                    return "malformed payload rejected"

                self.reassign()
                outcome = self.make_runner(handler).run_task("worker-001")
                self.assertEqual(outcome.status, WorkerOutcomeStatus.COMPLETED)

    def test_workflow_request_payload_rejects_lost_lease(self):
        workflow_reads = []
        self.store.find_business_workflow_stage_for_task = lambda task_id: {
            "workflow_id": "workflow-001",
            "stage": "script",
        }
        self.store.get_business_workflow = (
            lambda workflow_id: workflow_reads.append(workflow_id)
        )

        def handler(task, context):
            self.store._connection.execute(
                """
                UPDATE tasks
                SET lease_expires_at = '2000-01-01T00:00:00+00:00'
                WHERE task_id = ?
                """,
                (task.task_id,),
            )
            self.store._connection.commit()

            with self.assertRaises(LeaseLostError):
                context.workflow_request_payload()

            return "must not complete"

        outcome = self.make_runner(handler).run_task("worker-001")
        self.assertEqual(outcome.status, WorkerOutcomeStatus.LEASE_LOST)
        self.assertEqual(workflow_reads, [])

    def test_invalid_lease_duration_is_rejected(self):
        for duration in (0, -1, True, float("nan"), float("inf")):
            with self.subTest(duration=duration):
                with self.assertRaises(ValueError):
                    WorkerRunner(self.store, lease_seconds=duration)

    def test_duplicate_handler_registration_is_rejected(self):
        runner = self.make_runner(lambda task, context: "ok")
        with self.assertRaises(ValueError):
            runner.register("testing", lambda task, context: "duplicate")

    def test_lost_lease_rejects_later_context_operations(self):
        def handler(task, context):
            self.store._connection.execute(
                """
                UPDATE tasks
                SET lease_expires_at = '2000-01-01T00:00:00+00:00'
                WHERE task_id = ?
                """,
                (task.task_id,),
            )
            self.store._connection.commit()

            with self.assertRaises(LeaseLostError):
                context.renew()

            with self.assertRaises(LeaseLostError):
                context.checkpoint({"stage": "late"})

            return "not accepted"

        runner = self.make_runner(handler)
        outcome = runner.run_task("worker-001")

        self.assertEqual(outcome.status, WorkerOutcomeStatus.LEASE_LOST)


    def test_handler_can_consume_exact_action_approval(self):
        payload = {"amount": 100, "currency": "INR"}

        def handler(task, context):
            approval_id = self.store.create_action_approval(
                task.task_id, "publish_video", "youtube/channel-1",
                payload, "test-approver", 60
            )
            self.assertTrue(context.authorize_action(
                approval_id, "publish_video", "youtube/channel-1", payload
            ))
            self.assertFalse(hasattr(context, "create_action_approval"))
            return "authorized"

        outcome = self.make_runner(handler).run_task("worker-001")
        self.assertEqual(outcome.status, WorkerOutcomeStatus.COMPLETED)

    def test_handler_cannot_consume_approval_for_modified_payload(self):
        payload = {"amount": 100, "currency": "INR"}

        def handler(task, context):
            approval_id = self.store.create_action_approval(
                task.task_id, "publish_video", "youtube/channel-1",
                payload, "test-approver", 60
            )
            self.assertFalse(context.authorize_action(
                approval_id, "publish_video", "youtube/channel-1",
                {"amount": 1000, "currency": "INR"}
            ))
            return "denied"

        outcome = self.make_runner(handler).run_task("worker-001")
        self.assertEqual(outcome.status, WorkerOutcomeStatus.COMPLETED)

    def test_action_authorization_rejects_expired_worker_lease(self):
        payload = {"amount": 100, "currency": "INR"}

        def handler(task, context):
            approval_id = self.store.create_action_approval(
                task.task_id, "publish_video", "youtube/channel-1",
                payload, "test-approver", 60
            )
            self.store._connection.execute(
                """
                UPDATE tasks
                SET lease_expires_at = '2000-01-01T00:00:00+00:00'
                WHERE task_id = ?
                """,
                (task.task_id,),
            )
            self.store._connection.commit()

            self.assertFalse(context.authorize_action(
                approval_id, "publish_video", "youtube/channel-1", payload
            ))
            return "must not complete"

        outcome = self.make_runner(handler).run_task("worker-001")
        self.assertEqual(outcome.status, WorkerOutcomeStatus.LEASE_LOST)


if __name__ == "__main__":
    unittest.main()
