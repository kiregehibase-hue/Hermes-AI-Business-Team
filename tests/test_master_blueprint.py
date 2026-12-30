import tempfile
import unittest
from pathlib import Path

from master.agent import MasterAgent
from business.team_blueprint import SpecialistRole, TeamBlueprint
from orchestration.task_engine import Task, TaskStatus
from orchestration.worker_runner import WorkerRunner, WorkerOutcomeStatus


class MasterBlueprintIntegrationTests(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        source_config = (
            Path(__file__).resolve().parents[1]
            / "config" / "business_team.json"
        )
        self.config_path = self.root / "business_team.json"
        self.config_path.write_bytes(source_config.read_bytes())
        self.database_path = self.root / "state" / "tasks.db"

        self.blueprint = TeamBlueprint(
            team_id="ocean_ai",
            display_name="Ocean AI Team",
            industry="marine_biology",
            mission="Build a profitable ocean research business",
            description="Commercialize ocean insights",
            roles=(
                SpecialistRole(
                    "research", "Research Specialist",
                    ("Study markets",),
                    ("research",),
                ),
                SpecialistRole(
                    "sales", "Sales Specialist",
                    ("Find customers",),
                    ("sales",),
                ),
            ),
            workflows=("research_to_product",),
            revenue_streams=("research_contracts",),
            kpis=("monthly_revenue",),
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_blueprint_registers_all_specialists(self):
        with MasterAgent.load(
            self.config_path, self.database_path
        ) as master:
            agents = master.create_team_from_blueprint(self.blueprint)

            self.assertEqual(len(agents), 2)
            self.assertEqual(len(master.registry), 9)
            self.assertEqual(master.status()["registered_teams"], 8)
            self.assertEqual(
                master.registry.get("ocean_ai_research").capabilities,
                ("research", "team:ocean_ai"),
            )
            self.assertEqual(
                master.registry.get("ocean_ai_sales").capabilities,
                ("sales", "team:ocean_ai"),
            )

    def test_blueprint_team_survives_master_restart(self):
        first = MasterAgent.load(
            self.config_path, self.database_path
        )
        first.create_team_from_blueprint(self.blueprint)
        first.close()

        second = MasterAgent.load(
            self.config_path, self.database_path
        )
        try:
            self.assertIn("ocean_ai", second.status()["team_names"])
            self.assertEqual(len(second.registry), 9)
            self.assertEqual(
                second.registry.get("ocean_ai_research").team,
                "ocean_ai",
            )
            self.assertEqual(
                second.registry.get("ocean_ai_sales").team,
                "ocean_ai",
            )
            self.assertEqual(
                second.store.get_team_blueprint("ocean_ai"),
                self.blueprint,
            )
        finally:
            second.close()

    def test_assigned_specialist_uses_its_exact_handler(self):
        with MasterAgent.load(self.config_path, self.database_path) as master:
            master.create_team_from_blueprint(self.blueprint)
            calls = []
            master.register_agent_handler(
                "ocean_ai_research",
                lambda task, context: calls.append("research") or "research result",
            )
            master.register_agent_handler(
                "ocean_ai_sales",
                lambda task, context: calls.append("sales") or "sales result",
            )
            task = Task("specialist-001", "Research task", "Research market",
                        ("research", "team:ocean_ai"))
            task.status = TaskStatus.ASSIGNED
            task.assigned_agent = "ocean_ai_research"
            master.store.save(task)
            runner = WorkerRunner(
                master.store,
                handlers=master.handler_registry.handlers,
                agent_handlers=master.handler_registry.agent_handlers,
                worker_id="specialist-test",
            )
            outcome = runner.run_task(task.task_id)
            self.assertEqual(outcome.status, WorkerOutcomeStatus.COMPLETED)
            self.assertEqual(outcome.task.result, "research result")
            self.assertEqual(calls, ["research"])

    def test_missing_specialist_handler_never_falls_back_to_team(self):
        with MasterAgent.load(self.config_path, self.database_path) as master:
            master.create_team_from_blueprint(self.blueprint)
            calls = []
            master.register_handler(
                "ocean_ai",
                lambda task, context: calls.append("team") or "fallback",
            )
            task = Task("specialist-002", "Sales task", "Find customers",
                        ("sales", "team:ocean_ai"))
            task.status = TaskStatus.ASSIGNED
            task.assigned_agent = "ocean_ai_sales"
            master.store.save(task)
            runner = WorkerRunner(
                master.store,
                handlers=master.handler_registry.handlers,
                agent_handlers=master.handler_registry.agent_handlers,
                worker_id="specialist-test",
            )
            outcome = runner.run_task(task.task_id)
            self.assertEqual(outcome.status, WorkerOutcomeStatus.NO_HANDLER)
            self.assertEqual(calls, [])
            self.assertEqual(master.store.get(task.task_id).status,
                             TaskStatus.ASSIGNED)

    def test_generic_one_agent_team_handler_remains_compatible(self):
        with MasterAgent.load(self.config_path, self.database_path) as master:
            master.create_team(
                "generic_ai", "Generic AI Team", "any_field",
                "Operate a profitable general service",
            )
            master.register_handler(
                "generic_ai", lambda task, context: "generic result"
            )
            task = Task("generic-001", "Generic task", "Execute general work",
                        ("task:execute", "team:generic_ai"))
            task.status = TaskStatus.ASSIGNED
            task.assigned_agent = "generic_ai"
            master.store.save(task)
            runner = WorkerRunner(
                master.store,
                handlers=master.handler_registry.handlers,
                agent_handlers=master.handler_registry.agent_handlers,
                worker_id="generic-test",
            )
            outcome = runner.run_task(task.task_id)
            self.assertEqual(outcome.status, WorkerOutcomeStatus.COMPLETED)
            self.assertEqual(outcome.task.result, "generic result")

    def test_duplicate_blueprint_team_is_rejected(self):
        with MasterAgent.load(
            self.config_path, self.database_path
        ) as master:
            master.create_team_from_blueprint(self.blueprint)

            with self.assertRaises(ValueError):
                master.create_team_from_blueprint(self.blueprint)

            self.assertEqual(len(master.registry), 9)
            self.assertEqual(master.status()["registered_teams"], 8)


if __name__ == "__main__":
    unittest.main()
