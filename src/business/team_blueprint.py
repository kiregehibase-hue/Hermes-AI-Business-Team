from dataclasses import dataclass
import re

from agents.registry import AgentDefinition


_SLUG_PATTERN = re.compile(r"^[a-z][a-z0-9_-]{1,63}$")


def _required_text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")
    return value.strip()


def _text_tuple(values, field, allow_empty=False):
    if not isinstance(values, tuple):
        raise ValueError(f"{field} must be a tuple")
    if not allow_empty and not values:
        raise ValueError(f"{field} must not be empty")
    cleaned = tuple(_required_text(item, field) for item in values)
    if len(set(cleaned)) != len(cleaned):
        raise ValueError(f"{field} contains duplicates")
    return cleaned


@dataclass(frozen=True, slots=True)
class SpecialistRole:
    role_id: str
    name: str
    responsibilities: tuple[str, ...]
    capabilities: tuple[str, ...]
    skill_ids: tuple[str, ...] = ()
    max_concurrency: int = 1

    def __post_init__(self):
        if not isinstance(self.role_id, str) or not _SLUG_PATTERN.fullmatch(self.role_id):
            raise ValueError("Invalid specialist role_id")

        _required_text(self.name, "role name")
        _text_tuple(self.responsibilities, "responsibilities")
        _text_tuple(self.capabilities, "capabilities")
        _text_tuple(self.skill_ids, "skill_ids", allow_empty=True)

        if (
            isinstance(self.max_concurrency, bool)
            or not isinstance(self.max_concurrency, int)
            or self.max_concurrency < 1
        ):
            raise ValueError("max_concurrency must be a positive integer")


@dataclass(frozen=True, slots=True)
class TeamBlueprint:
    team_id: str
    display_name: str
    industry: str
    mission: str
    description: str
    roles: tuple[SpecialistRole, ...]
    workflows: tuple[str, ...]
    revenue_streams: tuple[str, ...]
    kpis: tuple[str, ...]

    def __post_init__(self):
        if not isinstance(self.team_id, str) or not _SLUG_PATTERN.fullmatch(self.team_id):
            raise ValueError("Invalid team_id")

        for field in ("display_name", "industry", "mission", "description"):
            _required_text(getattr(self, field), field)

        if not isinstance(self.roles, tuple) or not self.roles:
            raise ValueError("A team must define at least one specialist role")

        if any(not isinstance(role, SpecialistRole) for role in self.roles):
            raise TypeError("Every role must be a SpecialistRole")

        role_ids = [role.role_id for role in self.roles]
        if len(role_ids) != len(set(role_ids)):
            raise ValueError("Duplicate specialist role_id")

        agent_ids = [self.agent_id_for(role) for role in self.roles]
        if len(agent_ids) != len(set(agent_ids)):
            raise ValueError("Specialist roles produce duplicate agent IDs")

        _text_tuple(self.workflows, "workflows", allow_empty=True)
        _text_tuple(self.revenue_streams, "revenue_streams", allow_empty=True)
        _text_tuple(self.kpis, "kpis", allow_empty=True)

    def agent_id_for(self, role):
        suffix = "_" + role.role_id
        max_team_length = 64 - len(suffix)
        if max_team_length < 2:
            raise ValueError("Role ID is too long for a valid agent ID")
        agent_id = self.team_id[:max_team_length] + suffix
        if not _SLUG_PATTERN.fullmatch(agent_id):
            raise ValueError("Generated agent ID is invalid")
        return agent_id

    def to_agent_definitions(self):
        definitions = []
        for role in self.roles:
            capabilities = tuple(dict.fromkeys(
                role.capabilities + (f"team:{self.team_id}",)
            ))
            definitions.append(
                AgentDefinition(
                    agent_id=self.agent_id_for(role),
                    name=role.name,
                    team=self.team_id,
                    capabilities=capabilities,
                    skill_ids=role.skill_ids,
                    max_concurrency=role.max_concurrency,
                )
            )
        return tuple(definitions)

def validate_stage_specs(blueprint, stages, stage_specs=None):
    """Validate explicit specialist assignments for every configured stage."""
    if not isinstance(blueprint, TeamBlueprint):
        raise TypeError("blueprint must be a TeamBlueprint")
    if not isinstance(stages, (list, tuple)) or not stages:
        raise ValueError("At least one workflow stage is required")

    normalized_stages = []
    for stage in stages:
        if not isinstance(stage, str) or not stage.strip():
            raise ValueError("Every stage must be a non-empty string")
        normalized_stages.append(stage.strip())

    if len(set(normalized_stages)) != len(normalized_stages):
        raise ValueError("Workflow stages must have unique names")
    if stage_specs is None:
        return {}
    if not isinstance(stage_specs, dict):
        raise TypeError("stage_specs must be a dictionary")
    if not stage_specs:
        return {}
    if any(not isinstance(key, str) for key in stage_specs):
        raise ValueError("Stage specification keys must be strings")

    expected = set(normalized_stages)
    supplied = set(stage_specs)
    if supplied - expected:
        raise ValueError(f"Unknown stages: {sorted(supplied - expected)}")
    if expected - supplied:
        raise ValueError(f"Missing stage specifications: {sorted(expected - supplied)}")

    roles = {role.role_id: role for role in blueprint.roles}
    allowed = {"role_id", "title", "instructions", "required_capabilities", "max_retries"}
    normalized = {}

    for stage in normalized_stages:
        spec = stage_specs[stage]
        if not isinstance(spec, dict):
            raise TypeError(f"Specification for {stage} must be a dictionary")
        if any(not isinstance(key, str) for key in spec):
            raise ValueError(f"Specification fields for {stage} must be strings")

        unknown = set(spec) - allowed
        missing = allowed - set(spec)
        if unknown:
            raise ValueError(f"Unknown fields for {stage}: {sorted(unknown)}")
        if missing:
            raise ValueError(f"Missing fields for {stage}: {sorted(missing)}")

        role_id = spec["role_id"]
        if not isinstance(role_id, str) or not role_id.strip():
            raise ValueError(f"Invalid role_id for {stage}")
        role_id = role_id.strip()
        role = roles.get(role_id)
        if role is None:
            raise ValueError(f"Unknown specialist role: {role_id}")

        title = spec["title"]
        instructions = spec["instructions"]
        if not isinstance(title, str) or not title.strip():
            raise ValueError(f"Title for {stage} must be non-empty")
        if not isinstance(instructions, str) or not instructions.strip():
            raise ValueError(f"Instructions for {stage} must be non-empty")

        capabilities = spec["required_capabilities"]
        if not isinstance(capabilities, (list, tuple)):
            raise TypeError(f"Capabilities for {stage} must be a list or tuple")

        cleaned = []
        for capability in capabilities:
            if not isinstance(capability, str) or not capability.strip():
                raise ValueError(f"Invalid capability for {stage}")
            cleaned.append(capability.strip())
        if len(set(cleaned)) != len(cleaned):
            raise ValueError(f"Duplicate capabilities for {stage}")

        unsupported = set(cleaned) - set(role.capabilities)
        if unsupported:
            raise ValueError(
                f"Role {role_id} lacks capabilities for {stage}: {sorted(unsupported)}"
            )

        retries = spec["max_retries"]
        if isinstance(retries, bool) or not isinstance(retries, int) or retries < 0:
            raise ValueError(f"max_retries for {stage} must be a non-negative integer")

        normalized[stage] = {
            "role_id": role_id,
            "title": title.strip(),
            "instructions": instructions.strip(),
            "required_capabilities": cleaned,
            "max_retries": retries,
        }

    return normalized
