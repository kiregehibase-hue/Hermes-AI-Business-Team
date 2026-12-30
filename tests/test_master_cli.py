import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from master.cli import main, build_parser, _run_worker_service
from master.agent import MasterAgent
from business.team_blueprint import SpecialistRole
from orchestration.task_engine import Task, TaskStatus
from orchestration.task_store import TaskStore


class FakeCliResearchAdapter:
    def research(self, topic):
        url = "https://example.com/article"
        extracted_text = "A" * 250
        return {
            "topic": topic,
            "status": "research_collected",
            "discovered_count": 1,
            "extraction_attempt_count": 1,
            "extracted_count": 1,
            "sources": [{"url": url, "title": "Example"}],
            "extracted_sources": [{
                "url": url,
                "fetch_status": "content_extracted",
                "extracted_text": extracted_text,
                "content_length": len(extracted_text),
                "evidence_status": "extracted_unverified",
            }],
            "verification_status": "not_performed",
        }


class MasterCliTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)

        source = (
            Path(__file__).resolve().parents[1]
            / "config"
            / "business_team.json"
        )
        self.config = self.root / "business_team.json"
        self.config.write_bytes(source.read_bytes())
        self.database = self.root / "state" / "tasks.db"

    def tearDown(self):
        self.temp_dir.cleanup()

    def run_cli(self, args):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            result = main([
                "--config", str(self.config),
                "--database", str(self.database),
                *args,
            ])
        return result, output.getvalue()

    def test_youtube_recovery_setup_persists_and_is_idempotent(self):
        master = MasterAgent.load(self.config, self.database)
        try:
            master.task_engine.create(Task(
                task_id="youtube-project-recovery",
                title="Recover existing YouTube project",
                description="Verify existing project artifacts.",
                required_capabilities=("team:youtube_content",),
            ))
        finally:
            master.close()

        result, output = self.run_cli(["youtube-recovery"])
        self.assertEqual(result, 0, output)

        report = json.loads(output)
        self.assertEqual(report["task_id"], "youtube-project-recovery")
        self.assertEqual(report["assigned_agent"], "youtube_project_recovery")
        self.assertFalse(report["workers_started"])
        self.assertFalse(report["production_pipeline_executed"])

        master = MasterAgent.load(self.config, self.database)
        try:
            task = master.task_engine.get("youtube-project-recovery")
            agent = master.registry.get("youtube_project_recovery")
            self.assertEqual(task.status, TaskStatus.ASSIGNED)
            self.assertEqual(task.assigned_agent, agent.agent_id)
            self.assertEqual(agent.team, "youtube_content")
            self.assertEqual(
                agent.capabilities, ("team:youtube_content",)
            )
            self.assertIn(
                "youtube_project_recovery",
                {item.agent_id for item in master.store.all_agent_definitions()},
            )
        finally:
            master.close()

        result, output = self.run_cli(["youtube-recovery"])
        self.assertEqual(result, 0, output)

        master = MasterAgent.load(self.config, self.database)
        try:
            agents = [
                item.agent_id
                for item in master.store.all_agent_definitions()
            ]
            self.assertEqual(
                agents.count("youtube_project_recovery"), 1
            )
            task = master.task_engine.get("youtube-project-recovery")
            self.assertEqual(
                task.assigned_agent, "youtube_project_recovery"
            )
        finally:
            master.close()

    def test_workers_command_is_registered(self):
        args = build_parser().parse_args(["workers"])
        self.assertEqual(args.command, "workers")

    def test_worker_service_stops_after_keyboard_interrupt(self):
        master = SimpleNamespace(
            start_workers=Mock(),
            stop_workers=Mock(return_value=True),
        )

        with patch("master.cli.threading.Event") as event:
            event.return_value.wait.side_effect = KeyboardInterrupt()
            with contextlib.redirect_stdout(io.StringIO()):
                result = _run_worker_service(master)

        self.assertEqual(result, 0)
        master.start_workers.assert_called_once_with()
        master.stop_workers.assert_called_once_with(timeout=30.0)

    def test_worker_service_reports_shutdown_timeout(self):
        master = SimpleNamespace(
            start_workers=Mock(),
            stop_workers=Mock(return_value=False),
        )

        with patch("master.cli.threading.Event") as event:
            event.return_value.wait.side_effect = KeyboardInterrupt()
            with contextlib.redirect_stdout(io.StringIO()):
                with self.assertRaisesRegex(
                    RuntimeError, "did not stop within 30 seconds"
                ):
                    _run_worker_service(master)

        master.start_workers.assert_called_once_with()
        master.stop_workers.assert_called_once_with(timeout=30.0)

    def test_schedule_cli_lifecycle(self):
        result, output = self.run_cli([
            "schedule", "create",
            "--id", "cli-schedule-001",
            "--title", "Research monitoring",
            "--description", "Monitor business research developments.",
            "--agent-id", "business_research",
            "--capability", "market_analysis",
            "--interval-seconds", "3600",
        ])
        self.assertEqual(result, 0)
        self.assertEqual(json.loads(output)["status"], "active")

        result, output = self.run_cli(["schedule", "list"])
        self.assertEqual(result, 0)
        schedules = json.loads(output)
        self.assertEqual(len(schedules), 1)
        self.assertEqual(schedules[0]["schedule_id"], "cli-schedule-001")

        for action, expected_status in (
            ("pause", "paused"),
            ("resume", "active"),
            ("cancel", "cancelled"),
        ):
            result, output = self.run_cli([
                "schedule", action, "cli-schedule-001"
            ])
            self.assertEqual(result, 0)
            self.assertEqual(json.loads(output)["status"], expected_status)

        result, output = self.run_cli(["schedule", "list"])
        self.assertEqual(result, 0)
        self.assertEqual(json.loads(output)[0]["status"], "cancelled")

    def test_validate_command(self):
        result, output = self.run_cli(["validate"])
        self.assertEqual(result, 0)
        self.assertIn("CONFIGURATION VALID", output)
        self.assertIn("Teams: 7", output)

    def test_status_command(self):
        result, output = self.run_cli(["status"])
        self.assertEqual(result, 0)
        status = json.loads(output)
        self.assertEqual(status["registered_teams"], 7)

    def test_cli_registers_youtube_and_business_research_handlers(self):
        result, output = self.run_cli(["status"])
        self.assertEqual(result, 0, output)

        status = json.loads(output)
        registry = status["handler_registry"]

        self.assertEqual(
            registry["registered_teams"],
            ["business_research", "youtube_content"],
        )
        self.assertCountEqual(
            registry["unavailable_teams"],
            [
                "product_development",
                "marketing_and_sales",
                "automation_and_delivery",
                "finance_and_analytics",
                "quality_assurance",
            ],
        )

    def test_cli_status_does_not_start_workers(self):
        result, output = self.run_cli(["status"])
        self.assertEqual(result, 0, output)

        status = json.loads(output)
        self.assertFalse(status["workers_running"])

    def test_default_command_shows_status(self):
        result, output = self.run_cli([])
        self.assertEqual(result, 0)
        self.assertEqual(
            json.loads(output)["project_name"],
            "Hermes AI Business Team Maker",
        )

    def test_tasks_command_starts_with_empty_list(self):
        result, output = self.run_cli(["tasks"])
        self.assertEqual(result, 0)
        self.assertEqual(json.loads(output), [])

    def test_invalid_config_returns_error(self):
        data = json.loads(
            self.config.read_text(encoding="utf-8-sig")
        )
        data["approvals"]["publishing"] = "optional"
        self.config.write_text(json.dumps(data), encoding="utf-8")

        result, output = self.run_cli(["status"])
        self.assertEqual(result, 2)
        self.assertIn("ERROR:", output)
        self.assertFalse(self.database.exists())

    def test_create_assign_start_and_persist_task(self):
        result, output = self.run_cli([
            "create",
            "--team", "business_research",
            "--title", "Automated lifecycle test",
            "--description", "Verify task persistence.",
        ])
        self.assertEqual(result, 0, output)
        task = json.loads(output)
        task_id = task["task_id"]

        self.assertEqual(len(task_id), 32)
        self.assertEqual(task["status"], "pending")

        result, output = self.run_cli([
            "assign", task_id, "business_research",
        ])
        self.assertEqual(result, 0, output)
        self.assertEqual(json.loads(output)["status"], "assigned")

        result, output = self.run_cli(["start", task_id])
        self.assertEqual(result, 0, output)
        started = json.loads(output)
        self.assertEqual(started["status"], "running")
        self.assertEqual(started["attempts"], 1)

        result, output = self.run_cli(["tasks"])
        self.assertEqual(result, 0, output)
        tasks = json.loads(output)
        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0]["task_id"], task_id)
        self.assertEqual(tasks[0]["status"], "running")
        self.assertEqual(tasks[0]["assigned_agent"], "business_research")

    def test_create_rejects_unknown_team(self):
        result, output = self.run_cli([
            "create",
            "--team", "unknown_team",
            "--title", "Invalid team test",
            "--description", "This should be rejected.",
        ])
        self.assertEqual(result, 2)
        self.assertIn("ERROR:", output)

    def test_start_rejects_pending_task(self):
        result, output = self.run_cli([
            "create",
            "--team", "business_research",
            "--title", "Invalid transition test",
            "--description", "This task has not been assigned.",
        ])
        self.assertEqual(result, 0, output)
        task_id = json.loads(output)["task_id"]

        result, output = self.run_cli(["start", task_id])
        self.assertEqual(result, 2)
        self.assertIn("Only assigned tasks can start", output)

    def test_create_rejects_negative_retries(self):
        result, output = self.run_cli([
            "create",
            "--team", "business_research",
            "--title", "Invalid retries test",
            "--description", "Negative retries must be rejected.",
            "--max-retries", "-1",
        ])
        self.assertEqual(result, 2)
        self.assertIn("max_retries cannot be negative", output)


    def test_run_executes_youtube_task_through_worker(self):
            request = {
                "schema_version": 1,
                "workflow": "youtube_content",
                "channel_goal": "Build a sustainable educational channel",
                "topic": "How renewable energy works",
                "target_audience": "General audience",
                "target_duration_minutes": 8,
                "output_language": "English",
            }

            result, output = self.run_cli([
                "create",
                "--team", "youtube_content",
                "--title", "YouTube worker execution",
                "--description", json.dumps(request),
            ])
            self.assertEqual(result, 0, output)
            task_id = json.loads(output)["task_id"]

            result, output = self.run_cli([
                "assign", task_id, "youtube_content",
            ])
            self.assertEqual(result, 0, output)

            with patch(
                "master.cli.build_youtube_research_adapter",
                return_value=FakeCliResearchAdapter(),
            ) as builder:
                result, output = self.run_cli(["run", task_id])

            builder.assert_called_once_with()
            self.assertEqual(result, 0, output)

            outcome = json.loads(output)
            self.assertEqual(outcome["status"], "completed")
            self.assertEqual(outcome["task"]["status"], "completed")
            self.assertEqual(outcome["task"]["attempts"], 1)

    def test_run_executes_business_research_task_through_worker(self):
        result, output = self.run_cli([
            "create",
            "--team", "business_research",
            "--title", "Business research worker test",
            "--description", json.dumps({
                "schema_version": 1,
                "workflow": "business_research",
                "business_unit": "youtube",
                "objective": "Understand demand for educational videos",
                "market": "Educational YouTube videos",
                "target_customer": "Adult learners",
                "geography": "United States",
                "research_questions": ["What topics show demand?"],
            }),
        ])
        self.assertEqual(result, 0, output)
        task_id = json.loads(output)["task_id"]

        result, output = self.run_cli([
            "assign", task_id, "business_research",
        ])
        self.assertEqual(result, 0, output)

        result, output = self.run_cli(["run", task_id])
        self.assertEqual(result, 0, output)

        outcome = json.loads(output)
        self.assertEqual(outcome["status"], "completed")
        self.assertEqual(outcome["task"]["status"], "completed")
        self.assertEqual(outcome["task"]["attempts"], 1)

        result, output = self.run_cli(["tasks"])
        self.assertEqual(result, 0, output)
        tasks = json.loads(output)
        self.assertEqual(tasks[0]["status"], "completed")
        self.assertEqual(tasks[0]["attempts"], 1)


    def test_team_create_accepts_arbitrary_industry_and_persists(self):
        result, output = self.run_cli([
            "team", "create",
            "--id", "marketing_ai",
            "--name", "Marketing AI Team",
            "--industry", "marketing",
            "--description", "Build profitable marketing services.",
        ])
        self.assertEqual(result, 0, output)

        created = json.loads(output)
        self.assertEqual(created["team_id"], "marketing_ai")
        self.assertEqual(created["industry"], "marketing")
        self.assertEqual(created["agent_id"], "marketing_ai")

        # A separate CLI invocation reloads the persisted team.
        result, output = self.run_cli(["status"])
        self.assertEqual(result, 0, output)
        status = json.loads(output)
        self.assertEqual(status["registered_teams"], 8)
        self.assertIn("marketing_ai", status["team_names"])

    def test_team_create_rejects_duplicate_team(self):
        args = [
            "team", "create",
            "--id", "marketing_ai",
            "--name", "Marketing AI Team",
            "--industry", "marketing",
            "--description", "Build profitable marketing services.",
        ]
        result, output = self.run_cli(args)
        self.assertEqual(result, 0, output)

        result, output = self.run_cli(args)
        self.assertEqual(result, 2)
        self.assertIn("ERROR:", output)

    def test_team_create_rejects_invalid_team_id(self):
        result, output = self.run_cli([
            "team", "create",
            "--id", "Invalid Team!",
            "--name", "Invalid Team",
            "--industry", "any",
            "--description", "This ID must be rejected.",
        ])
        self.assertEqual(result, 2)
        self.assertIn("ERROR:", output)

    def _write_workflow_spec(self):
        spec = {
            "workflow_id": "cli_workflow_001",
            "objective": "Create and validate a profitable service.",
            "request_payload": {
                "schema_version": 1,
                "workflow": "business_research",
                "original_request": "Evaluate an AI services opportunity."
            },
            "stages": ["planning"],
            "stage_specs": {
                "planning": {
                    "role_id": "planner",
                    "title": "Research the AI services market",
                    "instructions": json.dumps({
                        "schema_version": 1,
                        "workflow": "business_research",
                        "business_unit": "ai_services",
                        "objective": "Evaluate a profitable AI service opportunity.",
                        "market": "Small business AI automation services",
                        "target_customer": "Small business owners",
                        "geography": "India",
                        "research_questions": [
                            "What customer problems have measurable demand?",
                            "Which pricing models could be profitable?"
                        ]
                    }),
                    "required_capabilities": ["team:business_research"],
                    "max_retries": 0
                }
            },
            "team": {
                "team_id": "cli_business_team",
                "display_name": "CLI Business Team",
                "industry": "any industry",
                "mission": "Build a profitable service.",
                "description": "CLI workflow integration test.",
                "roles": [
                    {
                        "role_id": "planner",
                        "name": "Business Planner",
                        "responsibilities": ["Plan the workflow"],
                        "capabilities": ["team:business_research"],
                        "skill_ids": [],
                        "max_concurrency": 1
                    }
                ],
                "workflows": ["business_creation"],
                "revenue_streams": ["Service revenue"],
                "kpis": ["Profitability"]
            }
        }
        spec_path = self.root / "workflow_spec.json"
        spec_path.write_text(json.dumps(spec), encoding="utf-8")
        return spec_path

    def _create_bound_planning_task(self):
        spec_path = self._write_workflow_spec()
        result, output = self.run_cli([
            "workflow", "create", "--spec", str(spec_path),
        ])
        self.assertEqual(result, 0, output)

        store = TaskStore(self.database)
        try:
            blueprint = store.get_team_blueprint("cli_business_team")
            role = next(
                item for item in blueprint.roles
                if item.role_id == "planner"
            )
            agent_id = blueprint.agent_id_for(role)
            workflow = store.get_business_workflow("cli_workflow_001")
            self.assertEqual(
                workflow["request_payload"],
                {
                    "schema_version": 1,
                    "workflow": "business_research",
                    "original_request": "Evaluate an AI services opportunity."
                },
            )
            instructions = workflow["stage_specs"]["planning"]["instructions"]

            task = Task(
                task_id="cli_bound_planner_001",
                title="Persisted business planning task",
                description=instructions,
                required_capabilities=("team:business_research",),
                max_retries=0,
            )
            store.create_and_bind_business_workflow_stage_task(
                "cli_workflow_001", "planning", task, agent_id
            )
        finally:
            store.close()

        return task.task_id

    def test_run_restores_handler_for_persisted_specialist_task(self):
        task_id = self._create_bound_planning_task()

        result, output = self.run_cli(["run", task_id])

        self.assertEqual(result, 0, output)
        outcome = json.loads(output)
        self.assertEqual(outcome["status"], "completed")
        self.assertEqual(outcome["task"]["status"], "completed")
        self.assertEqual(outcome["task"]["attempts"], 1)

    def test_run_rejects_specialist_assignment_mismatching_workflow_binding(self):
        task_id = self._create_bound_planning_task()

        store = TaskStore(self.database)
        try:
            task = store.get(task_id)
            task.assigned_agent = "different_specialist"
            store.save(task)
        finally:
            store.close()

        result, output = self.run_cli(["run", task_id])

        self.assertEqual(result, 1, output)
        self.assertEqual(json.loads(output)["status"], "no_handler")

        store = TaskStore(self.database)
        try:
            unchanged = store.get(task_id)
            self.assertEqual(unchanged.status, TaskStatus.ASSIGNED)
            self.assertEqual(unchanged.attempts, 0)
            self.assertEqual(
                unchanged.assigned_agent, "different_specialist"
            )
        finally:
            store.close()

    def test_run_does_not_fallback_for_unmapped_specialist_task(self):
        task_id = "cli_unmapped_specialist_001"
        store = TaskStore(self.database)
        try:
            store.save(Task(
                task_id=task_id,
                title="Unmapped specialist task",
                description="This task has no persisted workflow binding.",
                required_capabilities=("team:business_research",),
                status=TaskStatus.ASSIGNED,
                assigned_agent="unmapped_specialist",
                max_retries=0,
            ))
        finally:
            store.close()

        result, output = self.run_cli(["run", task_id])

        self.assertEqual(result, 1, output)
        self.assertEqual(json.loads(output)["status"], "no_handler")

        store = TaskStore(self.database)
        try:
            unchanged = store.get(task_id)
            self.assertEqual(unchanged.status, TaskStatus.ASSIGNED)
            self.assertEqual(unchanged.attempts, 0)
        finally:
            store.close()

    def test_workflow_create_persists_team_and_workflow(self):
        spec_path = self._write_workflow_spec()

        result, output = self.run_cli([
            "workflow", "create", "--spec", str(spec_path),
        ])

        self.assertEqual(result, 0, output)
        created = json.loads(output)
        self.assertEqual(created["status"], "created")
        self.assertEqual(created["team_id"], "cli_business_team")

        result, output = self.run_cli([
            "workflow", "status", "cli_workflow_001",
        ])
        self.assertEqual(result, 0, output)
        progress = json.loads(output)
        self.assertEqual(progress["workflow_id"], "cli_workflow_001")

    def _write_youtube_production_workflow_spec(self):
        spec_path = self._write_workflow_spec()
        spec = json.loads(spec_path.read_text(encoding="utf-8"))

        stage = spec["stage_specs"]["planning"]
        stage["required_capabilities"] = ["youtube:production"]
        spec["team"]["roles"][0]["capabilities"] = [
            "youtube:production"
        ]

        spec_path.write_text(json.dumps(spec), encoding="utf-8")
        return spec_path

    def test_workflow_registration_uses_youtube_production_handler(self):
        self._write_youtube_production_workflow_spec()

        result, output = self.run_cli([
            "workflow", "create", "--spec",
            str(self.root / "workflow_spec.json"),
        ])
        self.assertEqual(result, 0, output)

        calls = []

        def production_handler(task, context):
            calls.append(task.task_id)
            return "production routing test"

        with (
            patch(
                "master.cli.build_youtube_production_handler",
                return_value=production_handler,
            ) as builder,
            patch("master.cli._build_nvidia_specialist_worker") as nvidia,
        ):
            result, output = self.run_cli([
                "workflow", "run", "cli_workflow_001",
            ])

        builder.assert_called_once_with("cli_workflow_001")
        nvidia.assert_not_called()
        self.assertEqual(result, 0, output)
        self.assertEqual(len(calls), 1)

    def test_assigned_task_restoration_uses_youtube_production_handler(self):
        spec_path = self._write_youtube_production_workflow_spec()

        result, output = self.run_cli([
            "workflow", "create", "--spec", str(spec_path),
        ])
        self.assertEqual(result, 0, output)

        task_id = "cli_bound_youtube_production_001"
        store = TaskStore(self.database)
        try:
            blueprint = store.get_team_blueprint("cli_business_team")
            role = next(
                item for item in blueprint.roles
                if item.role_id == "planner"
            )
            agent_id = blueprint.agent_id_for(role)
            workflow = store.get_business_workflow("cli_workflow_001")
            instructions = workflow["stage_specs"]["planning"]["instructions"]

            task = Task(
                task_id=task_id,
                title="YouTube production routing test",
                description=instructions,
                required_capabilities=("youtube:production",),
                max_retries=0,
            )
            store.create_and_bind_business_workflow_stage_task(
                "cli_workflow_001", "planning", task, agent_id
            )
        finally:
            store.close()

        calls = []

        def production_handler(task, context):
            calls.append(task.task_id)
            return "production routing test"

        with (
            patch(
                "master.cli.build_youtube_production_handler",
                return_value=production_handler,
            ) as builder,
            patch("master.cli._build_nvidia_specialist_worker") as nvidia,
        ):
            result, output = self.run_cli(["run", task_id])

        builder.assert_called_once_with("cli_workflow_001")
        nvidia.assert_not_called()
        self.assertEqual(result, 0, output)
        self.assertEqual(calls, [task_id])
    def test_workflow_run_restores_persisted_youtube_content_handler(self):
        spec_path = self._write_workflow_spec()
        spec = json.loads(spec_path.read_text(encoding="utf-8"))

        request = {
            "schema_version": 1,
            "workflow": "youtube_content",
            "channel_goal": "Build a profitable educational channel",
            "topic": "Practical AI automation",
            "target_audience": "Small business owners",
            "target_duration_minutes": 10,
            "output_language": "English",
        }

        stage = spec["stage_specs"]["planning"]
        stage["instructions"] = json.dumps(request)
        stage["required_capabilities"] = ["team:youtube_content"]
        spec["team"]["roles"][0]["capabilities"] = [
            "team:youtube_content"
        ]
        spec_path.write_text(json.dumps(spec), encoding="utf-8")

        result, output = self.run_cli([
            "workflow", "create", "--spec", str(spec_path),
        ])
        self.assertEqual(result, 0, output)

        with patch(
            "master.cli.build_youtube_research_adapter",
            return_value=FakeCliResearchAdapter(),
        ) as builder:
            result, output = self.run_cli([
                "workflow", "run", "cli_workflow_001",
            ])

        builder.assert_called_once_with()
        self.assertEqual(result, 0, output)

        completed = json.loads(output)
        self.assertEqual(completed["status"], "workflow_completed")

    def test_workflow_run_restores_persisted_business_research_handler(self):
        spec_path = self._write_workflow_spec()

        result, output = self.run_cli([
            "workflow", "create", "--spec", str(spec_path),
        ])
        self.assertEqual(result, 0, output)

        # A separate CLI invocation loads the persisted workflow and blueprint.
        result, output = self.run_cli([
            "workflow", "run", "cli_workflow_001",
        ])
        self.assertEqual(result, 0, output)
        completed = json.loads(output)
        self.assertEqual(completed["status"], "workflow_completed")

        # A further invocation can read the completed persisted workflow.
        result, output = self.run_cli([
            "workflow", "resume", "cli_workflow_001",
        ])
        self.assertEqual(result, 0, output)
        resumed = json.loads(output)
        self.assertEqual(resumed["status"], "workflow_completed")

    def test_workflow_create_accepts_objective_and_uses_planner(self):
        role = SpecialistRole(
            role_id="market-analyst",
            name="Market Analyst",
            responsibilities=("Research market opportunities",),
            capabilities=("market research",),
        )
        plan = SimpleNamespace(
            blueprint=SimpleNamespace(roles=(role,)),
            workflow_id="generated_workflow",
            objective="Build a profitable AI business",
            stages=("research",),
            stage_specs={"research": {"role_id": "planner"}},
        )
        coordinator_result = {
            "team_id": "generated_team",
            "workflow": {"workflow_id": "generated_workflow"},
        }

        config = json.loads(self.config.read_text(encoding="utf-8-sig"))
        config["skill_roots"] = []
        self.config.write_text(
            json.dumps(config, indent=2),
            encoding="utf-8",
        )

        with (
            patch("master.cli.NVIDIAPlanGenerator") as generator_class,
            patch("master.cli.BusinessPlanner") as planner_class,
            patch("master.cli.BusinessCoordinator") as coordinator_class,
        ):
            planner_class.return_value.create_plan.return_value = plan
            coordinator_class.return_value.create_business.return_value = (
                coordinator_result
            )

            result, output = self.run_cli([
                "workflow", "create",
                "--objective", "Build a profitable AI business",
            ])

        self.assertEqual(result, 0, output)
        created = json.loads(output)
        self.assertEqual(created["team_id"], "generated_team")

        recommendations = created["skill_recommendations"]
        self.assertTrue(recommendations["approval_required"])
        self.assertEqual(recommendations["catalog_skill_count"], 0)
        self.assertEqual(len(recommendations["roles"]), 1)
        self.assertEqual(
            recommendations["roles"][0]["role_id"],
            "market-analyst",
        )
        self.assertEqual(
            recommendations["roles"][0]["recommendations"],
            [],
        )
        self.assertFalse(recommendations["automatic_assignment"])
        self.assertFalse(recommendations["automatic_approval"])
        self.assertFalse(recommendations["automatic_loading"])
        self.assertEqual(role.skill_ids, ())
        generator_class.assert_called_once_with()
        planner_class.assert_called_once_with(generator_class.return_value)
        planner_class.return_value.create_plan.assert_called_once_with(
            "Build a profitable AI business"
        )
        coordinator_class.return_value.create_business.assert_called_once_with(
            blueprint=plan.blueprint,
            workflow_id=plan.workflow_id,
            objective=plan.objective,
            stages=plan.stages,
            stage_specs=plan.stage_specs,
            request_payload={
                "raw_request": "Build a profitable AI business"
            },
        )

    def test_workflow_create_objective_does_not_persist_when_planning_fails(self):
        with (
            patch("master.cli.NVIDIAPlanGenerator"),
            patch("master.cli.BusinessPlanner") as planner_class,
            patch("master.cli.BusinessCoordinator") as coordinator_class,
        ):
            planner_class.return_value.create_plan.side_effect = ValueError(
                "Plan validation failed"
            )
            result, output = self.run_cli([
                "workflow", "create",
                "--objective", "Build a profitable AI business",
            ])

        self.assertEqual(result, 2, output)
        self.assertIn("Plan validation failed", output)
        coordinator_class.return_value.create_business.assert_not_called()

    def test_workflow_status_rejects_unknown_workflow(self):
        result, output = self.run_cli([
            "workflow", "status", "missing_workflow",
        ])

        self.assertEqual(result, 1)
        self.assertEqual(
            json.loads(output)["status"],
            "unknown_workflow",
        )

    def test_workflow_run_rejects_unknown_workflow(self):
        result, output = self.run_cli([
            "workflow", "run", "missing_workflow",
        ])

        self.assertEqual(result, 1)
        self.assertEqual(
            json.loads(output)["status"],
            "unknown_workflow",
        )

    def test_workflow_run_restores_persisted_generic_specialist_handler(self):
        spec_path = self._write_workflow_spec()
        spec = json.loads(spec_path.read_text(encoding="utf-8"))

        capability = "team:marketing_strategy"
        stage = spec["stage_specs"]["planning"]
        stage["required_capabilities"] = [capability]
        spec["team"]["roles"][0]["capabilities"] = [capability]
        spec_path.write_text(json.dumps(spec), encoding="utf-8")

        result, output = self.run_cli([
            "workflow", "create", "--spec", str(spec_path),
        ])
        self.assertEqual(result, 0, output)

        with patch("master.cli.NvidiaSpecialistRuntime") as runtime_class:
            runtime_class.return_value.execute.return_value = json.dumps({
                "summary": "Marketing strategy specialist test",
                "deliverable": "A mocked specialist deliverable",
                "assumptions": [],
                "unknowns": [],
                "verification_required": [],
                "approval_required": [],
                "evidence_status": "ai_generated_unverified",
                "external_actions_performed": [],
            })

            result, output = self.run_cli([
                "workflow", "run", "cli_workflow_001",
            ])

        self.assertEqual(result, 0, output)
        self.assertEqual(
            json.loads(output)["status"],
            "workflow_completed",
        )
        runtime_class.assert_called_once_with()
        runtime_class.return_value.execute.assert_called_once()
if __name__ == "__main__":
    unittest.main()



class ApprovedSkillCliRoutingTests(unittest.TestCase):
    def test_rejects_role_agent_skill_assignment_mismatch(self):
        from master.cli import _build_nvidia_specialist_worker

        master = SimpleNamespace()
        role = SimpleNamespace(skill_ids=("market-research",))
        agent = SimpleNamespace(skill_ids=("sales-research",))

        worker = _build_nvidia_specialist_worker(master, role, agent)

        self.assertIsNone(worker)

    def test_assigned_skills_are_loaded_and_passed_to_runtime(self):
        from master.cli import _build_nvidia_specialist_worker

        record = object()
        loaded = SimpleNamespace(
            skill_id="market-research",
            instructions="Research market demand.",
        )

        class FakeSnapshot:
            def get(self, skill_id):
                return (record,)

        class FakeLoader:
            def __init__(self):
                self.received = None

            def load_many(self, records):
                self.received = tuple(records)
                return (loaded,)

        loader = FakeLoader()
        master = SimpleNamespace(
            skill_catalog_snapshot=FakeSnapshot(),
            skill_loader=loader,
        )
        role = SimpleNamespace(skill_ids=("market-research",))
        agent = SimpleNamespace(skill_ids=("market-research",))
        task = object()
        context = object()

        worker = _build_nvidia_specialist_worker(master, role, agent)
        self.assertIsNotNone(worker)

        with patch("master.cli.NvidiaSpecialistRuntime") as runtime_class:
            runtime_class.return_value.execute.return_value = "completed"

            result = worker(task, context)

            self.assertEqual(result, "completed")
            runtime_class.return_value.execute.assert_called_once()
            call = runtime_class.return_value.execute.call_args

            self.assertIs(call.args[0], task)
            self.assertIs(call.args[1], context)
            skill_loader = call.kwargs["skill_loader"]

            self.assertEqual(skill_loader(), (loaded,))
            self.assertEqual(loader.received, (record,))

    def test_missing_or_duplicate_catalog_skill_is_rejected(self):
        from master.cli import _build_nvidia_specialist_worker
        from integrations.approved_skill_loader import SkillLoadError

        role = SimpleNamespace(skill_ids=("market-research",))
        agent = SimpleNamespace(skill_ids=("market-research",))

        for matches in ((), (object(), object())):
            master = SimpleNamespace(
                skill_catalog_snapshot=SimpleNamespace(
                    get=lambda skill_id, matches=matches: matches
                ),
                skill_loader=SimpleNamespace(
                    load_many=lambda records: tuple(records)
                ),
            )

            worker = _build_nvidia_specialist_worker(master, role, agent)
            self.assertIsNotNone(worker)

            with patch("master.cli.NvidiaSpecialistRuntime") as runtime_class:
                worker(object(), object())

                runtime_class.return_value.execute.assert_called_once()
                skill_loader = (
                    runtime_class.return_value.execute.call_args.kwargs[
                        "skill_loader"
                    ]
                )
                with self.assertRaises(SkillLoadError):
                    skill_loader()


