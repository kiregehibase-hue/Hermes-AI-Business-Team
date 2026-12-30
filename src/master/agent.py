from __future__ import annotations

import math
import threading
from pathlib import Path

from agents.registry import AgentDefinition, AgentRegistry
from business.team_blueprint import TeamBlueprint
from orchestration.task_engine import TaskEngine
from orchestration.automation_scheduler import AutomationScheduler
from orchestration.task_store import TaskStore
from finance.ledger import FinancialLedger
from finance.persistent_spending import PersistentSpendingGovernance
from orchestration.handler_registry import HandlerRegistry
from orchestration.worker_dispatcher import WorkerDispatcher

from .config import load_config
from .team_registration import TeamRegistrationManager
from .worker_routing import WorkerRoutingService
from integrations.skill_catalog import SkillCatalog
from integrations.approved_skill_loader import ApprovedSkillLoader
from integrations.skill_evaluator import SkillEvaluator
from integrations.skill_role_matcher import SkillRoleMatcher
from integrations.skill_recommender import SkillRecommendationEngine


class MasterAgent:
    """Validated bootstrap for the Hermes business-team orchestrator."""

    def __init__(self, config: dict, store: TaskStore, database_path: str | Path, skill_roots=None):
        self.config = config
        self.store = store
        self.database_path = Path(database_path)
        self.registry = AgentRegistry()
        self._closed = False

        try:
            roots = () if skill_roots is None else tuple(skill_roots)
            self.skill_catalog = SkillCatalog(roots)
            self.skill_catalog_snapshot = self.skill_catalog.discover()
            self.skill_loader = ApprovedSkillLoader(self.store)
            self.skill_recommendation_engine = SkillRecommendationEngine(
                evaluator=SkillEvaluator(),
                matcher=SkillRoleMatcher(),
            )

            self.financial_ledger = FinancialLedger(self.store._connection)
            self.spending_governance = PersistentSpendingGovernance(self.store)
            self.handler_registry = HandlerRegistry(config["teams"])

            persisted_teams = self.store.all_teams()
            for team_record in persisted_teams:
                team_id = team_record["team_id"]
                if team_id not in self.handler_registry.teams:
                    self.handler_registry.add_team(team_id)

            persisted_agents = self.store.all_agent_definitions()
            agents_by_team = {}
            for agent in persisted_agents:
                agents_by_team.setdefault(agent.team, []).append(agent)

            for team in config["teams"]:
                if not agents_by_team.get(team):
                    agent = AgentDefinition(
                        agent_id=team,
                        name=team.replace("_", " ").title(),
                        team=team,
                        capabilities=("task:execute", f"team:{team}"),
                    )
                    self.registry.register(agent)

            for agent in persisted_agents:
                self.registry.register(agent)

            for team_record in persisted_teams:
                if not agents_by_team.get(team_record["team_id"]):
                    raise ValueError(
                        f"Persisted team has no agents: {team_record['team_id']}"
                    )

            self.task_engine = TaskEngine(
                store=self.store,
                registry=self.registry,
            )

            self.team_registration = TeamRegistrationManager(
                store=self.store,
                registry=self.registry,
                handler_registry=self.handler_registry,
                config=self.config,
            )

            self.worker_routing = WorkerRoutingService(
                store=self.store,
                registry=self.registry,
                handler_registry=self.handler_registry,
                database_path=self.database_path,
                config=self.config,
            )
        except Exception:
            self.store.close()
            self._closed = True
            raise

    @classmethod
    def load(
        cls,
        config_path: str | Path,
        database_path: str | Path | None = None,
    ) -> "MasterAgent":
        config_path = Path(config_path).resolve()
        config = load_config(config_path)
        project_root = config_path.parent.parent

        configured_roots = []
        for configured_root in config.get("skill_roots", []):
            root = Path(configured_root).expanduser()
            if not root.is_absolute():
                root = project_root / root
            configured_roots.append(root)

        if database_path is None:
            database_path = project_root / "state" / "tasks.db"

        database_path = Path(database_path)
        database_path.parent.mkdir(parents=True, exist_ok=True)

        store = TaskStore(database_path)
        try:
            return cls(
                config, store, database_path,
                skill_roots=configured_roots,
            )
        except Exception:
            # Constructor closes the store if initialization fails.
            raise

    def create_team(
        self,
        team_id: str,
        display_name: str,
        industry: str,
        description: str,
    ) -> AgentDefinition:
        """Create and persist a team in any industry; no financial gate applies."""
        if self._closed:
            raise RuntimeError("MasterAgent is closed")
        return self.team_registration.create_team(
            team_id=team_id,
            display_name=display_name,
            industry=industry,
            description=description,
        )

    def create_team_from_blueprint(
        self, blueprint: TeamBlueprint
    ) -> tuple[AgentDefinition, ...]:
        """Persist and register a complete multi-specialist team."""
        if self._closed:
            raise RuntimeError("MasterAgent is closed")
        if self.worker_routing.workers_running:
            raise RuntimeError("Stop workers before creating a team")
        return self.team_registration.create_team_from_blueprint(blueprint)

    def create_business_from_blueprint(
        self, blueprint, workflow_id, objective, stages, stage_specs=None,
        request_payload=None
    ):
        """Atomically persist a business team and its initial workflow."""
        if self._closed:
            raise RuntimeError("MasterAgent is closed")
        if self.worker_routing.workers_running:
            raise RuntimeError("Stop workers before creating a team")
        return self.team_registration.create_business_from_blueprint(
            blueprint=blueprint,
            workflow_id=workflow_id,
            objective=objective,
            stages=stages,
            stage_specs=stage_specs,
            request_payload=request_payload,
        )

    def register_handler(self, team, handler) -> None:
        """Register one explicit handler for a configured team."""
        self.worker_routing.register_handler(team, handler)

    def register_agent_handler(self, agent_id, handler) -> None:
        """Register a handler for exactly one enabled specialist."""
        self.worker_routing.register_agent_handler(agent_id, handler)

    def start_workers(
        self,
        handlers=None,
        worker_id=None,
        lease_seconds=300,
        poll_interval=5.0,
        max_tasks_per_cycle=10,
    ) -> WorkerDispatcher:
        """Start a dispatcher with a SQLite connection owned by its thread."""
        if self._closed:
            raise RuntimeError("MasterAgent is closed")
        return self.worker_routing.start_workers(
            handlers=handlers,
            worker_id=worker_id,
            lease_seconds=lease_seconds,
            poll_interval=poll_interval,
            max_tasks_per_cycle=max_tasks_per_cycle,
        )

    def stop_workers(self, timeout=30.0) -> bool:
        """Request worker shutdown and wait; return False if still running."""
        return self.worker_routing.stop_workers(timeout=timeout)

    def status(self) -> dict:
        if self._closed:
            raise RuntimeError("MasterAgent is closed")

        return {
            "project_name": self.config["project_name"],
            "role": self.config["master_agent"]["role"],
            "registered_teams": len(self.handler_registry.teams),
            "team_names": self.handler_registry.teams,
            "registered_agents": len(self.registry),
            "business_units": len(self.config["business_units"]),
            "tasks": len(self.task_engine),
            "database": str(self.database_path),
            "workers_running": self.worker_routing.workers_running,
            "handler_registry": self.handler_registry.status(),
        }

    def close(self) -> None:
        if self._closed:
            return

        self.worker_routing.close()
        self.store.close()
        self._closed = True

    def __enter__(self) -> "MasterAgent":
        if self._closed:
            raise RuntimeError("MasterAgent is closed")
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        self.close()
