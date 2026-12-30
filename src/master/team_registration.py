"""Team registration and blueprint persistence for the Hermes master agent."""

from __future__ import annotations

import re
from typing import Any, Tuple

from agents.registry import AgentDefinition
from business.team_blueprint import TeamBlueprint


class TeamRegistrationManager:
    """Handles validation, persistence, and registration of teams and agents."""

    def __init__(self, store, registry, handler_registry, config):
        self.store = store
        self.registry = registry
        self.handler_registry = handler_registry
        self.config = config

    def create_team(
        self,
        team_id: str,
        display_name: str,
        industry: str,
        description: str,
    ) -> AgentDefinition:
        """Create and persist a team in any industry; no financial gate applies."""
        if not isinstance(team_id, str) or not re.fullmatch(
            r"[a-z][a-z0-9_-]{1,63}", team_id
        ):
            raise ValueError("Invalid team identifier")
        if team_id in self.handler_registry.teams:
            raise ValueError(f"Team already exists: {team_id}")
        if any(agent.agent_id == team_id for agent in self.registry.all()):
            raise ValueError(f"Agent ID already exists: {team_id}")

        agent = AgentDefinition(
            agent_id=team_id,
            name=display_name,
            team=team_id,
            capabilities=("task:execute", f"team:{team_id}"),
        )

        self.store.create_team_with_agent(
            team_id, display_name, industry, description, agent
        )
        self.handler_registry.add_team(team_id)
        self.registry.register(agent)
        return agent

    def create_team_from_blueprint(
        self, blueprint: TeamBlueprint
    ) -> Tuple[AgentDefinition, ...]:
        """Persist and register a complete multi-specialist team."""
        if not isinstance(blueprint, TeamBlueprint):
            raise TypeError("blueprint must be a TeamBlueprint")
        if blueprint.team_id in self.handler_registry.teams:
            raise ValueError(f"Team already exists: {blueprint.team_id}")

        agents = blueprint.to_agent_definitions()
        existing_ids = {agent.agent_id for agent in self.registry.all()}
        duplicate_ids = sorted(
            agent.agent_id for agent in agents
            if agent.agent_id in existing_ids
        )
        if duplicate_ids:
            raise ValueError(
                f"Agent IDs already registered: {duplicate_ids}"
            )

        self.store.create_team_from_blueprint(blueprint)
        self.handler_registry.add_team(blueprint.team_id)
        for agent in agents:
            self.registry.register(agent)

        return agents

    def create_business_from_blueprint(
        self, blueprint, workflow_id, objective, stages, stage_specs=None,
        request_payload=None
    ):
        """Atomically persist a business team and its initial workflow."""
        if not isinstance(blueprint, TeamBlueprint):
            raise TypeError("blueprint must be a TeamBlueprint")
        if blueprint.team_id in self.handler_registry.teams:
            raise ValueError(f"Team already exists: {blueprint.team_id}")

        agents = blueprint.to_agent_definitions()
        existing_ids = {agent.agent_id for agent in self.registry.all()}
        duplicate_ids = sorted(
            agent.agent_id for agent in agents
            if agent.agent_id in existing_ids
        )
        if duplicate_ids:
            raise ValueError(
                f"Agent IDs already registered: {duplicate_ids}"
            )

        workflow = self.store.create_business_with_blueprint(
            blueprint=blueprint,
            workflow_id=workflow_id,
            objective=objective,
            stages=stages,
            stage_specs=stage_specs,
            request_payload=request_payload,
        )

        self.handler_registry.add_team(blueprint.team_id)
        for agent in agents:
            self.registry.register(agent)

        return agents, workflow
