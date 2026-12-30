from __future__ import annotations

import hashlib
import json
import math
import sqlite3
import threading
import time
import uuid
from dataclasses import asdict
from pathlib import Path
from typing import Any

from agents.registry import AgentDefinition


class Task:
    """Minimal task record persisted by TaskStore."""

    def __init__(
        self,
        task_id: str,
        title: str,
        description: str,
        required_capabilities: tuple[str, ...] = (),
        max_retries: int = 0,
        status: str = "pending",
        assigned_agent: str | None = None,
        attempts: int = 0,
        result: str | None = None,
        last_error: str | None = None,
        lease_owner: str | None = None,
        lease_generation: int = 0,
        lease_expires_at: float | None = None,
        created_at: float | None = None,
        updated_at: float | None = None,
    ):
        self.task_id = task_id
        self.title = title
        self.description = description
        self.required_capabilities = tuple(required_capabilities)
        self.max_retries = int(max_retries)
        self.status = status
        self.assigned_agent = assigned_agent
        self.attempts = int(attempts)
        self.result = result
        self.last_error = last_error
        self.lease_owner = lease_owner
        self.lease_generation = int(lease_generation)
        self.lease_expires_at = lease_expires_at
        self.created_at = created_at if created_at is not None else time.time()
        self.updated_at = updated_at if updated_at is not None else time.time()


class TaskStore:
    """SQLite-backed persistence for tasks, checkpoints, and workflow state."""

    def __init__(self, database_path: str | Path):
        self.database_path = Path(database_path)
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self._connection = sqlite3.connect(str(self.database_path))
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA foreign_keys = ON")
        self._connection.execute("PRAGMA busy_timeout = 5000")
        self._lock = threading.RLock()
        self._initialize()
        self._initialize_business_workflows()
        self._initialize_automation_schedules()

    def _initialize(self):
        with self._lock:
            self._connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS tasks (
                    task_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    description TEXT NOT NULL,
                    required_capabilities TEXT NOT NULL DEFAULT '[]',
                    max_retries INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'pending',
                    assigned_agent TEXT,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    result TEXT,
                    last_error TEXT,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    lease_owner TEXT,
                    lease_generation INTEGER NOT NULL DEFAULT 0,
                    lease_expires_at REAL
                );
                CREATE TABLE IF NOT EXISTS task_checkpoints (
                    task_id TEXT NOT NULL,
                    checkpoint_number INTEGER NOT NULL,
                    payload TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    PRIMARY KEY (task_id, checkpoint_number),
                    FOREIGN KEY (task_id) REFERENCES tasks(task_id)
                );
                CREATE TABLE IF NOT EXISTS teams (
                    team_id TEXT PRIMARY KEY,
                    display_name TEXT NOT NULL,
                    industry TEXT,
                    description TEXT,
                    created_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS team_agents (
                    agent_id TEXT PRIMARY KEY,
                    team_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    capabilities TEXT NOT NULL DEFAULT '[]',
                    enabled INTEGER NOT NULL DEFAULT 1,
                    concurrency INTEGER NOT NULL DEFAULT 1,
                    FOREIGN KEY (team_id) REFERENCES teams(team_id)
                );
                CREATE TABLE IF NOT EXISTS team_blueprints (
                    team_id TEXT PRIMARY KEY,
                    blueprint_json TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    FOREIGN KEY (team_id) REFERENCES teams(team_id)
                );
                CREATE TABLE IF NOT EXISTS action_approvals (
                    approval_id TEXT PRIMARY KEY,
                    task_id TEXT NOT NULL,
                    action_type TEXT NOT NULL,
                    target TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    payload_hash TEXT NOT NULL,
                    expires_at REAL NOT NULL,
                    consumed INTEGER NOT NULL DEFAULT 0,
                    FOREIGN KEY (task_id) REFERENCES tasks(task_id)
                );
                CREATE TABLE IF NOT EXISTS action_approval_events (
                    event_id TEXT PRIMARY KEY,
                    approval_id TEXT NOT NULL,
                    action_type TEXT NOT NULL,
                    target TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    consumed_at REAL NOT NULL,
                    FOREIGN KEY (approval_id) REFERENCES action_approvals(approval_id)
                );
                CREATE TABLE IF NOT EXISTS skill_approvals (
                    source_kind TEXT NOT NULL,
                    source_uri TEXT NOT NULL,
                    version TEXT NOT NULL,
                    status TEXT NOT NULL,
                    approved_at REAL,
                    PRIMARY KEY (source_kind, source_uri, version)
                );
                CREATE TABLE IF NOT EXISTS skill_approval_events (
                    event_id TEXT PRIMARY KEY,
                    source_kind TEXT NOT NULL,
                    source_uri TEXT NOT NULL,
                    version TEXT NOT NULL,
                    status TEXT NOT NULL,
                    recorded_at REAL NOT NULL
                );
                """
            )
            self._migrate_tasks_table()
            self._connection.commit()

    def _migrate_tasks_table(self):
        columns = {row["name"] for row in self._connection.execute("PRAGMA table_info(tasks)")}
        if "lease_owner" not in columns:
            self._connection.execute("ALTER TABLE tasks ADD COLUMN lease_owner TEXT")
        if "lease_generation" not in columns:
            self._connection.execute(
                "ALTER TABLE tasks ADD COLUMN lease_generation INTEGER NOT NULL DEFAULT 0"
            )
        if "lease_expires_at" not in columns:
            self._connection.execute("ALTER TABLE tasks ADD COLUMN lease_expires_at REAL")

    def _initialize_business_workflows(self):
        with self._lock:
            self._connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS business_workflows (
                    workflow_id TEXT PRIMARY KEY,
                    team_id TEXT NOT NULL,
                    objective TEXT NOT NULL,
                    stages_json TEXT NOT NULL DEFAULT '[]',
                    status TEXT NOT NULL DEFAULT 'planned',
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    stage_progress_json TEXT NOT NULL DEFAULT '{}',
                    stage_task_ids_json TEXT NOT NULL DEFAULT '{}',
                    stage_specs_json TEXT NOT NULL DEFAULT '{}',
                    request_payload_json TEXT NOT NULL DEFAULT '{}',
                    FOREIGN KEY (team_id) REFERENCES teams(team_id)
                );
                """
            )
            self._migrate_business_workflows_table()
            self._connection.commit()

    def _migrate_business_workflows_table(self):
        columns = {row["name"] for row in self._connection.execute("PRAGMA table_info(business_workflows)")}
        migrations = {
            "stage_progress_json": "TEXT NOT NULL DEFAULT '{}'",
            "stage_task_ids_json": "TEXT NOT NULL DEFAULT '{}'",
            "stage_specs_json": "TEXT NOT NULL DEFAULT '{}'",
            "request_payload_json": "TEXT NOT NULL DEFAULT '{}'",
        }
        for col, coltype in migrations.items():
            if col not in columns:
                self._connection.execute(
                    f"ALTER TABLE business_workflows ADD COLUMN {col} {coltype}"
                )

    def _initialize_automation_schedules(self):
        with self._lock:
            self._connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS automation_schedules (
                    schedule_id TEXT PRIMARY KEY,
                    task_template_json TEXT NOT NULL,
                    cron_expression TEXT NOT NULL,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    next_run_at REAL,
                    created_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS automation_schedule_runs (
                    run_id TEXT PRIMARY KEY,
                    schedule_id TEXT NOT NULL,
                    task_id TEXT,
                    status TEXT NOT NULL,
                    started_at REAL,
                    finished_at REAL,
                    error TEXT,
                    FOREIGN KEY (schedule_id) REFERENCES automation_schedules(schedule_id),
                    FOREIGN KEY (task_id) REFERENCES tasks(task_id)
                );
                """
            )
            self._connection.commit()

    def close(self):
        with self._lock:
            self._connection.close()

    # --- Teams ---

    def all_teams(self):
        with self._lock:
            rows = self._connection.execute(
                "SELECT team_id, display_name, industry, description FROM teams"
            ).fetchall()
            return [dict(row) for row in rows]

    def get_team(self, team_id: str):
        with self._lock:
            row = self._connection.execute(
                "SELECT team_id, display_name, industry, description FROM teams WHERE team_id = ?",
                (team_id,),
            ).fetchone()
            if row is None:
                return None
            return dict(row)

    def save_team(self, team_id: str, display_name: str, industry: str, description: str):
        now = time.time()
        with self._lock:
            self._connection.execute(
                "INSERT INTO teams (team_id, display_name, industry, description, created_at) VALUES (?, ?, ?, ?, ?)",
                (team_id, display_name, industry, description, now),
            )
            self._connection.commit()

    def all_agent_definitions(self):
        with self._lock:
            rows = self._connection.execute(
                "SELECT agent_id, team_id, name, capabilities, enabled, concurrency FROM team_agents"
            ).fetchall()
            agents = []
            for row in rows:
                agents.append(
                    AgentDefinition(
                        agent_id=row["agent_id"],
                        name=row["name"],
                        team=row["team_id"],
                        capabilities=tuple(json.loads(row["capabilities"])),
                    )
                )
            return agents

    def save_agent_definition(self, agent) -> None:
        now = time.time()
        with self._lock:
            self._connection.execute(
                "INSERT INTO team_agents (agent_id, team_id, name, capabilities, enabled, concurrency) VALUES (?, ?, ?, ?, ?, ?)",
                (
                    agent.agent_id,
                    getattr(agent, "team", None),
                    agent.name,
                    json.dumps(list(getattr(agent, "capabilities", []))),
                    1,
                    1,
                ),
            )
            self._connection.commit()

    def get_team_blueprint(self, team_id):
        with self._lock:
            row = self._connection.execute(
                "SELECT blueprint_json FROM team_blueprints WHERE team_id = ?",
                (team_id,),
            ).fetchone()
            if row is None:
                return None
            return json.loads(row["blueprint_json"])

    def create_team_with_agent(self, team_id, display_name, industry, description, agent):
        now = time.time()
        with self._lock:
            self._connection.execute(
                "INSERT INTO teams (team_id, display_name, industry, description, created_at) VALUES (?, ?, ?, ?, ?)",
                (team_id, display_name, industry, description, now),
            )
            self._connection.execute(
                "INSERT INTO team_agents (agent_id, team_id, name, capabilities, enabled, concurrency) VALUES (?, ?, ?, ?, ?, ?)",
                (
                    agent.agent_id,
                    team_id,
                    agent.name,
                    json.dumps(list(agent.capabilities)),
                    1,
                    1,
                ),
            )
            self._connection.commit()

    def create_team_from_blueprint(self, blueprint):
        now = time.time()
        with self._lock:
            self._connection.execute(
                "INSERT INTO teams (team_id, display_name, industry, description, created_at) VALUES (?, ?, ?, ?, ?)",
                (
                    blueprint.team_id,
                    getattr(blueprint, "display_name", blueprint.team_id),
                    getattr(blueprint, "industry", None),
                    getattr(blueprint, "description", ""),
                    now,
                ),
            )
            for agent in blueprint.to_agent_definitions():
                self._connection.execute(
                    "INSERT INTO team_agents (agent_id, team_id, name, capabilities, enabled, concurrency) VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        agent.agent_id,
                        blueprint.team_id,
                        agent.name,
                        json.dumps(list(agent.capabilities)),
                        1,
                        1,
                    ),
                )
            self._connection.execute(
                "INSERT INTO team_blueprints (team_id, blueprint_json, created_at) VALUES (?, ?, ?)",
                (blueprint.team_id, json.dumps(getattr(blueprint, "__dict__", {})), now),
            )
            self._connection.commit()

    # --- Tasks ---

    def save(self, task):
        now = time.time()
        with self._lock:
            self._connection.execute(
                """
                INSERT INTO tasks (task_id, title, description, required_capabilities, max_retries, status,
                                   assigned_agent, attempts, result, last_error, created_at, updated_at,
                                   lease_owner, lease_generation, lease_expires_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(task_id) DO UPDATE SET
                    title=excluded.title,
                    description=excluded.description,
                    required_capabilities=excluded.required_capabilities,
                    max_retries=excluded.max_retries,
                    status=excluded.status,
                    assigned_agent=excluded.assigned_agent,
                    attempts=excluded.attempts,
                    result=excluded.result,
                    last_error=excluded.last_error,
                    updated_at=excluded.updated_at,
                    lease_owner=excluded.lease_owner,
                    lease_generation=excluded.lease_generation,
                    lease_expires_at=excluded.lease_expires_at
                """,
                (
                    task.task_id,
                    task.title,
                    task.description,
                    json.dumps(list(task.required_capabilities)),
                    task.max_retries,
                    task.status,
                    task.assigned_agent,
                    task.attempts,
                    task.result,
                    task.last_error,
                    task.created_at,
                    now,
                    task.lease_owner,
                    task.lease_generation,
                    task.lease_expires_at,
                ),
            )
            self._connection.commit()

    def get(self, task_id):
        with self._lock:
            row = self._connection.execute(
                "SELECT * FROM tasks WHERE task_id = ?", (task_id,)
            ).fetchone()
            if row is None:
                raise KeyError(f"Task not found: {task_id}")
            return self._row_to_task(row)

    def all(self):
        with self._lock:
            rows = self._connection.execute("SELECT * FROM tasks ORDER BY task_id").fetchall()
            return [self._row_to_task(row) for row in rows]

    def _row_to_task(self, row):
        return Task(
            task_id=row["task_id"],
            title=row["title"],
            description=row["description"],
            required_capabilities=tuple(json.loads(row["required_capabilities"] or "[]")),
            max_retries=row["max_retries"],
            status=row["status"],
            assigned_agent=row["assigned_agent"],
            attempts=row["attempts"],
            result=row["result"],
            last_error=row["last_error"],
            lease_owner=row["lease_owner"],
            lease_generation=row["lease_generation"],
            lease_expires_at=row["lease_expires_at"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def claim_assigned_task(self, task_id, lease_owner, lease_seconds):
        now = time.time()
        expires_at = now + lease_seconds
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                row = self._connection.execute(
                    "SELECT * FROM tasks WHERE task_id = ? AND status = 'ASSIGNED'",
                    (task_id,),
                ).fetchone()
                if row is None:
                    self._connection.rollback()
                    return None
                self._connection.execute(
                    """
                    UPDATE tasks
                    SET status = 'RUNNING',
                        assigned_agent = ?,
                        attempts = attempts + 1,
                        lease_owner = ?,
                        lease_generation = lease_generation + 1,
                        lease_expires_at = ?,
                        updated_at = ?
                    WHERE task_id = ? AND status = 'ASSIGNED'
                    """,
                    (lease_owner, lease_owner, expires_at, now, task_id),
                )
                if self._connection.total_changes == 0:
                    self._connection.rollback()
                    return None
                self._connection.commit()
                row = self._connection.execute(
                    "SELECT * FROM tasks WHERE task_id = ?", (task_id,)
                ).fetchone()
                return self._row_to_task(row)
            except Exception:
                self._connection.rollback()
                raise

    def renew_lease(self, task_id, lease_owner, lease_generation, lease_seconds):
        now = time.time()
        expires_at = now + lease_seconds
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                self._connection.execute(
                    """
                    UPDATE tasks
                    SET lease_expires_at = ?, updated_at = ?
                    WHERE task_id = ? AND status = 'RUNNING'
                      AND lease_owner = ? AND lease_generation = ?
                    """,
                    (expires_at, now, task_id, lease_owner, lease_generation),
                )
                if self._connection.total_changes == 0:
                    self._connection.rollback()
                    return None
                self._connection.commit()
                return expires_at
            except Exception:
                self._connection.rollback()
                raise

    def complete_task_for_lease(self, task_id, result, worker_id, lease_generation):
        now = time.time()
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                self._connection.execute(
                    """
                    UPDATE tasks
                    SET status = 'COMPLETED',
                        result = ?,
                        assigned_agent = ?,
                        lease_owner = NULL,
                        lease_generation = lease_generation + 1,
                        lease_expires_at = NULL,
                        updated_at = ?
                    WHERE task_id = ? AND status = 'RUNNING'
                      AND lease_owner = ? AND lease_generation = ?
                    """,
                    (result, worker_id, task_id, worker_id, lease_generation, now),
                )
                if self._connection.total_changes == 0:
                    self._connection.rollback()
                    return None
                self._connection.commit()
                row = self._connection.execute(
                    "SELECT * FROM tasks WHERE task_id = ?", (task_id,)
                ).fetchone()
                return self._row_to_task(row)
            except Exception:
                self._connection.rollback()
                raise

    def fail_task_for_lease(self, task_id, error, worker_id, lease_generation):
        now = time.time()
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                row = self._connection.execute(
                    "SELECT attempts, max_retries FROM tasks WHERE task_id = ?",
                    (task_id,),
                ).fetchone()
                if row is None:
                    self._connection.rollback()
                    return None
                attempts = row["attempts"]
                max_retries = row["max_retries"]
                new_status = "PENDING" if attempts <= max_retries else "FAILED"
                self._connection.execute(
                    """
                    UPDATE tasks
                    SET status = ?,
                        last_error = ?,
                        assigned_agent = NULL,
                        lease_owner = NULL,
                        lease_generation = lease_generation + 1,
                        lease_expires_at = NULL,
                        updated_at = ?
                    WHERE task_id = ? AND status = 'RUNNING'
                      AND lease_owner = ? AND lease_generation = ?
                    """,
                    (new_status, error, task_id, worker_id, lease_generation, now),
                )
                if self._connection.total_changes == 0:
                    self._connection.rollback()
                    return None
                self._connection.commit()
                row = self._connection.execute(
                    "SELECT * FROM tasks WHERE task_id = ?", (task_id,)
                ).fetchone()
                return self._row_to_task(row)
            except Exception:
                self._connection.rollback()
                raise

    def recover_expired_leases(self, now):
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                rows = self._connection.execute(
                    "SELECT task_id, attempts, max_retries FROM tasks WHERE status = 'RUNNING' AND lease_expires_at IS NOT NULL AND lease_expires_at < ?",
                    (now,),
                ).fetchall()
                for row in rows:
                    task_id = row["task_id"]
                    attempts = row["attempts"]
                    max_retries = row["max_retries"]
                    new_status = "PENDING" if attempts <= max_retries else "FAILED"
                    self._connection.execute(
                        """
                        UPDATE tasks
                        SET status = ?,
                            assigned_agent = NULL,
                            lease_owner = NULL,
                            lease_generation = lease_generation + 1,
                            lease_expires_at = NULL,
                            updated_at = ?
                        WHERE task_id = ?
                        """,
                        (new_status, now, task_id),
                    )
                self._connection.commit()
                return [row["task_id"] for row in rows]
            except Exception:
                self._connection.rollback()
                raise

    # --- Checkpoints ---

    def save_checkpoint_for_lease(self, task_id, payload, lease_owner, lease_generation):
        now = time.time()
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                row = self._connection.execute(
                    "SELECT status, lease_owner, lease_generation FROM tasks WHERE task_id = ?",
                    (task_id,),
                ).fetchone()
                if (
                    row is None
                    or row["status"] != "RUNNING"
                    or row["lease_owner"] != lease_owner
                    or row["lease_generation"] != lease_generation
                ):
                    self._connection.rollback()
                    return None
                number_row = self._connection.execute(
                    "SELECT COALESCE(MAX(checkpoint_number), 0) + 1 AS next_number FROM task_checkpoints WHERE task_id = ?",
                    (task_id,),
                ).fetchone()
                next_number = number_row["next_number"]
                self._connection.execute(
                    "INSERT INTO task_checkpoints (task_id, checkpoint_number, payload, created_at) VALUES (?, ?, ?, ?)",
                    (
                        task_id,
                        next_number,
                        json.dumps(payload, ensure_ascii=False, allow_nan=False),
                        now,
                    ),
                )
                self._connection.commit()
                return {
                    "task_id": task_id,
                    "checkpoint_number": next_number,
                    "payload": payload,
                    "created_at": now,
                }
            except Exception:
                self._connection.rollback()
                raise

    def save_checkpoint(self, task_id, payload):
        now = time.time()
        with self._lock:
            number_row = self._connection.execute(
                "SELECT COALESCE(MAX(checkpoint_number), 0) + 1 AS next_number FROM task_checkpoints WHERE task_id = ?",
                (task_id,),
            ).fetchone()
            next_number = number_row["next_number"]
            self._connection.execute(
                "INSERT INTO task_checkpoints (task_id, checkpoint_number, payload, created_at) VALUES (?, ?, ?, ?)",
                (
                    task_id,
                    next_number,
                    json.dumps(payload, ensure_ascii=False, allow_nan=False),
                    now,
                ),
            )
            self._connection.commit()
            return {
                "task_id": task_id,
                "checkpoint_number": next_number,
                "payload": payload,
                "created_at": now,
            }

    def get_latest_checkpoint(self, task_id):
        with self._lock:
            row = self._connection.execute(
                "SELECT * FROM task_checkpoints WHERE task_id = ? ORDER BY checkpoint_number DESC LIMIT 1",
                (task_id,),
            ).fetchone()
            if row is None:
                return None
            return {
                "task_id": row["task_id"],
                "checkpoint_number": row["checkpoint_number"],
                "payload": json.loads(row["payload"]),
                "created_at": row["created_at"],
            }

    # --- Business workflows ---

    def create_business_workflow(self, workflow_id, team_id, objective, stages, stage_specs, request_payload):
        now = time.time()
        with self._lock:
            self._connection.execute(
                "INSERT INTO teams (team_id, display_name, industry, description, created_at) VALUES (?, ?, ?, ?, ?)",
                (team_id, team_id, None, "", now),
            )
            self._connection.execute(
                """
                INSERT INTO business_workflows
                (workflow_id, team_id, objective, stages_json, status, created_at, updated_at,
                 stage_progress_json, stage_task_ids_json, stage_specs_json, request_payload_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    workflow_id,
                    team_id,
                    objective,
                    json.dumps(stages),
                    "planned",
                    now,
                    now,
                    json.dumps({stage: "pending" for stage in stages}),
                    json.dumps({}),
                    json.dumps(stage_specs or {}),
                    json.dumps(request_payload or {}),
                ),
            )
            self._connection.commit()
            return self.get_business_workflow(workflow_id)

    def create_business_with_blueprint(self, blueprint, workflow_id, objective, stages, stage_specs=None, request_payload=None):
        now = time.time()
        with self._lock:
            self._connection.execute(
                "INSERT INTO teams (team_id, display_name, industry, description, created_at) VALUES (?, ?, ?, ?, ?)",
                (
                    blueprint.team_id,
                    getattr(blueprint, "display_name", blueprint.team_id),
                    getattr(blueprint, "industry", None),
                    getattr(blueprint, "description", ""),
                    now,
                ),
            )
            for agent in blueprint.to_agent_definitions():
                self._connection.execute(
                    "INSERT INTO team_agents (agent_id, team_id, name, capabilities, enabled, concurrency) VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        agent.agent_id,
                        blueprint.team_id,
                        agent.name,
                        json.dumps(list(agent.capabilities)),
                        1,
                        1,
                    ),
                )
            self._connection.execute(
                "INSERT INTO team_blueprints (team_id, blueprint_json, created_at) VALUES (?, ?, ?)",
                (blueprint.team_id, json.dumps(getattr(blueprint, "__dict__", {})), now),
            )
            self._connection.execute(
                """
                INSERT INTO business_workflows
                (workflow_id, team_id, objective, stages_json, status, created_at, updated_at,
                 stage_progress_json, stage_task_ids_json, stage_specs_json, request_payload_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    workflow_id,
                    blueprint.team_id,
                    objective,
                    json.dumps(stages),
                    "planned",
                    now,
                    now,
                    json.dumps({stage: "pending" for stage in stages}),
                    json.dumps({}),
                    json.dumps(stage_specs or {}),
                    json.dumps(request_payload or {}),
                ),
            )
            self._connection.commit()
            return self.get_business_workflow(workflow_id)

    def get_business_workflow(self, workflow_id):
        with self._lock:
            row = self._connection.execute(
                "SELECT * FROM business_workflows WHERE workflow_id = ?", (workflow_id,)
            ).fetchone()
            if row is None:
                return None
            return {
                "workflow_id": row["workflow_id"],
                "team_id": row["team_id"],
                "objective": row["objective"],
                "stages": json.loads(row["stages_json"]),
                "status": row["status"],
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
                "stage_progress": json.loads(row["stage_progress_json"]),
                "stage_task_ids": json.loads(row["stage_task_ids_json"]),
                "stage_specs": json.loads(row["stage_specs_json"]),
                "request_payload": json.loads(row["request_payload_json"]),
            }

    def update_business_workflow_stage(self, workflow_id, stage, new_status):
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                workflow = self.get_business_workflow(workflow_id)
                if workflow is None:
                    self._connection.rollback()
                    return None
                progress = dict(workflow["stage_progress"])
                if stage not in progress:
                    self._connection.rollback()
                    return None
                progress[stage] = new_status
                statuses = set(progress.values())
                if all(s == "completed" for s in statuses):
                    workflow_status = "completed"
                elif any(s == "failed" for s in statuses):
                    workflow_status = "failed"
                elif any(s in ("running", "pending") for s in statuses):
                    workflow_status = "running"
                else:
                    workflow_status = "planned"
                now = time.time()
                self._connection.execute(
                    """
                    UPDATE business_workflows
                    SET stage_progress_json = ?, status = ?, updated_at = ?
                    WHERE workflow_id = ?
                    """,
                    (json.dumps(progress), workflow_status, now, workflow_id),
                )
                self._connection.commit()
                return self.get_business_workflow(workflow_id)
            except Exception:
                self._connection.rollback()
                raise

    def complete_business_workflow_stage_from_task(self, workflow_id, stage, task_id, expected_agent_id):
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                workflow = self.get_business_workflow(workflow_id)
                if workflow is None:
                    self._connection.rollback()
                    return None
                task_ids = dict(workflow["stage_task_ids"])
                if task_ids.get(stage) != task_id:
                    self._connection.rollback()
                    return None
                row = self._connection.execute(
                    "SELECT * FROM tasks WHERE task_id = ?", (task_id,)
                ).fetchone()
                if row is None:
                    self._connection.rollback()
                    return None
                task = self._row_to_task(row)
                if (
                    task.status != "COMPLETED"
                    or task.assigned_agent != expected_agent_id
                    or not task.result
                ):
                    self._connection.rollback()
                    return None
                progress = dict(workflow["stage_progress"])
                progress[stage] = "completed"
                statuses = set(progress.values())
                if all(s == "completed" for s in statuses):
                    workflow_status = "completed"
                elif any(s == "failed" for s in statuses):
                    workflow_status = "failed"
                else:
                    workflow_status = "running"
                now = time.time()
                self._connection.execute(
                    """
                    UPDATE business_workflows
                    SET stage_progress_json = ?, status = ?, updated_at = ?
                    WHERE workflow_id = ?
                    """,
                    (json.dumps(progress), workflow_status, now, workflow_id),
                )
                self._connection.commit()
                return self.get_business_workflow(workflow_id)
            except Exception:
                self._connection.rollback()
                raise

    def bind_business_workflow_stage_task(self, workflow_id, stage, task_id):
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                workflow = self.get_business_workflow(workflow_id)
                if workflow is None:
                    self._connection.rollback()
                    return None
                task_ids = dict(workflow["stage_task_ids"])
                task_ids[stage] = task_id
                progress = dict(workflow["stage_progress"])
                progress[stage] = "running"
                now = time.time()
                self._connection.execute(
                    """
                    UPDATE business_workflows
                    SET stage_task_ids_json = ?, stage_progress_json = ?, updated_at = ?
                    WHERE workflow_id = ?
                    """,
                    (json.dumps(task_ids), json.dumps(progress), now, workflow_id),
                )
                self._connection.commit()
                return self.get_business_workflow(workflow_id)
            except Exception:
                self._connection.rollback()
                raise

    def find_business_workflow_stage_for_task(self, task_id):
        with self._lock:
            rows = self._connection.execute(
                "SELECT workflow_id, stage_task_ids_json FROM business_workflows"
            ).fetchall()
            for row in rows:
                task_ids = json.loads(row["stage_task_ids_json"])
                for stage, tid in task_ids.items():
                    if tid == task_id:
                        return {"workflow_id": row["workflow_id"], "stage": stage}
            return None

    # --- Action approvals ---

    def consume_action_approval_for_lease(
        self, approval_id, task_id, action_type, target, payload, lease_owner, lease_generation
    ):
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                row = self._connection.execute(
                    "SELECT * FROM action_approvals WHERE approval_id = ? AND consumed = 0 AND expires_at > ?",
                    (approval_id, time.time()),
                ).fetchone()
                if row is None:
                    self._connection.rollback()
                    return None
                if (
                    row["task_id"] != task_id
                    or row["action_type"] != action_type
                    or row["target"] != target
                    or row["payload_hash"] != _hash_payload(payload)
                ):
                    self._connection.rollback()
                    return None
                self._connection.execute(
                    "UPDATE action_approvals SET consumed = 1 WHERE approval_id = ?",
                    (approval_id,),
                )
                self._connection.execute(
                    "INSERT INTO action_approval_events (event_id, approval_id, action_type, target, payload, consumed_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        f"evt-{approval_id}",
                        approval_id,
                        action_type,
                        target,
                        json.dumps(payload, ensure_ascii=False),
                        time.time(),
                    ),
                )
                self._connection.commit()
                return {"approval_id": approval_id, "consumed": True}
            except Exception:
                self._connection.rollback()
                raise

    # --- Automation schedules ---

    def create_automation_schedule(self, definition, next_run_at):
        now = time.time()
        with self._lock:
            self._connection.execute(
                """
                INSERT INTO automation_schedules
                (schedule_id, task_template_json, cron_expression, enabled, next_run_at, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    definition.schedule_id,
                    json.dumps({
                        "title": definition.title,
                        "description": definition.description,
                        "agent_id": definition.agent_id,
                        "required_capabilities": list(definition.required_capabilities),
                        "recurrence_kind": definition.recurrence_kind,
                        "interval_seconds": definition.interval_seconds,
                        "timezone_name": definition.timezone_name,
                        "max_retries": definition.max_retries,
                    }),
                    str(definition.interval_seconds),
                    1,
                    next_run_at,
                    now,
                ),
            )
            self._connection.commit()
            return {
                "schedule_id": definition.schedule_id,
                "next_run_at": next_run_at,
            }

    def list_automation_schedules(self):
        with self._lock:
            rows = self._connection.execute(
                "SELECT schedule_id, task_template_json, cron_expression, enabled, next_run_at, created_at FROM automation_schedules"
            ).fetchall()
            return [dict(row) for row in rows]

    def set_automation_schedule_status(self, schedule_id, status):
        enabled = 1 if status == "active" else 0
        with self._lock:
            cursor = self._connection.execute(
                "UPDATE automation_schedules SET enabled = ? WHERE schedule_id = ?",
                (enabled, schedule_id),
            )
            self._connection.commit()
            return cursor.rowcount > 0

    # --- Research result persistence (reuses existing tasks table) ---

    def _save_research_result(self, agent_id: str, result_type: str, result, task_id: str | None = None) -> None:
        now = time.time()
        payload = json.dumps(asdict(result), ensure_ascii=False, default=str)
        with self._lock:
            if task_id is not None:
                # Reuse the existing tasks.result column instead of creating a new table.
                row = self._connection.execute(
                    "SELECT task_id FROM tasks WHERE task_id = ?", (task_id,)
                ).fetchone()
                if row is not None:
                    self._connection.execute(
                        "UPDATE tasks SET result = ?, updated_at = ? WHERE task_id = ?",
                        (payload, now, task_id),
                    )
                    self._connection.commit()
                    return
            # No existing task to attach to; persistence is best-effort and skipped
            # rather than creating a new table or orphaned task record.
            self._connection.commit()

    def save_research_result(self, agent_id: str, result, task_id: str | None = None) -> None:
        self._save_research_result(agent_id, "NicheResearchResult", result, task_id)

    def save_discovery_result(self, agent_id: str, result, task_id: str | None = None) -> None:
        self._save_research_result(agent_id, "NicheDiscoveryResult", result, task_id)

    def save_sub_niche_result(self, agent_id: str, result, task_id: str | None = None) -> None:
        self._save_research_result(agent_id, "SubNicheIdentificationResult", result, task_id)

    def save_audience_demand_result(self, agent_id: str, result, task_id: str | None = None) -> None:
        self._save_research_result(agent_id, "AudienceDemandIntentResult", result, task_id)

    def save_audience_suitability_result(self, agent_id: str, result, task_id: str | None = None) -> None:
        self._save_research_result(agent_id, "AudienceSuitabilityResult", result, task_id)

    def save_usa_audience_rpm_result(self, agent_id: str, result, task_id: str | None = None) -> None:
        self._save_research_result(agent_id, "USAudienceRPMResult", result, task_id)

    def save_monetization_suitability_result(self, agent_id: str, result, task_id: str | None = None) -> None:
        self._save_research_result(agent_id, "MonetizationSuitabilityResult", result, task_id)

    def save_copyright_originality_risk_result(self, agent_id: str, result, task_id: str | None = None) -> None:
        self._save_research_result(agent_id, "CopyrightOriginalityRiskResult", result, task_id)

    def save_research_confidence_result(self, agent_id: str, result, task_id: str | None = None) -> None:
        self._save_research_result(agent_id, "ResearchConfidenceResult", result, task_id)

    def save_recommended_experiments_result(self, agent_id: str, result, task_id: str | None = None) -> None:
        self._save_research_result(agent_id, "RecommendedExperimentsResult", result, task_id)

    def save_topic_discovery_result(self, agent_id: str, result, task_id: str | None = None) -> None:
        self._save_research_result(agent_id, "TopicDiscoveryResult", result, task_id)

    def save_keyword_search_query_result(self, agent_id: str, result, task_id: str | None = None) -> None:
        self._save_research_result(agent_id, "KeywordSearchQueryResult", result, task_id)

    def save_competition_analysis_result(self, agent_id: str, result, task_id: str | None = None) -> None:
        self._save_research_result(agent_id, "CompetitionAnalysisResult", result, task_id)

    def save_public_video_performance_result(self, agent_id: str, result, task_id: str | None = None) -> None:
        self._save_research_result(agent_id, "PublicVideoPerformanceResult", result, task_id)

    def save_content_gap_result(self, agent_id: str, result, task_id: str | None = None) -> None:
        self._save_research_result(agent_id, "ContentGapResult", result, task_id)

    def save_evergreen_trending_result(self, agent_id: str, result, task_id: str | None = None) -> None:
        self._save_research_result(agent_id, "EvergreenTrendingResult", result, task_id)

    def save_long_form_opportunity_result(self, agent_id: str, result, task_id: str | None = None) -> None:
        self._save_research_result(agent_id, "LongFormOpportunityResult", result, task_id)

    def save_shorts_opportunity_result(self, agent_id: str, result, task_id: str | None = None) -> None:
        self._save_research_result(agent_id, "ShortsOpportunityResult", result, task_id)


def _hash_payload(payload):
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()
