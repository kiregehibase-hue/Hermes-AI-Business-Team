from __future__ import annotations

from collections.abc import Iterable, Mapping
from types import MappingProxyType
from typing import Callable


class HandlerRegistry:
    """Explicit registry of approved handlers for configured teams."""

    def __init__(self, teams: Iterable[str]):
        if isinstance(teams, (str, bytes)):
            raise ValueError("teams must be an iterable of team names")

        self._teams = tuple(teams)

        if not self._teams:
            raise ValueError("At least one team is required")

        if any(
            not isinstance(team, str)
            or not team.strip()
            or team != team.strip()
            or any(char.isspace() for char in team)
            for team in self._teams
        ):
            raise ValueError("Team names must be non-empty identifiers")

        if len(set(self._teams)) != len(self._teams):
            raise ValueError("Duplicate team names are not allowed")

        self._capabilities = {
            f"team:{team}" for team in self._teams
        }
        self._handlers: dict[str, Callable] = {}
        self._agent_handlers: dict[str, Callable] = {}

    def add_team(self, team: str) -> None:
        """Add a dynamically created team without registering a handler."""
        import re

        if not isinstance(team, str):
            raise ValueError("Team name must be a string")

        if not re.fullmatch(r"[a-z][a-z0-9_-]{1,63}", team):
            raise ValueError("Invalid team identifier")

        if team in self._teams:
            raise ValueError(f"Team already exists: {team}")

        self._teams = (*self._teams, team)
        self._capabilities.add(f"team:{team}")

    @property
    def teams(self) -> tuple[str, ...]:
        return self._teams

    @property
    def handlers(self) -> Mapping[str, Callable]:
        return MappingProxyType(dict(self._handlers))

    def register(self, capability: str, handler: Callable) -> None:
        if not isinstance(capability, str) or not capability.strip():
            raise ValueError("Capability must be a non-empty string")

        if capability not in self._capabilities:
            raise ValueError(f"Unknown team capability: {capability}")

        if not callable(handler):
            raise ValueError("Handler must be callable")

        if capability in self._handlers:
            raise ValueError(
                f"Handler already registered: {capability}"
            )

        self._handlers[capability] = handler

    def register_team(self, team: str, handler: Callable) -> None:
        if not isinstance(team, str) or team not in self._teams:
            raise ValueError(f"Unknown team: {team}")

        self.register(f"team:{team}", handler)

    @property
    def agent_handlers(self) -> Mapping[str, Callable]:
        return MappingProxyType(dict(self._agent_handlers))

    def register_agent(self, agent_id: str, handler: Callable) -> None:
        if not isinstance(agent_id, str) or not agent_id.strip():
            raise ValueError("Agent ID must be a non-empty string")
        if not callable(handler):
            raise ValueError("Handler must be callable")
        if agent_id in self._agent_handlers:
            raise ValueError(f"Handler already registered for agent: {agent_id}")
        self._agent_handlers[agent_id] = handler

    def resolve(self, required_capabilities) -> Callable | None:
        if not required_capabilities:
            return None

        if any(
            capability not in self._capabilities
            for capability in required_capabilities
        ):
            return None

        if any(
            capability not in self._handlers
            for capability in required_capabilities
        ):
            return None

        matches = [
            self._handlers[capability]
            for capability in required_capabilities
        ]

        return matches[0] if len(matches) == 1 else None

    def status(self) -> dict:
        registered = tuple(
            team for team in self._teams
            if f"team:{team}" in self._handlers
        )
        unavailable = tuple(
            team for team in self._teams
            if f"team:{team}" not in self._handlers
        )

        return {
            "total_teams": len(self._teams),
            "registered_teams": registered,
            "unavailable_teams": unavailable,
        }
