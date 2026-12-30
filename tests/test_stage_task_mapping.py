import tempfile
import unittest
from pathlib import Path

from orchestration.task_engine import Task
from orchestration.task_store import TaskStore


class StageTaskMappingTests(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database = Path(self.temp_dir.name) / "mapping.db"
        self.store = TaskStore(self.database)

        from agents.registry import AgentDefinition

        agent = AgentDefinition(
            "mapping_test_research",
            "Research Specialist",
            "mapping_test_team",
            ("research",),
        )
        self.store.create_team_with_agents(
            "mapping_test_team",
            "Mapping Test Team",
            "testing",
            "Test stage-task persistence",
            (agent,),
        )

        self.task = Task(
            "mapping-task-001",
            "Research market",
            "Research market demand",
            ("research",),
        )

    def tearDown(self):
        self.store.close()
        self.temp_dir.cleanup()

    def create_workflow(self, workflow_id="mapping-workflow-001"):
        return self.store.create_business_workflow(
            workflow_id,
            "mapping_test_team",
            "Test workflow objective",
            ["research", "delivery"],
        )


    def test_new_workflow_starts_with_empty_stage_task_mapping(self):
        workflow = self.create_workflow()
        self.assertEqual(workflow["stage_task_ids"], {})

    def test_binding_persists_task_id_for_stage(self):
        self.create_workflow()
        self.store.save(self.task)

        workflow = self.store.bind_business_workflow_stage_task(
            "mapping-workflow-001", "research", "mapping-task-001"
        )

        self.assertEqual(
            workflow["stage_task_ids"],
            {"research": "mapping-task-001"},
        )

    def test_binding_same_task_to_same_stage_is_idempotent(self):
        self.create_workflow()
        self.store.save(self.task)

        first = self.store.bind_business_workflow_stage_task(
            "mapping-workflow-001", "research", "mapping-task-001"
        )
        second = self.store.bind_business_workflow_stage_task(
            "mapping-workflow-001", "research", "mapping-task-001"
        )

        self.assertEqual(first["stage_task_ids"], second["stage_task_ids"])

    def test_binding_different_task_to_existing_stage_is_rejected(self):
        self.create_workflow()
        self.store.save(self.task)

        self.store.bind_business_workflow_stage_task(
            "mapping-workflow-001", "research", "mapping-task-001"
        )

        with self.assertRaises(Exception):
            self.store.bind_business_workflow_stage_task(
                "mapping-workflow-001", "research", "mapping-task-002"
            )


    def test_task_id_cannot_be_reused_for_another_stage(self):
        self.create_workflow()
        self.store.save(self.task)
        self.store.bind_business_workflow_stage_task(
            "mapping-workflow-001", "research", "mapping-task-001"
        )

        with self.assertRaises(Exception):
            self.store.bind_business_workflow_stage_task(
                "mapping-workflow-001", "delivery", "mapping-task-001"
            )

    def test_task_id_cannot_be_reused_in_another_workflow(self):
        self.create_workflow()
        self.create_workflow("mapping-workflow-002")
        self.store.save(self.task)
        self.store.bind_business_workflow_stage_task(
            "mapping-workflow-001", "research", "mapping-task-001"
        )

        with self.assertRaises(Exception):
            self.store.bind_business_workflow_stage_task(
                "mapping-workflow-002", "research", "mapping-task-001"
            )

    def test_binding_missing_task_is_rejected(self):
        self.create_workflow()

        with self.assertRaises(Exception):
            self.store.bind_business_workflow_stage_task(
                "mapping-workflow-001", "research", "mapping-task-001"
            )

    def test_invalid_task_id_is_rejected(self):
        self.create_workflow()

        with self.assertRaises(Exception):
            self.store.bind_business_workflow_stage_task(
                "mapping-workflow-001", "research", "bad.id"
            )

    def test_unknown_workflow_is_rejected(self):
        self.store.save(self.task)

        with self.assertRaises(Exception):
            self.store.bind_business_workflow_stage_task(
                "unknown-workflow", "research", "mapping-task-001"
            )

    def test_unknown_stage_is_rejected(self):
        self.create_workflow()
        self.store.save(self.task)

        with self.assertRaises(Exception):
            self.store.bind_business_workflow_stage_task(
                "mapping-workflow-001", "unknown-stage", "mapping-task-001"
            )


    def test_stage_task_mapping_survives_database_reopen(self):
        self.create_workflow()
        self.store.save(self.task)
        self.store.bind_business_workflow_stage_task(
            "mapping-workflow-001", "research", "mapping-task-001"
        )

        self.store.close()
        self.store = TaskStore(self.database)

        workflow = self.store.get_business_workflow("mapping-workflow-001")

        self.assertEqual(
            workflow["stage_task_ids"],
            {"research": "mapping-task-001"},
        )


    def test_atomic_creation_assigns_and_binds_task(self):
        self.create_workflow()

        persisted, workflow = (
            self.store.create_and_bind_business_workflow_stage_task(
                "mapping-workflow-001",
                "research",
                self.task,
                "mapping_test_research",
            )
        )

        self.assertEqual(persisted.status.value, "assigned")
        self.assertEqual(persisted.assigned_agent, "mapping_test_research")
        self.assertEqual(
            workflow["stage_task_ids"],
            {"research": "mapping-task-001"},
        )
        self.assertEqual(workflow["stage_progress"]["research"], "running")

    def test_atomic_creation_is_idempotent_for_same_request(self):
        self.create_workflow()

        first, _ = self.store.create_and_bind_business_workflow_stage_task(
            "mapping-workflow-001", "research",
            self.task, "mapping_test_research",
        )
        second, workflow = (
            self.store.create_and_bind_business_workflow_stage_task(
                "mapping-workflow-001", "research",
                self.task, "mapping_test_research",
            )
        )

        self.assertEqual(first.task_id, second.task_id)
        self.assertEqual(second.status.value, "assigned")
        self.assertEqual(
            workflow["stage_task_ids"]["research"],
            "mapping-task-001",
        )

    def test_atomic_creation_rejects_specialist_from_another_team(self):
        from agents.registry import AgentDefinition

        self.create_workflow()
        other = AgentDefinition(
            "other_team_research",
            "Other Research",
            "other_team",
            ("research",),
        )
        self.store.create_team_with_agents(
            "other_team", "Other Team", "testing",
            "Separate team", (other,),
        )

        with self.assertRaises(ValueError):
            self.store.create_and_bind_business_workflow_stage_task(
                "mapping-workflow-001", "research",
                self.task, "other_team_research",
            )

        self.assertRaises(KeyError, self.store.get, self.task.task_id)

    def test_atomic_creation_rejects_missing_capability(self):
        self.create_workflow()
        task = Task(
            "mapping-task-sales",
            "Sell service",
            "Contact prospective customers",
            ("sales",),
        )

        with self.assertRaises(ValueError):
            self.store.create_and_bind_business_workflow_stage_task(
                "mapping-workflow-001", "research",
                task, "mapping_test_research",
            )

        self.assertRaises(KeyError, self.store.get, task.task_id)

    def test_atomic_creation_enforces_persisted_concurrency_limit(self):
        self.create_workflow()
        first = Task(
            "mapping-task-first",
            "First research task",
            "Research the market",
            ("research",),
        )
        second = Task(
            "mapping-task-second",
            "Second research task",
            "Research competitors",
            ("research",),
        )

        self.store.create_and_bind_business_workflow_stage_task(
            "mapping-workflow-001", "research",
            first, "mapping_test_research",
        )

        with self.assertRaises(ValueError):
            self.store.create_and_bind_business_workflow_stage_task(
                "mapping-workflow-001", "delivery",
                second, "mapping_test_research",
            )

        self.assertRaises(KeyError, self.store.get, second.task_id)

    def test_atomic_creation_rolls_back_task_when_workflow_update_fails(self):
        self.create_workflow()

        self.store._connection.execute("""
            CREATE TRIGGER reject_stage_mapping_update
            BEFORE UPDATE OF stage_task_ids_json ON business_workflows
            BEGIN
                SELECT RAISE(ABORT, 'injected workflow update failure');
            END
        """)

        with self.assertRaises(Exception):
            self.store.create_and_bind_business_workflow_stage_task(
                "mapping-workflow-001", "research",
                self.task, "mapping_test_research",
            )

        self.assertRaises(KeyError, self.store.get, self.task.task_id)
        workflow = self.store.get_business_workflow("mapping-workflow-001")
        self.assertEqual(workflow["stage_task_ids"], {})
        self.assertEqual(workflow["stage_progress"]["research"], "pending")

    def test_atomic_task_and_mapping_survive_database_reopen(self):
        self.create_workflow()

        self.store.create_and_bind_business_workflow_stage_task(
            "mapping-workflow-001", "research",
            self.task, "mapping_test_research",
        )

        self.store.close()
        self.store = TaskStore(self.database)

        persisted = self.store.get("mapping-task-001")
        workflow = self.store.get_business_workflow("mapping-workflow-001")

        self.assertEqual(persisted.status.value, "assigned")
        self.assertEqual(persisted.assigned_agent, "mapping_test_research")
        self.assertEqual(
            workflow["stage_task_ids"]["research"],
            "mapping-task-001",
        )
