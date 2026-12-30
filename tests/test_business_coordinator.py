import json
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from master.agent import MasterAgent
from business.team_blueprint import SpecialistRole, TeamBlueprint
from master.business_coordinator import BusinessCoordinator
from teams.business_research import business_research_handler
from orchestration.task_engine import Task, TaskStatus
from orchestration.worker_runner import WorkerOutcomeStatus, WorkerRunner


class BusinessCoordinatorTests(unittest.TestCase):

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
            team_id="agri_ai",
            display_name="Agriculture AI Business",
            industry="agricultural_technology",
            mission="Build a profitable agricultural technology business",
            description="Develop and sell AI-assisted agricultural services",
            roles=(
                SpecialistRole(
                    "research",
                    "Market Research Specialist",
                    ("Research agricultural markets",),
                    ("research",),
                ),
                SpecialistRole(
                    "sales",
                    "Sales Specialist",
                    ("Acquire agricultural customers",),
                    ("sales",),
                ),
            ),
            workflows=("market_to_revenue",),
            revenue_streams=("agricultural_ai_services",),
            kpis=("monthly_revenue", "customer_acquisition"),
        )

        self.workflow_id = "agri-launch-001"
        self.objective = "Launch a revenue-generating agricultural AI service"
        self.stages = (
            "market_research",
            "service_development",
            "customer_acquisition",
            "revenue_validation",
        )

        self.master = MasterAgent.load(
            self.config_path, self.database_path
        )
        self.coordinator = BusinessCoordinator(self.master)

    def tearDown(self):
        if self.master is not None:
            self.master.close()
        self.temp_dir.cleanup()

    def test_create_business_accepts_any_industry(self):
        result = self.coordinator.create_business(
            self.blueprint,
            self.workflow_id,
            self.objective,
            self.stages,
        )

        self.assertIsNotNone(result)
        self.assertIn("agri_ai", self.master.status()["team_names"])
        self.assertEqual(
            self.master.store.get_team_blueprint("agri_ai"),
            self.blueprint,
        )

    def test_failed_workflow_insert_rolls_back_team_creation(self):
        expected_agents = self.blueprint.to_agent_definitions()

        with patch.object(
            self.master.store,
            "_insert_business_workflow",
            side_effect=RuntimeError("forced workflow insertion failure"),
        ):
            with self.assertRaisesRegex(
                RuntimeError, "forced workflow insertion failure"
            ):
                self.coordinator.create_business(
                    self.blueprint,
                    self.workflow_id,
                    self.objective,
                    self.stages,
                )

        connection = self.master.store._connection

        for table, column, value in (
            ("teams", "team_id", self.blueprint.team_id),
            ("team_blueprints", "team_id", self.blueprint.team_id),
            ("team_agents", "team_id", self.blueprint.team_id),
            ("business_workflows", "workflow_id", self.workflow_id),
        ):
            row = connection.execute(
                f"SELECT COUNT(*) FROM {table} WHERE {column} = ?",
                (value,),
            ).fetchone()
            self.assertEqual(row[0], 0, f"Unexpected persisted row in {table}")

        registered_ids = {
            agent.agent_id for agent in self.master.registry.all()
        }
        for agent in expected_agents:
            self.assertNotIn(agent.agent_id, registered_ids)

        self.assertNotIn(
            self.blueprint.team_id,
            self.master.handler_registry.teams,
        )

    def test_business_workflow_progress_is_persisted(self):
        self.coordinator.create_business(
            self.blueprint,
            self.workflow_id,
            self.objective,
            self.stages,
        )

        progress = self.coordinator.get_progress(self.workflow_id)

        self.assertIsNotNone(progress)
        self.assertEqual(progress["workflow_id"], self.workflow_id)
        self.assertEqual(progress["objective"], self.objective)
        self.assertEqual(tuple(progress["stages"]), self.stages)

    def test_business_workflow_survives_master_restart(self):
        self.coordinator.create_business(
            self.blueprint,
            self.workflow_id,
            self.objective,
            self.stages,
        )
        self.master.close()
        self.master = None

        self.master = MasterAgent.load(
            self.config_path, self.database_path
        )
        self.coordinator = BusinessCoordinator(self.master)

        progress = self.coordinator.get_progress(self.workflow_id)

        self.assertEqual(progress["workflow_id"], self.workflow_id)
        self.assertEqual(progress["objective"], self.objective)
        self.assertEqual(tuple(progress["stages"]), self.stages)
        self.assertIn("agri_ai", self.master.status()["team_names"])


    def test_new_workflow_stages_start_pending(self):
        self.coordinator.create_business(
            self.blueprint, self.workflow_id, self.objective, self.stages
        )

        progress = self.coordinator.get_progress(self.workflow_id)

        self.assertEqual(
            progress["stage_progress"],
            {stage: "pending" for stage in self.stages},
        )
        self.assertEqual(progress["status"], "planned")

    def test_stage_transitions_update_workflow_status(self):
        self.coordinator.create_business(
            self.blueprint, self.workflow_id, self.objective, self.stages
        )

        progress = self.coordinator.update_stage(
            self.workflow_id, "market_research", "running"
        )
        self.assertEqual(progress["status"], "running")
        self.assertEqual(
            progress["stage_progress"]["market_research"], "running"
        )

        progress = self.coordinator.update_stage(
            self.workflow_id, "market_research", "completed"
        )
        self.assertEqual(
            progress["stage_progress"]["market_research"], "completed"
        )

        progress = self.coordinator.update_stage(
            self.workflow_id, "market_research", "completed"
        )
        self.assertEqual(progress["status"], "running")

    def test_failed_stage_can_be_retried(self):
        self.coordinator.create_business(
            self.blueprint, self.workflow_id, self.objective, self.stages
        )

        self.coordinator.update_stage(
            self.workflow_id, "market_research", "running"
        )
        progress = self.coordinator.update_stage(
            self.workflow_id, "market_research", "failed"
        )
        self.assertEqual(progress["status"], "failed")

        progress = self.coordinator.update_stage(
            self.workflow_id, "market_research", "running"
        )
        self.assertEqual(progress["status"], "running")

    def test_invalid_stage_transition_is_rejected(self):
        self.coordinator.create_business(
            self.blueprint, self.workflow_id, self.objective, self.stages
        )

        with self.assertRaises(ValueError):
            self.coordinator.update_stage(
                self.workflow_id, "market_research", "completed"
            )

        with self.assertRaises(ValueError):
            self.coordinator.update_stage(
                self.workflow_id, "unknown_stage", "running"
            )

        with self.assertRaises(ValueError):
            self.coordinator.update_stage(
                self.workflow_id, "market_research", "unknown_status"
            )

    def test_stage_specs_persist_and_survive_master_restart(self):
        specs = {
            "market_research": {
                "role_id": "research",
                "title": "Research agricultural markets",
                "instructions": "Analyze demand and competitors.",
                "required_capabilities": ["research"],
                "max_retries": 2,
            },
            "service_development": {
                "role_id": "research",
                "title": "Develop the service",
                "instructions": "Define the service offering.",
                "required_capabilities": ["research"],
                "max_retries": 1,
            },
            "customer_acquisition": {
                "role_id": "sales",
                "title": "Acquire customers",
                "instructions": "Develop customer acquisition plans.",
                "required_capabilities": ["sales"],
                "max_retries": 3,
            },
            "revenue_validation": {
                "role_id": "sales",
                "title": "Validate revenue",
                "instructions": "Validate revenue assumptions.",
                "required_capabilities": ["sales"],
                "max_retries": 2,
            },
        }

        self.coordinator.create_business(
            self.blueprint,
            self.workflow_id,
            self.objective,
            self.stages,
            stage_specs=specs,
        )

        workflow = self.master.store.get_business_workflow(self.workflow_id)
        self.assertEqual(workflow['stage_specs'], specs)

        self.master.close()
        self.master = None
        self.master = MasterAgent.load(
            self.config_path, self.database_path
        )
        self.coordinator = BusinessCoordinator(self.master)

        restored = self.master.store.get_business_workflow(self.workflow_id)
        self.assertEqual(restored['stage_specs'], specs)

    def test_invalid_stage_specs_are_rejected_before_team_creation(self):
        valid = {
            "market_research": {
                "role_id": "research",
                "title": "Research markets",
                "instructions": "Analyze market demand.",
                "required_capabilities": ["research"],
                "max_retries": 2,
            },
            "service_development": {
                "role_id": "research",
                "title": "Develop service",
                "instructions": "Define the service.",
                "required_capabilities": ["research"],
                "max_retries": 2,
            },
            "customer_acquisition": {
                "role_id": "sales",
                "title": "Acquire customers",
                "instructions": "Plan customer acquisition.",
                "required_capabilities": ["sales"],
                "max_retries": 2,
            },
            "revenue_validation": {
                "role_id": "sales",
                "title": "Validate revenue",
                "instructions": "Validate revenue assumptions.",
                "required_capabilities": ["sales"],
                "max_retries": 2,
            },
        }

        invalid_cases = []

        missing = {stage: dict(spec) for stage, spec in valid.items()}
        missing.pop("revenue_validation")
        invalid_cases.append(("missing stage", missing))

        unknown = {stage: dict(spec) for stage, spec in valid.items()}
        unknown["unknown_stage"] = dict(valid["market_research"])
        invalid_cases.append(("unknown stage", unknown))

        unknown_role = {stage: dict(spec) for stage, spec in valid.items()}
        unknown_role["market_research"]["role_id"] = "unregistered"
        invalid_cases.append(("unknown role", unknown_role))

        unsupported = {stage: dict(spec) for stage, spec in valid.items()}
        unsupported["market_research"]["required_capabilities"] = ["sales"]
        invalid_cases.append(("unsupported capability", unsupported))

        boolean_retries = {stage: dict(spec) for stage, spec in valid.items()}
        boolean_retries["market_research"]["max_retries"] = True
        invalid_cases.append(("boolean retry count", boolean_retries))

        negative_retries = {stage: dict(spec) for stage, spec in valid.items()}
        negative_retries["market_research"]["max_retries"] = -1
        invalid_cases.append(("negative retry count", negative_retries))

        unknown_field = {stage: dict(spec) for stage, spec in valid.items()}
        unknown_field["market_research"]["fallback_role"] = "sales"
        invalid_cases.append(("unknown field", unknown_field))

        for label, invalid_specs in invalid_cases:
            with self.subTest(case=label):
                with self.assertRaises(ValueError):
                    self.coordinator.create_business(
                        self.blueprint,
                        self.workflow_id,
                        self.objective,
                        self.stages,
                        stage_specs=invalid_specs,
                    )

                self.assertNotIn("agri_ai", self.master.status()["team_names"])


    def test_duplicate_stages_are_rejected_before_team_creation(self):
        with self.assertRaises(ValueError):
            self.coordinator.create_business(
                self.blueprint,
                self.workflow_id,
                self.objective,
                ("research", "research"),
            )

        self.assertNotIn("agri_ai", self.master.status()["team_names"])

    def test_running_stage_survives_master_restart(self):
        self.coordinator.create_business(
            self.blueprint, self.workflow_id, self.objective, self.stages
        )
        self.coordinator.update_stage(
            self.workflow_id, "service_development", "running"
        )

        self.master.close()
        self.master = None
        self.master = MasterAgent.load(
            self.config_path, self.database_path
        )
        self.coordinator = BusinessCoordinator(self.master)

        progress = self.coordinator.get_progress(self.workflow_id)
        self.assertEqual(
            progress["stage_progress"]["service_development"], "running"
        )
        self.assertEqual(progress["status"], "running")


    def create_assigned_research_task(self):
        self.coordinator.create_business(
            self.blueprint, self.workflow_id, self.objective, self.stages
        )

        task = Task(
            "market-001",
            "Research agricultural market",
            "Analyze agricultural market demand",
            ("research",),
        )

        persisted, workflow = (
            self.master.task_engine.create_and_assign_for_workflow_stage(
                self.workflow_id,
                "market_research",
                task,
                "agri_ai_research",
            )
        )

        self.assertEqual(persisted.assigned_agent, "agri_ai_research")
        self.assertEqual(
            workflow["stage_progress"]["market_research"], "running"
        )
        return persisted

    def test_worker_execution_verifies_and_completes_stage(self):
        self.create_assigned_research_task()

        runner = WorkerRunner(
            self.master.store,
            agent_handlers={
                "agri_ai_research": (
                    lambda task, context: "Verified agricultural market research"
                )
            },
            worker_id="coordinator-worker",
        )

        outcome = runner.run_task("market-001")

        self.assertEqual(outcome.status, WorkerOutcomeStatus.COMPLETED)
        self.assertEqual(outcome.task.result,
                         "Verified agricultural market research")

        progress = self.coordinator.complete_stage_from_task(
            self.workflow_id,
            "market_research",
            "market-001",
            "agri_ai_research",
        )

        self.assertEqual(
            progress["stage_progress"]["market_research"], "completed"
        )

        repeated = self.coordinator.complete_stage_from_task(
            self.workflow_id,
            "market_research",
            "market-001",
            "agri_ai_research",
        )
        self.assertEqual(
            repeated["stage_progress"]["market_research"], "completed"
        )

        self.master.close()
        self.master = None
        self.master = MasterAgent.load(
            self.config_path, self.database_path
        )
        self.coordinator = BusinessCoordinator(self.master)

        restored = self.coordinator.get_progress(self.workflow_id)
        self.assertEqual(
            restored["stage_progress"]["market_research"], "completed"
        )

    def test_incomplete_worker_task_cannot_complete_stage(self):
        self.create_assigned_research_task()

        with self.assertRaises(ValueError):
            self.coordinator.complete_stage_from_task(
                self.workflow_id,
                "market_research",
                "market-001",
                "agri_ai_research",
            )

        progress = self.coordinator.get_progress(self.workflow_id)
        self.assertEqual(
            progress["stage_progress"]["market_research"], "running"
        )

    def test_task_bound_stage_cannot_be_completed_manually(self):
        self.create_specified_workflow()
        self.coordinator.advance_workflow(self.workflow_id)

        with self.assertRaisesRegex(
            ValueError,
            "Task-bound stages must be completed from their assigned task",
        ):
            self.coordinator.update_stage(
                self.workflow_id, "market_research", "completed"
            )

        progress = self.coordinator.get_progress(self.workflow_id)
        self.assertEqual(
            progress["stage_progress"]["market_research"], "running"
        )
    def test_stage_completion_rejects_wrong_task_or_specialist(self):
        self.create_assigned_research_task()

        runner = WorkerRunner(
            self.master.store,
            agent_handlers={
                "agri_ai_research": lambda task, context: "Research result"
            },
            worker_id="coordinator-worker",
        )
        outcome = runner.run_task("market-001")
        self.assertEqual(outcome.status, WorkerOutcomeStatus.COMPLETED)

        with self.assertRaises(ValueError):
            self.coordinator.complete_stage_from_task(
                self.workflow_id,
                "market_research",
                "wrong-task-id",
                "agri_ai_research",
            )

        with self.assertRaises(ValueError):
            self.coordinator.complete_stage_from_task(
                self.workflow_id,
                "market_research",
                "market-001",
                "agri_ai_sales",
            )

        progress = self.coordinator.get_progress(self.workflow_id)
        self.assertEqual(
            progress["stage_progress"]["market_research"], "running"
        )


    def create_specified_workflow(self, register_handlers=True):
        specs = {
            "market_research": {
                "role_id": "research",
                "title": "Research agricultural markets",
                "instructions": "Analyze demand and competitors.",
                "required_capabilities": ["research"],
                "max_retries": 2,
            },
            "service_development": {
                "role_id": "research",
                "title": "Develop the service",
                "instructions": "Define the service offering.",
                "required_capabilities": ["research"],
                "max_retries": 1,
            },
            "customer_acquisition": {
                "role_id": "sales",
                "title": "Acquire customers",
                "instructions": "Develop customer acquisition plans.",
                "required_capabilities": ["sales"],
                "max_retries": 3,
            },
            "revenue_validation": {
                "role_id": "sales",
                "title": "Validate revenue",
                "instructions": "Validate revenue assumptions.",
                "required_capabilities": ["sales"],
                "max_retries": 2,
            },
        }

        self.coordinator.create_business(
            self.blueprint,
            self.workflow_id,
            self.objective,
            self.stages,
            stage_specs=specs,
        )

        if register_handlers:
            self.master.register_agent_handler(
                "agri_ai_research",
                lambda task, context: "Verified research result",
            )
            self.master.register_agent_handler(
                "agri_ai_sales",
                lambda task, context: "Verified sales result",
            )

        return specs

    def test_expired_stage_lease_recovers_after_master_restart(self):
        self.create_specified_workflow(register_handlers=False)

        task = Task(
            "recovery-market-research",
            "Research agricultural markets",
            "Analyze demand and competitors.",
            ("research",),
            max_retries=2,
        )
        self.master.task_engine.create_and_assign_for_workflow_stage(
            self.workflow_id,
            "market_research",
            task,
            "agri_ai_research",
        )

        claimed = self.master.store.claim_assigned_task(
            task.task_id,
            lease_owner="interrupted-worker",
        )
        self.assertEqual(claimed.status, TaskStatus.RUNNING)

        self.master.store._connection.execute(
            "UPDATE tasks SET lease_expires_at = ? WHERE task_id = ?",
            ("2000-01-01T00:00:00+00:00", task.task_id),
        )
        self.master.store._connection.commit()

        self.master.close()
        self.master = None
        self.master = MasterAgent.load(
            self.config_path, self.database_path
        )
        self.coordinator = BusinessCoordinator(self.master)

        self.master.register_agent_handler(
            "agri_ai_research",
            lambda task, context: "Recovered and verified research",
        )

        result = self.coordinator.execute_workflow_stage(self.workflow_id)

        self.assertEqual(result["status"], "stage_completed")
        self.assertEqual(result["worker_status"], "completed")

        workflow = self.master.store.get_business_workflow(
            self.workflow_id
        )
        recovered_task_id = workflow["stage_task_ids"]["market_research"]
        recovered_task = self.master.task_engine.get(recovered_task_id)

        self.assertEqual(recovered_task_id, task.task_id)
        self.assertEqual(recovered_task.status, TaskStatus.COMPLETED)
        self.assertEqual(
            recovered_task.result, "Recovered and verified research"
        )
        self.assertEqual(
            workflow["stage_progress"]["market_research"], "completed"
        )

    def test_execute_workflow_stage_completes_only_one_stage(self):
        self.create_specified_workflow()

        result = self.coordinator.execute_workflow_stage(self.workflow_id)

        self.assertEqual(result["status"], "stage_completed")
        self.assertEqual(result["worker_status"], "completed")

        workflow = self.master.store.get_business_workflow(
            self.workflow_id
        )
        self.assertEqual(
            workflow["stage_progress"]["market_research"], "completed"
        )
        self.assertEqual(
            workflow["stage_progress"]["service_development"], "pending"
        )
        self.assertIn("market_research", workflow["stage_task_ids"])
        self.assertNotIn("service_development", workflow["stage_task_ids"])

        task_id = workflow["stage_task_ids"]["market_research"]
        task = self.master.task_engine.get(task_id)
        self.assertEqual(task.status, TaskStatus.COMPLETED)
        self.assertEqual(task.result, "Verified research result")

    def test_execute_workflow_stage_reports_handler_failure(self):
        self.create_specified_workflow(register_handlers=False)

        def failing_handler(task, context):
            raise RuntimeError("Intentional test failure")

        self.master.register_agent_handler(
            "agri_ai_research", failing_handler
        )

        result = self.coordinator.execute_workflow_stage(self.workflow_id)

        self.assertEqual(result["status"], "worker_failed")
        self.assertEqual(result["worker_status"], "failed")
        self.assertIn("Intentional test failure", result["worker_error"])

        workflow = self.master.store.get_business_workflow(
            self.workflow_id
        )
        self.assertEqual(
            workflow["stage_progress"]["market_research"], "running"
        )

        task_id = workflow["stage_task_ids"]["market_research"]
        task = self.master.task_engine.get(task_id)
        self.assertEqual(task.status, TaskStatus.ASSIGNED)
        self.assertEqual(task.attempts, 1)
        self.assertEqual(task.assigned_agent, "agri_ai_research")
        self.assertIn("Intentional test failure", task.last_error)


    def test_execute_workflow_stage_retries_same_task_and_completes(self):
        self.create_specified_workflow(register_handlers=False)

        calls = {"count": 0}

        def flaky_handler(task, context):
            calls["count"] += 1
            if calls["count"] == 1:
                raise RuntimeError("Temporary test failure")
            return "Verified after retry"

        self.master.register_agent_handler(
            "agri_ai_research", flaky_handler
        )

        first = self.coordinator.execute_workflow_stage(self.workflow_id)

        self.assertEqual(first["status"], "worker_failed")
        self.assertEqual(calls["count"], 1)

        workflow_after_failure = self.master.store.get_business_workflow(
            self.workflow_id
        )
        task_id = workflow_after_failure["stage_task_ids"]["market_research"]
        task_after_failure = self.master.task_engine.get(task_id)

        self.assertEqual(
            workflow_after_failure["stage_progress"]["market_research"],
            "running",
        )
        self.assertEqual(task_after_failure.status, TaskStatus.ASSIGNED)
        self.assertEqual(task_after_failure.attempts, 1)
        self.assertEqual(
            task_after_failure.assigned_agent, "agri_ai_research"
        )

        second = self.coordinator.execute_workflow_stage(self.workflow_id)

        self.assertEqual(second["status"], "stage_completed")
        self.assertEqual(second["worker_status"], "completed")
        self.assertEqual(calls["count"], 2)

        workflow_after_success = self.master.store.get_business_workflow(
            self.workflow_id
        )
        final_task_id = workflow_after_success["stage_task_ids"]["market_research"]
        final_task = self.master.task_engine.get(final_task_id)

        self.assertEqual(final_task_id, task_id)
        self.assertEqual(final_task.status, TaskStatus.COMPLETED)
        self.assertEqual(final_task.attempts, 2)
        self.assertEqual(final_task.result, "Verified after retry")
        self.assertEqual(
            workflow_after_success["stage_progress"]["market_research"],
            "completed",
        )
        self.assertEqual(
            workflow_after_success["stage_progress"]["service_development"],
            "pending",
        )
        self.assertNotIn(
            "service_development",
            workflow_after_success["stage_task_ids"],
        )


    def create_youtube_workflow(self, request_payload):
        blueprint = TeamBlueprint(
            team_id="youtube_content",
            display_name="YouTube Content Test Team",
            industry="digital_media",
            mission="Test YouTube workflow task routing",
            description="Temporary blueprint for coordinator tests",
            roles=(
                SpecialistRole(
                    "research",
                    "Research Specialist",
                    ("Collect and validate research sources",),
                    ("team:youtube_content",),
                ),
            ),
            workflows=("content_production",),
            revenue_streams=("youtube_monetization",),
            kpis=("research_quality",),
        )
        self.master.store.create_team_from_blueprint(blueprint)

        for agent in blueprint.to_agent_definitions():
            self.master.registry.register(agent)
            self.master.register_agent_handler(
                agent.agent_id,
                lambda *args, **kwargs: None,
            )

        self.master.store.create_business_workflow(
            workflow_id="youtube-handoff-test",
            team_id="youtube_content",
            objective="Create an original YouTube video",
            stages=("research_brief",),
            stage_specs={
                "research_brief": {
                    "role_id": "research",
                    "title": "Research video topic",
                    "instructions": "Collect verifiable sources.",
                    "required_capabilities": ["team:youtube_content"],
                    "max_retries": 2,
                },
            },
            request_payload=request_payload,
        )

    def test_youtube_stage_task_receives_valid_json_request(self):
        payload = {
            "schema_version": 1,
            "workflow": "youtube_content",
            "channel_goal": "Build the RaW channel",
            "topic": "An original science-fiction music story",
            "target_audience": "English-speaking science-fiction fans",
            "target_duration_minutes": 9,
            "output_language": "English",
        }
        self.create_youtube_workflow(payload)

        first = self.coordinator.advance_workflow(
            "youtube-handoff-test"
        )
        self.assertEqual(first["status"], "awaiting_execution")

        task = self.master.store.get(first["task_id"])
        request = json.loads(task.description)
        self.assertEqual(
            {key: request[key] for key in payload},
            payload,
        )
        self.assertEqual(
            request["stage_instructions"],
            "Collect verifiable sources.",
        )

        second = self.coordinator.advance_workflow(
            "youtube-handoff-test"
        )
        self.assertEqual(second["status"], "awaiting_execution")
        self.assertEqual(second["task_id"], first["task_id"])

    def test_youtube_stage_rejects_incomplete_request_before_task_creation(self):
        self.create_youtube_workflow({
            "schema_version": 1,
            "workflow": "youtube_content",
            "topic": "Incomplete request",
        })

        result = self.coordinator.advance_workflow(
            "youtube-handoff-test"
        )
        self.assertEqual(result["status"], "invalid_request_payload")

        workflow = self.master.store.get_business_workflow(
            "youtube-handoff-test"
        )
        self.assertEqual(workflow["stage_task_ids"], {})
        self.assertEqual(
            workflow["stage_progress"]["research_brief"],
            "pending",
        )

    def test_advance_workflow_creates_and_assigns_first_stage_task(self):
        specs = self.create_specified_workflow()

        result = self.coordinator.advance_workflow(self.workflow_id)

        self.assertEqual(result["status"], "awaiting_execution")
        self.assertEqual(result["stage"], "market_research")
        self.assertEqual(result["agent_id"], "agri_ai_research")

        workflow = self.master.store.get_business_workflow(
            self.workflow_id
        )
        task_id = workflow["stage_task_ids"]["market_research"]
        self.assertEqual(result["task_id"], task_id)

        task = self.master.store.get(task_id)
        self.assertEqual(task.assigned_agent, "agri_ai_research")
        self.assertEqual(task.title, specs["market_research"]["title"])
        self.assertEqual(
            task.description, specs["market_research"]["instructions"]
        )
        self.assertEqual(
            tuple(task.required_capabilities),
            ("research",),
        )
        self.assertEqual(task.max_retries, 2)
        self.assertEqual(
            workflow["stage_progress"]["market_research"], "running"
        )

    def test_advance_workflow_reuses_existing_task(self):
        self.create_specified_workflow()

        first = self.coordinator.advance_workflow(self.workflow_id)
        second = self.coordinator.advance_workflow(self.workflow_id)

        self.assertEqual(first["status"], "awaiting_execution")
        self.assertEqual(second["status"], "awaiting_execution")
        self.assertEqual(first["task_id"], second["task_id"])

        workflow = self.master.store.get_business_workflow(
            self.workflow_id
        )
        self.assertEqual(
            workflow["stage_task_ids"]["market_research"],
            first["task_id"],
        )
        self.assertEqual(
            len(workflow["stage_task_ids"]),
            1,
        )

    def test_advance_workflow_verifies_completion_and_advances(self):
        self.create_specified_workflow()

        first = self.coordinator.advance_workflow(self.workflow_id)
        self.assertEqual(first["status"], "awaiting_execution")

        runner = WorkerRunner(
            self.master.store,
            agent_handlers={
                "agri_ai_research": (
                    lambda task, context: "Verified agricultural research"
                )
            },
            worker_id="workflow-driver-test-worker",
        )
        outcome = runner.run_task(first["task_id"])

        self.assertEqual(outcome.status, WorkerOutcomeStatus.COMPLETED)

        completed = self.coordinator.advance_workflow(self.workflow_id)
        self.assertEqual(completed["status"], "stage_completed")
        self.assertEqual(completed["stage"], "market_research")

        progress = self.coordinator.get_progress(self.workflow_id)
        self.assertEqual(
            progress["stage_progress"]["market_research"], "completed"
        )

        next_stage = self.coordinator.advance_workflow(self.workflow_id)
        self.assertEqual(next_stage["status"], "awaiting_execution")
        self.assertEqual(next_stage["stage"], "service_development")
        self.assertEqual(next_stage["agent_id"], "agri_ai_research")
        self.assertNotEqual(first["task_id"], next_stage["task_id"])

        updated = self.master.store.get_business_workflow(
            self.workflow_id
        )
        self.assertEqual(
            updated["stage_task_ids"]["market_research"],
            first["task_id"],
        )
        self.assertEqual(
            updated["stage_task_ids"]["service_development"],
            next_stage["task_id"],
        )

    def test_advance_workflow_rejects_missing_handler(self):
        self.create_specified_workflow(register_handlers=False)

        result = self.coordinator.advance_workflow(self.workflow_id)

        self.assertEqual(result["status"], "no_handler")
        self.assertEqual(result["stage"], "market_research")
        self.assertEqual(result["agent_id"], "agri_ai_research")

        workflow = self.master.store.get_business_workflow(
            self.workflow_id
        )
        self.assertEqual(workflow["stage_task_ids"], {})
        self.assertEqual(
            workflow["stage_progress"]["market_research"], "pending"
        )


    def test_execute_workflow_completes_all_stages(self):
        self.create_specified_workflow()

        result = self.coordinator.execute_workflow(self.workflow_id)

        self.assertEqual(result["status"], "workflow_completed")
        self.assertEqual(
            result["completed_stages"],
            list(self.stages),
        )
        self.assertEqual(result["workflow"]["stage_progress"], {
            stage: "completed" for stage in self.stages
        })

    def test_execute_workflow_retries_failed_stage(self):
        self.create_specified_workflow(register_handlers=False)

        calls = []

        def research_handler(task, context):
            calls.append(task.task_id)
            if len(calls) == 1:
                raise RuntimeError("Temporary research failure")
            return "Verified research result"

        self.master.register_agent_handler(
            "agri_ai_research", research_handler
        )
        self.master.register_agent_handler(
            "agri_ai_sales",
            lambda task, context: "Verified sales result",
        )

        result = self.coordinator.execute_workflow(self.workflow_id)

        self.assertEqual(result["status"], "workflow_completed")
        self.assertGreaterEqual(len(calls), 2)
        self.assertEqual(calls[0], calls[1])
        self.assertEqual(
            result["workflow"]["stage_progress"],
            {stage: "completed" for stage in self.stages},
        )

    def test_execute_workflow_stops_on_missing_handler(self):
        self.create_specified_workflow(register_handlers=False)

        result = self.coordinator.execute_workflow(self.workflow_id)

        self.assertEqual(result["status"], "no_handler")
        self.assertEqual(result["stage_executions"], 1)
        self.assertEqual(result["completed_stages"], [])
        self.assertEqual(
            self.coordinator.get_progress(self.workflow_id)[
                "stage_progress"
            ]["market_research"],
            "pending",
        )


    def test_business_research_market_definition_executes_and_verifies(self):
        blueprint = TeamBlueprint(
            team_id="business_research_contract_test",
            display_name="Business Research Team",
            industry="business_research",
            mission="Produce structured market research deliverables",
            description="A specialist team for market research.",
            roles=(
                SpecialistRole(
                    "research",
                    "Business Research Specialist",
                    ("Define markets and research requirements",),
                    ("team:business_research",),
                ),
            ),
            workflows=("market_research",),
            revenue_streams=("research_services",),
            kpis=("validated_deliverables",),
        )

        request = {
            "schema_version": 1,
            "workflow": "business_research",
            "business_unit": "AI consulting",
            "objective": "Assess the opportunity for an AI consulting service",
            "market": "AI consulting services",
            "target_customer": "Small and medium businesses",
            "geography": "India",
            "research_questions": [
                "Which customer problems should be investigated?"
            ],
            "constraints": [],
        }

        workflow_id = "business-research-integration-001"
        self.coordinator.create_business(
            blueprint,
            workflow_id,
            request["objective"],
            ("market_definition",),
            stage_specs={
                "market_definition": {
                    "role_id": "research",
                    "title": "Define target market",
                    "instructions": json.dumps(request),
                    "required_capabilities": ["team:business_research"],
                    "max_retries": 1,
                }
            },
        )

        agent_id = blueprint.agent_id_for(blueprint.roles[0])
        self.master.register_agent_handler(
            agent_id, business_research_handler
        )

        result = self.coordinator.execute_workflow_stage(workflow_id)

        self.assertEqual(result["status"], "stage_completed")
        self.assertEqual(result["worker_status"], "completed")

        workflow = self.master.store.get_business_workflow(workflow_id)
        self.assertEqual(
            workflow["stage_progress"]["market_definition"],
            "completed",
        )

        task_id = workflow["stage_task_ids"]["market_definition"]
        task = self.master.store.get(task_id)
        deliverable = json.loads(task.result)

        self.assertEqual(
            deliverable["contract_id"],
            "business_research.market_definition.v1",
        )
        self.assertEqual(deliverable["status"], "draft")
        self.assertFalse(
            deliverable["provenance"]["external_research_performed"]
        )
        self.assertFalse(
            deliverable["provenance"]["market_claims_verified"]
        )



    def test_business_research_rejects_forged_market_claims(self):
        blueprint = TeamBlueprint(
            team_id="business_research_forgery_test",
            display_name="Business Research Forgery Test",
            industry="business_research",
            mission="Test deliverable verification",
            description="A test-only specialist team.",
            roles=(
                SpecialistRole(
                    "research",
                    "Business Research Specialist",
                    ("Define markets and research requirements",),
                    ("team:business_research",),
                ),
            ),
            workflows=("market_research",),
            revenue_streams=("research_services",),
            kpis=("validated_deliverables",),
        )

        request = {
            "schema_version": 1,
            "workflow": "business_research",
            "business_unit": "AI consulting",
            "objective": "Assess the opportunity for an AI consulting service",
            "market": "AI consulting services",
            "target_customer": "Small and medium businesses",
            "geography": "India",
            "research_questions": [
                "Which customer problems should be investigated?"
            ],
            "constraints": [],
        }

        workflow_id = "business-research-forgery-001"

        self.coordinator.create_business(
            blueprint,
            workflow_id,
            request["objective"],
            ("market_definition",),
            stage_specs={
                "market_definition": {
                    "role_id": "research",
                    "title": "Define target market",
                    "instructions": json.dumps(request),
                    "required_capabilities": ["team:business_research"],
                    "max_retries": 1,
                }
            },
        )

        def forged_handler(task, context):
            result = business_research_handler(task, context)
            payload = json.loads(result)
            payload["provenance"]["market_claims_verified"] = True
            return json.dumps(payload, ensure_ascii=False)

        agent_id = blueprint.agent_id_for(blueprint.roles[0])
        self.master.register_agent_handler(agent_id, forged_handler)

        result = self.coordinator.execute_workflow_stage(workflow_id)

        self.assertEqual(
            result["status"],
            "completion_verification_failed",
        )
        self.assertEqual(result["worker_status"], "completed")

        workflow = self.master.store.get_business_workflow(workflow_id)
        self.assertNotEqual(
            workflow["stage_progress"]["market_definition"],
            "completed",
        )

        task_id = workflow["stage_task_ids"]["market_definition"]
        task = self.master.store.get(task_id)

        self.assertEqual(task.status, TaskStatus.COMPLETED)
        forged_payload = json.loads(task.result)
        self.assertTrue(
            forged_payload["provenance"]["market_claims_verified"]
        )


    def test_business_research_rejects_extra_stage_capability(self):
        workflow_id = "capability-stage-bypass"
        task_id = "capability-stage-task"
        agent_id = "business-research-agent"

        workflow = {
            "stage_specs": {
                "market_definition": {
                    "required_capabilities": [
                        "team:business_research",
                        "team:market_analytics",
                    ]
                }
            },
            "stage_task_ids": {"market_definition": task_id},
        }
        task = Task(
            task_id,
            "Define market",
            "Test stage capability validation",
            ("team:business_research",),
            assigned_agent=agent_id,
            result="{}",
        )

        with (
            patch.object(
                self.master.store, "get_business_workflow",
                return_value=workflow,
            ),
            patch.object(self.master.store, "get", return_value=task),
            patch.object(
                self.master.store,
                "complete_business_workflow_stage_from_task",
            ) as complete,
        ):
            with self.assertRaisesRegex(ValueError, "exactly"):
                self.coordinator.complete_stage_from_task(
                    workflow_id, "market_definition", task_id, agent_id
                )

            complete.assert_not_called()


    def test_business_research_rejects_extra_task_capability(self):
        workflow_id = "capability-task-bypass"
        task_id = "capability-task-extra"
        agent_id = "business-research-agent"

        workflow = {
            "stage_specs": {
                "market_definition": {
                    "required_capabilities": ["team:business_research"]
                }
            },
            "stage_task_ids": {"market_definition": task_id},
        }
        task = Task(
            task_id,
            "Define market",
            "Test task capability validation",
            ("team:business_research", "team:market_analytics"),
            assigned_agent=agent_id,
            result="{}",
        )

        with (
            patch.object(
                self.master.store, "get_business_workflow",
                return_value=workflow,
            ),
            patch.object(self.master.store, "get", return_value=task),
            patch.object(
                self.master.store,
                "complete_business_workflow_stage_from_task",
            ) as complete,
        ):
            with self.assertRaisesRegex(ValueError, "exactly"):
                self.coordinator.complete_stage_from_task(
                    workflow_id, "market_definition", task_id, agent_id
                )

            complete.assert_not_called()



    def test_youtube_research_contract_rejects_wrong_team(self):
        workflow = {
            "team_id": "business_research",
            "request_payload": {
                "schema_version": 1,
                "workflow": "youtube_content",
                "topic": "Test topic",
            },
        }
        with patch.object(
            self.master.store, "get_business_workflow",
            return_value=workflow,
        ):
            with self.assertRaisesRegex(ValueError, "not for youtube_content"):
                self.coordinator._validate_youtube_research(
                    "{}", None, "youtube-contract-test"
                )

    def test_youtube_research_contract_rejects_invalid_schema_version(self):
        workflow = {
            "team_id": "youtube_content",
            "request_payload": {
                "schema_version": True,
                "workflow": "youtube_content",
                "topic": "Test topic",
            },
        }
        with patch.object(
            self.master.store, "get_business_workflow",
            return_value=workflow,
        ):
            with self.assertRaisesRegex(ValueError, "exactly integer 1"):
                self.coordinator._validate_youtube_research(
                    "{}", None, "youtube-contract-test"
                )

    def test_youtube_research_contract_rejects_malformed_json(self):
        workflow = {
            "team_id": "youtube_content",
            "request_payload": {
                "schema_version": 1,
                "workflow": "youtube_content",
                "topic": "Test topic",
            },
        }
        with patch.object(
            self.master.store, "get_business_workflow",
            return_value=workflow,
        ):
            with self.assertRaisesRegex(ValueError, "valid JSON"):
                self.coordinator._validate_youtube_research(
                    "{invalid", None, "youtube-contract-test"
                )

if __name__ == "__main__":
    unittest.main()


