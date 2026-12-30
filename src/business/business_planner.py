"""Validated, provider-independent business planning."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass

from business.team_blueprint import (
    SpecialistRole,
    TeamBlueprint,
    validate_stage_specs,
)


class BusinessPlanningError(ValueError):
    """Raised when a business plan cannot be generated or validated."""


@dataclass(frozen=True, slots=True)
class BusinessPlan:
    blueprint: TeamBlueprint
    workflow_id: str
    objective: str
    stages: tuple[str, ...]
    stage_specs: dict


class BusinessPlanner:
    """Generate and validate business plans through an injected AI function."""

    MAX_ATTEMPTS = 2

    PLAN_FIELDS = {
        "workflow_id", "objective", "team", "stages", "stage_specs"
    }
    TEAM_FIELDS = {
        "team_id", "display_name", "industry", "mission",
        "description", "roles", "workflows", "revenue_streams", "kpis",
    }
    ROLE_FIELDS = {
        "role_id", "name", "responsibilities", "capabilities",
        "skill_ids", "max_concurrency",
    }

    def __init__(self, generate_plan: Callable):
        if not callable(generate_plan):
            raise BusinessPlanningError(
                "An explicit plan-generation function is required."
            )
        self._generate_plan = generate_plan

    @staticmethod
    def _object(value, name, expected_fields):
        if not isinstance(value, Mapping):
            raise BusinessPlanningError(f"{name} must be an object.")
        if set(value) != expected_fields:
            raise BusinessPlanningError(
                f"{name} has missing or unknown fields."
            )
        return dict(value)

    @staticmethod
    def _strings(value, name, allow_empty=False):
        if not isinstance(value, (list, tuple)):
            raise BusinessPlanningError(f"{name} must be a list.")
        if not allow_empty and not value:
            raise BusinessPlanningError(f"{name} must not be empty.")
        if len(value) > 100:
            raise BusinessPlanningError(f"{name} exceeds its item limit.")
        if any(not isinstance(item, str) or not item.strip()
               for item in value):
            raise BusinessPlanningError(
                f"{name} must contain non-empty strings."
            )
        cleaned = tuple(item.strip() for item in value)
        if len(set(cleaned)) != len(cleaned):
            raise BusinessPlanningError(f"{name} contains duplicates.")
        return cleaned

    @classmethod
    def _build_plan(cls, data, requested_objective):
        data = cls._object(data, "Plan", cls.PLAN_FIELDS)

        objective = data["objective"]
        if (
            not isinstance(objective, str)
            or not objective.strip()
            or objective.strip() != requested_objective
        ):
            raise BusinessPlanningError(
                "Generated objective must match the requested objective."
            )

        team = cls._object(data["team"], "Team", cls.TEAM_FIELDS)

        roles_data = team["roles"]
        if not isinstance(roles_data, list) or not roles_data:
            raise BusinessPlanningError("Team roles must be a non-empty list.")
        if len(roles_data) > 50:
            raise BusinessPlanningError("Team exceeds the role limit.")

        roles = []
        for item in roles_data:
            role = cls._object(item, "Role", cls.ROLE_FIELDS)
            roles.append(SpecialistRole(
                role_id=role["role_id"],
                name=role["name"],
                responsibilities=cls._strings(
                    role["responsibilities"], "responsibilities"
                ),
                capabilities=cls._strings(
                    role["capabilities"], "capabilities"
                ),
                skill_ids=cls._strings(
                    role["skill_ids"], "skill_ids", allow_empty=True
                ),
                max_concurrency=role["max_concurrency"],
            ))

        blueprint = TeamBlueprint(
            team_id=team["team_id"],
            display_name=team["display_name"],
            industry=team["industry"],
            mission=team["mission"],
            description=team["description"],
            roles=tuple(roles),
            workflows=cls._strings(
                team["workflows"], "workflows", allow_empty=True
            ),
            revenue_streams=cls._strings(
                team["revenue_streams"], "revenue_streams",
                allow_empty=True
            ),
            kpis=cls._strings(
                team["kpis"], "kpis", allow_empty=True
            ),
        )

        workflow_id = data["workflow_id"]
        if not isinstance(workflow_id, str) or not workflow_id.strip():
            raise BusinessPlanningError("Invalid workflow_id.")

        stages = cls._strings(data["stages"], "stages")
        if len(stages) > 50:
            raise BusinessPlanningError("Workflow exceeds the stage limit.")

        stage_specs = data["stage_specs"]
        if not isinstance(stage_specs, dict):
            raise BusinessPlanningError("stage_specs must be an object.")
        if not stage_specs:
            raise BusinessPlanningError(
                "Every generated workflow stage must have an explicit specialist assignment."
            )

        normalized_specs = validate_stage_specs(
            blueprint, stages, stage_specs
        )

        return BusinessPlan(
            blueprint=blueprint,
            workflow_id=workflow_id.strip(),
            objective=objective.strip(),
            stages=stages,
            stage_specs=normalized_specs,
        )

    def create_plan(self, objective, constraints=None):
        if not isinstance(objective, str) or not objective.strip():
            raise BusinessPlanningError(
                "A non-empty business objective is required."
            )
        if constraints is None:
            constraints = {}
        if not isinstance(constraints, Mapping):
            raise BusinessPlanningError("constraints must be an object.")

        objective = objective.strip()
        last_error = None

        for attempt in range(1, self.MAX_ATTEMPTS + 1):
            generated = self._generate_plan(
                objective,
                dict(constraints),
                attempt,
            )
            try:
                return self._build_plan(generated, objective)
            except (ValueError, TypeError, KeyError) as exc:
                last_error = exc

        raise BusinessPlanningError(
            f"Plan validation failed after {self.MAX_ATTEMPTS} attempts: "
            f"{last_error}"
        ) from last_error
