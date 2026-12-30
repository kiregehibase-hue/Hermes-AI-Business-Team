from dataclasses import dataclass
import re


_ID_PATTERN = re.compile(r"^[a-z][a-z0-9_-]{1,63}$")


@dataclass(frozen=True, slots=True)
class AgentDefinition:
    agent_id: str
    name: str
    team: str
    capabilities: tuple[str, ...]
    skill_ids: tuple[str, ...] = ()
    enabled: bool = True
    max_concurrency: int = 1

    def __post_init__(self):
        if not _ID_PATTERN.fullmatch(self.agent_id):
            raise ValueError("Invalid agent_id")
        if not self.name.strip() or not self.team.strip():
            raise ValueError("Agent name and team are required")
        if not self.capabilities:
            raise ValueError("At least one capability is required")
        if len(set(self.capabilities)) != len(self.capabilities):
            raise ValueError("Duplicate capabilities")
        if self.max_concurrency < 1:
            raise ValueError("max_concurrency must be positive")


class AgentRegistry:
    def __init__(self):
        self._agents: dict[str, AgentDefinition] = {}

    def register(self, agent: AgentDefinition) -> None:
        if agent.agent_id in self._agents:
            raise ValueError(f"Agent already registered: {agent.agent_id}")
        self._agents[agent.agent_id] = agent

    def get(self, agent_id: str) -> AgentDefinition:
        return self._agents[agent_id]

    def all(self) -> tuple[AgentDefinition, ...]:
        return tuple(self._agents[key] for key in sorted(self._agents))

    def find_capable(
        self, required: set[str] | frozenset[str]
    ) -> tuple[AgentDefinition, ...]:
        return tuple(
            agent
            for agent in self.all()
            if agent.enabled and required.issubset(set(agent.capabilities))
        )

    def __len__(self) -> int:
        return len(self._agents)
