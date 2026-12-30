"""Validate or reconcile an already completed legacy YouTube research stage.

The default is read-only. Applying creates a consistent SQLite backup first.
No research, publishing, spending or external calls are performed.
"""
import argparse
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from teams.youtube_content import validate_research_result

ROOT = Path(__file__).resolve().parent
DB = ROOT / "state" / "tasks.db"


def inspect(connection, workflow_id):
    row = connection.execute(
        "SELECT team_id,stages_json,stage_progress_json,stage_task_ids_json,stage_specs_json,request_payload_json "
        "FROM business_workflows WHERE workflow_id=?", (workflow_id,)).fetchone()
    if not row:
        raise ValueError("Workflow not found.")
    team, stages, progress, mappings, specs, request = row
    stages, progress, mappings, specs, request = map(json.loads, (stages, progress, mappings, specs, request))
    if team != "youtube_content" or stages != ["research_brief"] or request.get("workflow") != "youtube_content":
        raise ValueError("Only a single-stage YouTube research workflow can be reconciled.")
    if progress.get("research_brief") not in ("running", "completed"):
        raise ValueError("Research stage is not running or completed.")
    task_id = mappings.get("research_brief")
    task = connection.execute(
        "SELECT status,assigned_agent,required_capabilities,description,result FROM tasks WHERE task_id=?",
        (task_id,)).fetchone()
    if not task or task[0] != "completed" or json.loads(task[2]) != ["team:youtube_content"]:
        raise ValueError("The bound research task is not completed.")
    topic = request.get("topic")
    description = json.loads(task[3])
    if not isinstance(description, dict) or description.get("topic") != topic or description.get("workflow") != "youtube_content":
        raise ValueError("The original task request does not match the workflow.")
    checkpoint = connection.execute(
        "SELECT payload FROM task_checkpoints WHERE task_id=? ORDER BY checkpoint_number DESC LIMIT 1",
        (task_id,)).fetchone()
    payload = json.loads(checkpoint[0]) if checkpoint else {}
    if (payload.get("task_id") != task_id or payload.get("workflow") != "youtube_content"
            or type(payload.get("schema_version")) is not int or payload["schema_version"] != 1
            or "research_brief" not in payload.get("completed_stages", [])):
        raise ValueError("Research checkpoint identity is invalid.")
    evidence = validate_research_result(payload.get("research_result"), topic)
    result = json.loads(task[4])
    if isinstance(result, dict) and result.get("status") == "plan_created":
        if result.get("workflow") != "youtube_content" or result.get("topic") != topic:
            raise ValueError("Research result identity is invalid.")
        result = result.get("research_brief")
    if validate_research_result(result, topic) != evidence:
        raise ValueError("Research result and checkpoint do not agree.")
    spec = specs.get("research_brief", {})
    if spec.get("required_capabilities") != ["team:youtube_content"] or not spec.get("role_id"):
        raise ValueError("Research specification is invalid.")
    return task_id, task[1], spec["role_id"], progress["research_brief"], topic


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("workflow_id")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    with sqlite3.connect(DB.as_uri() + "?mode=ro", uri=True) as connection:
        task_id, agent_id, role_id, status, topic = inspect(connection, args.workflow_id)
        if not args.apply or status == "completed":
            print(json.dumps({"status": "already_completed" if status == "completed" else "validated_read_only",
                              "workflow_id": args.workflow_id, "task_id": task_id}))
            return
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        backup = DB.with_name("tasks.before-youtube-reconcile-" + stamp + ".db")
        with backup.open("xb"):
            pass
        with sqlite3.connect(backup) as destination:
            connection.backup(destination)
    from orchestration.task_store import TaskStore
    from master.business_coordinator import BusinessCoordinator
    store = TaskStore(DB)
    try:
        blueprint = store.get_team_blueprint("youtube_content")
        roles = [role for role in blueprint.roles if role.role_id == role_id]
        agents = [agent for agent in store.all_agent_definitions() if agent.agent_id == agent_id]
        if (len(roles) != 1 or blueprint.agent_id_for(roles[0]) != agent_id
                or len(agents) != 1 or not agents[0].enabled or agents[0].team != "youtube_content"
                or "team:youtube_content" not in agents[0].capabilities):
            raise ValueError("Research specialist identity is invalid.")
        coordinator = BusinessCoordinator(SimpleNamespace(store=store))
        coordinator.complete_stage_from_task(args.workflow_id, "research_brief", task_id, agent_id)
        print(json.dumps({"status": "reconciled", "workflow_id": args.workflow_id, "backup": str(backup)}))
    finally:
        store.close()


if __name__ == "__main__":
    main()
