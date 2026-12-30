from __future__ import annotations

from orchestration.worker_runner import WorkerRunner

import argparse
import os
import threading
from datetime import datetime, timezone

from orchestration.automation_scheduler import (
    ScheduleDefinition,
    first_due_at,
)
import json
import uuid
from dataclasses import asdict
from pathlib import Path

from .agent import MasterAgent
from business.business_planner import BusinessPlanner
from integrations.nvidia_plan_generator import NVIDIAPlanGenerator
from integrations.nvidia_specialist_runtime import NvidiaSpecialistRuntime
from integrations.approved_skill_loader import SkillLoadError
from .business_coordinator import BusinessCoordinator
from business.team_blueprint import SpecialistRole, TeamBlueprint, validate_stage_specs
from teams.youtube_content import youtube_content_handler
from teams.business_research import business_research_handler
from integrations.youtube_research_runtime import build_youtube_research_adapter
from .config import ConfigurationError, load_config
from orchestration.task_engine import Task
from agents.registry import AgentDefinition
from integrations.youtube_project_recovery import build_youtube_project_recovery_handler
from integrations.youtube_production import build_youtube_production_handler


YOUTUBE_RECOVERY_AGENT_ID = "youtube_project_recovery"
YOUTUBE_RECOVERY_TASK_ID = "youtube-project-recovery"
YOUTUBE_PROJECT_ROOT = Path(
    Path(os.environ.get("HERMES_YOUTUBE_PROJECT_ROOT", str(Path.home() / "HermesResearch" / "youtube-viral-bot")))
)


def _setup_youtube_recovery(master):
    task = master.task_engine.get(YOUTUBE_RECOVERY_TASK_ID)

    if tuple(task.required_capabilities) != ("team:youtube_content",):
        raise ValueError("Recovery task capability does not match.")

    agent_id = YOUTUBE_RECOVERY_AGENT_ID

    if master.store.get_team("youtube_content") is None:
        master.store.save_team(
            "youtube_content",
            "YouTube Content Team",
            "content_creation",
            "Existing YouTube channel content production and monetization workflow",
        )

    try:
        agent = master.registry.get(agent_id)
    except KeyError:
        agent = AgentDefinition(
            agent_id=agent_id,
            name="YouTube Project Recovery Specialist",
            team="youtube_content",
            capabilities=("team:youtube_content",),
        )
        master.store.save_agent_definition(agent)
        master.registry.register(agent)
    else:
        if (
            agent.team != "youtube_content"
            or agent.capabilities != ("team:youtube_content",)
            or not agent.enabled
        ):
            raise ValueError(
                "Existing recovery specialist has unexpected configuration."
            )

    if task.assigned_agent is None:
        master.task_engine.assign(YOUTUBE_RECOVERY_TASK_ID, agent_id)
    elif task.assigned_agent != agent_id:
        raise ValueError("Recovery task is assigned to another agent.")

    task = master.task_engine.get(YOUTUBE_RECOVERY_TASK_ID)

    print(json.dumps({
        "task_id": task.task_id,
        "status": task.status.value,
        "assigned_agent": task.assigned_agent,
        "workers_started": False,
        "production_pipeline_executed": False,
    }, indent=2))


def _restore_youtube_recovery_handler(master):
    try:
        task = master.task_engine.get(YOUTUBE_RECOVERY_TASK_ID)
    except KeyError:
        return False

    if task.assigned_agent != YOUTUBE_RECOVERY_AGENT_ID:
        return False

    agent = master.registry.get(YOUTUBE_RECOVERY_AGENT_ID)

    if (
        agent.team != "youtube_content"
        or agent.capabilities != ("team:youtube_content",)
        or not agent.enabled
    ):
        raise ValueError("Recovery specialist validation failed.")

    handler = build_youtube_project_recovery_handler(
        YOUTUBE_PROJECT_ROOT
    )
    master.register_agent_handler(YOUTUBE_RECOVERY_AGENT_ID, handler)
    return True


def _youtube_content_worker(task, context):
    request = context.workflow_request_payload() if callable(getattr(context, "workflow_request_payload", None)) else None
    query = request.get("research_query") if isinstance(request, dict) else None
    adapter = build_youtube_research_adapter(discovery_provider="wikipedia", search_query=query)
    return youtube_content_handler(
        task, context, research_adapter=adapter
    )


def _nvidia_specialist_worker(task, context):
    runtime = NvidiaSpecialistRuntime()
    return runtime.execute(task, context)


def _build_nvidia_specialist_worker(master, role, agent):
    """Bind only the exact skills assigned to the validated specialist."""
    role_skill_ids = tuple(getattr(role, "skill_ids", ()))
    agent_skill_ids = tuple(getattr(agent, "skill_ids", ()))

    if role_skill_ids != agent_skill_ids:
        return None

    if (
        len(role_skill_ids) != len(set(role_skill_ids))
        or any(
            not isinstance(skill_id, str) or not skill_id.strip()
            for skill_id in role_skill_ids
        )
    ):
        return None

    if not role_skill_ids:
        return _nvidia_specialist_worker

    def load_assigned_skills():
        snapshot = master.skill_catalog_snapshot
        records = []

        for skill_id in role_skill_ids:
            matches = snapshot.get(skill_id)
            if len(matches) != 1:
                raise SkillLoadError(
                    "Assigned skill is missing or has duplicate catalog entries: "
                    + skill_id
                )
            records.append(matches[0])

        return master.skill_loader.load_many(records)

    def worker(task, context):
        runtime = NvidiaSpecialistRuntime()
        return runtime.execute(
            task,
            context,
            skill_loader=load_assigned_skills,
        )

    return worker

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = PROJECT_ROOT / "config" / "business_team.json"
DEFAULT_DATABASE = PROJECT_ROOT / "state" / "tasks.db"


def _register_workflow_handlers(master, workflow_id):
    """Restore handlers only for validated specialists in a persisted workflow."""
    workflow = master.store.get_business_workflow(workflow_id)
    if workflow is None:
        return

    team_id = workflow.get("team_id")
    blueprint = master.store.get_team_blueprint(team_id)
    if blueprint is None or blueprint.team_id != team_id:
        return

    try:
        specs = validate_stage_specs(
            blueprint, workflow["stages"], workflow["stage_specs"]
        )
    except (KeyError, TypeError, ValueError):
        return

    approved_handlers = {
        ("team:business_research",): business_research_handler,
        ("team:youtube_content",): _youtube_content_worker,
        ("youtube:production",): build_youtube_production_handler(workflow_id),
    }

    registered = {}
    for stage in workflow["stages"]:
        spec = specs[stage]
        capabilities = tuple(spec["required_capabilities"])
        handler = approved_handlers.get(capabilities)
        if handler is None:
            handler = _nvidia_specialist_worker

        matching_roles = [
            role for role in blueprint.roles
            if role.role_id == spec["role_id"]
        ]
        if len(matching_roles) != 1:
            continue

        expected_agent_id = blueprint.agent_id_for(matching_roles[0])
        try:
            agent = master.registry.get(expected_agent_id)
        except (KeyError, TypeError):
            continue

        if (
            not agent.enabled
            or agent.agent_id != expected_agent_id
            or agent.team != team_id
        ):
            continue

        agent_capabilities = getattr(agent, "capabilities", ())
        if not isinstance(agent_capabilities, (list, tuple, set, frozenset)):
            continue
        if not set(capabilities).issubset(set(agent_capabilities)):
            continue

        if capabilities not in approved_handlers:
            handler = _build_nvidia_specialist_worker(
                master, matching_roles[0], agent
            )
            if handler is None:
                continue

        if expected_agent_id in registered:
            if registered[expected_agent_id] != capabilities:
                raise ValueError("A specialist cannot serve conflicting capability contracts.")
            continue
        master.register_agent_handler(expected_agent_id, handler)
        registered[expected_agent_id] = capabilities


def _register_task_workflow_handler(master, task_id):
    """Restore an approved handler only for the exact persisted task stage."""
    if not isinstance(task_id, str) or not task_id.strip():
        return

    try:
        task = master.store.get(task_id)
        binding = master.store.find_business_workflow_stage_for_task(task_id)
    except (KeyError, TypeError, ValueError):
        return

    if not isinstance(binding, dict):
        return

    workflow_id = binding.get("workflow_id")
    stage = binding.get("stage")
    if not isinstance(workflow_id, str) or not workflow_id.strip():
        return
    if not isinstance(stage, str) or not stage.strip():
        return

    workflow = master.store.get_business_workflow(workflow_id)
    if not isinstance(workflow, dict):
        return
    if workflow.get("workflow_id") != workflow_id:
        return

    stages = workflow.get("stages")
    task_ids = workflow.get("stage_task_ids")
    team_id = workflow.get("team_id")
    if not isinstance(stages, (list, tuple)) or stage not in stages:
        return
    if not isinstance(task_ids, dict) or task_ids.get(stage) != task_id:
        return
    if not isinstance(team_id, str) or not team_id.strip():
        return

    blueprint = master.store.get_team_blueprint(team_id)
    if blueprint is None or blueprint.team_id != team_id:
        return

    try:
        specs = validate_stage_specs(
            blueprint, stages, workflow.get("stage_specs")
        )
    except (KeyError, TypeError, ValueError):
        return

    spec = specs.get(stage)
    if not isinstance(spec, dict):
        return

    capabilities = spec.get("required_capabilities")
    if not isinstance(capabilities, (list, tuple)):
        return
    capabilities = tuple(capabilities)
    if (
        not capabilities
        or any(
            not isinstance(item, str) or not item.strip()
            for item in capabilities
        )
    ):
        return

    task_capabilities = getattr(task, "required_capabilities", None)
    if not isinstance(task_capabilities, (list, tuple)):
        return
    if tuple(task_capabilities) != capabilities:
        return

    approved_handlers = {
        ("team:business_research",): business_research_handler,
        ("team:youtube_content",): _youtube_content_worker,
        ("youtube:production",): build_youtube_production_handler(workflow_id),
    }
    handler = approved_handlers.get(capabilities)
    if handler is None:
        handler = _nvidia_specialist_worker

    matching_roles = [
        role for role in blueprint.roles
        if role.role_id == spec.get("role_id")
    ]
    if len(matching_roles) != 1:
        return

    expected_agent_id = blueprint.agent_id_for(matching_roles[0])
    if task.assigned_agent != expected_agent_id:
        return

    try:
        agent = master.registry.get(expected_agent_id)
    except KeyError:
        return

    if (
        not agent.enabled
        or agent.agent_id != expected_agent_id
        or agent.team != team_id
    ):
        return

    agent_capabilities = getattr(agent, "capabilities", ())
    if not isinstance(agent_capabilities, (list, tuple, set, frozenset)):
        return
    if not set(capabilities).issubset(set(agent_capabilities)):
        return

    if capabilities not in approved_handlers:
        handler = _build_nvidia_specialist_worker(
            master, matching_roles[0], agent
        )
        if handler is None:
            return

    master.register_agent_handler(expected_agent_id, handler)

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hermes-master",
        description="Hermes AI Business Team Maker",
    )
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--database", type=Path, default=DEFAULT_DATABASE)

    commands = parser.add_subparsers(dest="command")

    commands.add_parser("validate", help="Validate configuration")
    commands.add_parser("status", help="Show Master Agent status")
    commands.add_parser("tasks", help="List persisted tasks")
    commands.add_parser("workers", help="Run the background worker service")
    commands.add_parser(
        "youtube-recovery",
        help="Set up the existing YouTube project recovery task",
    )

    team = commands.add_parser("team", help="Manage AI teams")
    team_commands = team.add_subparsers(dest="team_command", required=True)

    team_create = team_commands.add_parser(
        "create", help="Create a persistent AI team"
    )
    team_create.add_argument("--id", required=True)
    team_create.add_argument("--name", required=True)
    team_create.add_argument("--industry", required=True)
    team_create.add_argument("--description", required=True)

    workflow = commands.add_parser(
        "workflow", help="Create and manage persistent business workflows"
    )
    workflow_commands = workflow.add_subparsers(
        dest="workflow_command", required=True
    )

    workflow_create = workflow_commands.add_parser(
        "create", help="Create a team and workflow from a specification or objective"
    )
    creation_mode = workflow_create.add_mutually_exclusive_group(required=True)
    creation_mode.add_argument("--spec", type=Path)
    creation_mode.add_argument("--objective")

    workflow_status = workflow_commands.add_parser(
        "status", help="Show persisted workflow progress"
    )
    workflow_status.add_argument("workflow_id")

    workflow_run = workflow_commands.add_parser(
        "run", help="Execute a persisted workflow"
    )
    workflow_run.add_argument("workflow_id")

    workflow_resume = workflow_commands.add_parser(
        "resume", help="Resume a persisted workflow"
    )
    workflow_resume.add_argument("workflow_id")

    schedule = commands.add_parser(
        "schedule", help="Manage persistent interval automation schedules"
    )
    schedule_commands = schedule.add_subparsers(
        dest="schedule_command", required=True
    )

    schedule_create = schedule_commands.add_parser(
        "create", help="Create an interval schedule"
    )
    schedule_create.add_argument("--id", required=True)
    schedule_create.add_argument("--title", required=True)
    schedule_create.add_argument("--description", required=True)
    schedule_create.add_argument("--agent-id", required=True)
    schedule_create.add_argument(
        "--capability", action="append", required=True,
        help="Required specialist capability; repeat for multiple capabilities",
    )
    schedule_create.add_argument("--interval-seconds", type=int, required=True)
    schedule_create.add_argument("--timezone-name", default="UTC")
    schedule_create.add_argument("--max-retries", type=int, default=2)
    schedule_create.add_argument(
        "--start-at",
        help="Optional timezone-aware ISO 8601 recurrence anchor",
    )

    schedule_commands.add_parser("list", help="List all schedules")

    for action in ("pause", "resume", "cancel"):
        schedule_action = schedule_commands.add_parser(
            action, help=f"{action.capitalize()} a schedule"
        )
        schedule_action.add_argument("schedule_id")

    create = commands.add_parser("create", help="Create a persistent task")
    create.add_argument("--team", required=True)
    create.add_argument("--title", required=True)
    create.add_argument("--description", required=True)
    create.add_argument("--max-retries", type=int, default=2)

    assign = commands.add_parser("assign", help="Assign a task to a team")
    assign.add_argument("task_id")
    assign.add_argument("agent_id")

    start = commands.add_parser("start", help="Mark an assigned task as running")
    start.add_argument("task_id")

    run = commands.add_parser(
        "run",
        help="Execute an assigned task through its registered worker",
    )
    run.add_argument("task_id")

    return parser


def _task_output(task: Task) -> dict:
    return {
        "task_id": task.task_id,
        "title": task.title,
        "status": task.status,
        "assigned_agent": task.assigned_agent,
        "attempts": task.attempts,
    }


def _load_workflow_request_payload(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError("Workflow specification must be a JSON object.")
    payload = data.get("request_payload", {})
    if not isinstance(payload, dict):
        raise ValueError("'request_payload' must be a JSON object.")
    return payload


def _load_workflow_spec(path: Path) -> tuple:
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError("Workflow specification must be a JSON object.")

    team_data = data["team"]
    if not isinstance(team_data, dict):
        raise ValueError("'team' must be a JSON object.")

    roles_data = team_data["roles"]
    if not isinstance(roles_data, list):
        raise ValueError("'team.roles' must be a JSON array.")

    roles = tuple(
        SpecialistRole(
            role_id=role["role_id"],
            name=role["name"],
            responsibilities=tuple(role["responsibilities"]),
            capabilities=tuple(role["capabilities"]),
            skill_ids=tuple(role.get("skill_ids", [])),
            max_concurrency=role.get("max_concurrency", 1),
        )
        for role in roles_data
    )

    blueprint = TeamBlueprint(
        team_id=team_data["team_id"],
        display_name=team_data["display_name"],
        industry=team_data["industry"],
        mission=team_data["mission"],
        description=team_data["description"],
        roles=roles,
        workflows=tuple(team_data["workflows"]),
        revenue_streams=tuple(team_data["revenue_streams"]),
        kpis=tuple(team_data["kpis"]),
    )

    stages = data["stages"]
    if not isinstance(stages, list):
        raise ValueError("'stages' must be a JSON array.")

    stage_specs = data.get("stage_specs")
    if stage_specs is not None and not isinstance(stage_specs, dict):
        raise ValueError("'stage_specs' must be a JSON object.")

    return (
        blueprint,
        data["workflow_id"],
        data["objective"],
        stages,
        stage_specs,
    )


def _run_worker_service(master: MasterAgent) -> int:
    """Run scheduler and workers in the foreground until interrupted."""
    master.start_workers()
    print("Worker service running. Press Ctrl+C to stop.")
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        print("Stopping worker service...")
    finally:
        stopped = master.stop_workers(timeout=30.0)
    if not stopped:
        raise RuntimeError("Worker service did not stop within 30 seconds.")
    print("Worker service stopped.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    command = args.command or "status"

    try:
        if command == "validate":
            config = load_config(args.config)
            print("CONFIGURATION VALID")
            print(f"Project: {config['project_name']}")
            print(f"Teams: {len(config['teams'])}")
            print(f"Business units: {len(config['business_units'])}")
            return 0

        with MasterAgent.load(args.config, args.database) as master:
            master.register_handler("youtube_content", _youtube_content_worker)
            master.register_handler("business_research", business_research_handler)

            if command == "youtube-recovery":
                _setup_youtube_recovery(master)
                return 0

            if command == "workers":
                _restore_youtube_recovery_handler(master)
                return _run_worker_service(master)

            if command == "team" and args.team_command == "create":
                agent = master.create_team(
                    team_id=args.id,
                    display_name=args.name,
                    industry=args.industry,
                    description=args.description,
                )
                print(json.dumps({
                    "team_id": args.id,
                    "display_name": args.name,
                    "industry": args.industry,
                    "description": args.description,
                    "agent_id": agent.agent_id,
                }, indent=2))
                return 0

            if command == "schedule":
                if args.schedule_command == "create":
                    start_at = (
                        datetime.fromisoformat(args.start_at)
                        if args.start_at
                        else datetime.now(timezone.utc)
                    )
                    if start_at.tzinfo is None or start_at.utcoffset() is None:
                        raise ValueError(
                            "--start-at must include a timezone offset."
                        )

                    definition = ScheduleDefinition(
                        schedule_id=args.id,
                        title=args.title,
                        description=args.description,
                        agent_id=args.agent_id,
                        required_capabilities=tuple(args.capability),
                        recurrence_kind="interval",
                        interval_seconds=args.interval_seconds,
                        timezone_name=args.timezone_name,
                        max_retries=args.max_retries,
                    )
                    next_run = first_due_at(
                        start_at, definition.interval_seconds
                    )
                    result = master.store.create_automation_schedule(
                        definition, next_run
                    )
                    print(json.dumps(result, indent=2))
                    return 0

                if args.schedule_command == "list":
                    print(json.dumps(
                        list(master.store.list_automation_schedules()),
                        indent=2,
                    ))
                    return 0

                target_status = {
                    "pause": "paused",
                    "resume": "active",
                    "cancel": "cancelled",
                }[args.schedule_command]
                changed = master.store.set_automation_schedule_status(
                    args.schedule_id, target_status
                )
                print(json.dumps({
                    "schedule_id": args.schedule_id,
                    "status": target_status if changed else "not_found",
                }, indent=2))
                return 0 if changed else 1

            if command == "workflow":
                coordinator = BusinessCoordinator(master)

                if args.workflow_command == "create":
                    if args.spec is not None:
                        blueprint, workflow_id, objective, stages, stage_specs = (
                            _load_workflow_spec(args.spec)
                        )
                        request_payload = _load_workflow_request_payload(args.spec)
                    else:
                        request_payload = {"raw_request": args.objective}
                        planner = BusinessPlanner(NVIDIAPlanGenerator())
                        plan = planner.create_plan(args.objective)
                        blueprint = plan.blueprint
                        workflow_id = plan.workflow_id
                        objective = plan.objective
                        stages = plan.stages
                        stage_specs = plan.stage_specs

                    skill_recommendations = None
                    if args.spec is None:
                        role_reports = []
                        for role in getattr(blueprint, "roles", ()):
                            report = master.skill_recommendation_engine.recommend(
                                master.skill_catalog_snapshot,
                                role,
                            )
                            role_reports.append(asdict(report))

                        skill_recommendations = {
                            "approval_required": True,
                            "catalog_skill_count": len(
                                master.skill_catalog_snapshot.skills
                            ),
                            "catalog_errors": list(
                                master.skill_catalog_snapshot.errors
                            ),
                            "roles": role_reports,
                            "automatic_assignment": False,
                            "automatic_approval": False,
                            "automatic_loading": False,
                        }

                    result = coordinator.create_business(
                        blueprint=blueprint,
                        workflow_id=workflow_id,
                        objective=objective,
                        stages=stages,
                        stage_specs=stage_specs,
                        request_payload=request_payload,
                    )
                    output = {
                        "status": "created",
                        "team_id": result["team_id"],
                        "workflow": result["workflow"],
                    }
                    if skill_recommendations is not None:
                        output["skill_recommendations"] = skill_recommendations

                    print(json.dumps(output, indent=2))
                    return 0

                if args.workflow_command == "status":
                    progress = coordinator.get_progress(args.workflow_id)
                    if progress is None:
                        print(json.dumps({
                            "status": "unknown_workflow",
                            "workflow_id": args.workflow_id,
                        }, indent=2))
                        return 1

                    print(json.dumps(progress, indent=2))
                    return 0

                _register_workflow_handlers(master, args.workflow_id)
                result = coordinator.execute_workflow(args.workflow_id)
                print(json.dumps(result, indent=2))
                return 0 if result.get("status") == "workflow_completed" else 1

            if command == "status":
                print(json.dumps(master.status(), indent=2))
                return 0

            if command == "tasks":
                print(json.dumps(
                    [_task_output(task) for task in master.task_engine.all()],
                    indent=2,
                ))
                return 0

            if command == "create":
                master.registry.get(args.team)
                task = Task(
                    task_id=uuid.uuid4().hex,
                    title=args.title,
                    description=args.description,
                    required_capabilities=(f"team:{args.team}",),
                    max_retries=args.max_retries,
                )
                master.task_engine.create(task)
                print(json.dumps(_task_output(task), indent=2))
                return 0

            if command == "assign":
                task = master.task_engine.assign(args.task_id, args.agent_id)
                print(json.dumps(_task_output(task), indent=2))
                return 0

            if command == "start":
                task = master.task_engine.start(args.task_id)
                print(json.dumps(_task_output(task), indent=2))
                return 0

            if command == "run":
                _restore_youtube_recovery_handler(master)
                _register_task_workflow_handler(master, args.task_id)
                runner = WorkerRunner(
                    store=master.store,
                    handlers=master.handler_registry.handlers,
                    agent_handlers=master.handler_registry.agent_handlers,
                )
                outcome = runner.run_task(args.task_id)

                output = {
                    "status": outcome.status.value,
                    "task": (
                        _task_output(outcome.task)
                        if outcome.task is not None
                        else None
                    ),
                    "error": outcome.error,
                }
                print(json.dumps(output, indent=2))
                return 0 if outcome.status.value == "completed" else 1

        parser.error("Unknown command")

    except (
        ConfigurationError,
        OSError,
        ValueError,
        RuntimeError,
        KeyError,
        TypeError,
    ) as exc:
        print(f"ERROR: {exc}")
        return 2

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

