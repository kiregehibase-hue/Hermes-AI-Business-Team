from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any


class ConfigurationError(ValueError):
    """Raised when business-team configuration is invalid."""


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ConfigurationError(f"Duplicate configuration key: {key}")
        result[key] = value
    return result


def _require_object(data: Any, name: str) -> dict:
    if not isinstance(data, dict):
        raise ConfigurationError(f"{name} must be an object")
    return data


def _require_text(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ConfigurationError(f"{name} must be a non-empty string")
    return value.strip()


def _require_positive_number(value: Any, name: str) -> None:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or value <= 0
    ):
        raise ConfigurationError(f"{name} must be a positive finite number")


def validate_config(data: Any) -> dict:
    config = _require_object(data, "Configuration")

    if config.get("schema_version") != 1:
        raise ConfigurationError("Unsupported schema_version")

    _require_text(config.get("project_name"), "project_name")
    _require_text(config.get("command"), "command")
    _require_text(config.get("mission"), "mission")

    if config["command"] != "hermes-master":
        raise ConfigurationError("Unexpected command name")

    orchestration = _require_object(
        config.get("orchestration"), "orchestration"
    )

    for key in (
        "failure_limit",
        "dispatch_interval_seconds",
        "stale_task_timeout_seconds",
    ):
        _require_positive_number(
            orchestration.get(key), f"orchestration.{key}"
        )

    for key in (
        "require_quality_checks",
        "require_task_checkpoints",
        "auto_decompose",
    ):
        if not isinstance(orchestration.get(key), bool):
            raise ConfigurationError(
                f"orchestration.{key} must be a boolean"
            )

    master = _require_object(config.get("master_agent"), "master_agent")
    _require_text(master.get("role"), "master_agent.role")

    responsibilities = master.get("responsibilities")
    if (
        not isinstance(responsibilities, list)
        or not responsibilities
        or any(not isinstance(item, str) or not item.strip()
               for item in responsibilities)
    ):
        raise ConfigurationError(
            "master_agent.responsibilities must be a non-empty string list"
        )

    teams = config.get("teams")
    if (
        not isinstance(teams, list)
        or not teams
        or any(not isinstance(team, str) or not team.strip()
               for team in teams)
        or len(set(teams)) != len(teams)
    ):
        raise ConfigurationError("teams must contain unique non-empty names")

    units = config.get("business_units")
    if not isinstance(units, list) or not units:
        raise ConfigurationError("business_units must be a non-empty list")

    unit_ids = set()
    for unit in units:
        unit = _require_object(unit, "business unit")
        unit_id = _require_text(unit.get("id"), "business unit id")
        _require_text(unit.get("objective"), f"{unit_id}.objective")

        if unit_id in unit_ids:
            raise ConfigurationError(f"Duplicate business unit: {unit_id}")
        unit_ids.add(unit_id)

        _require_positive_number(unit.get("priority"), f"{unit_id}.priority")

        project_path = unit.get("project_path")
        if project_path is not None:
            _require_text(project_path, f"{unit_id}.project_path")

    finance = _require_object(config.get("finance"), "finance")
    _require_text(finance.get("currency"), "finance.currency")

    for key in (
        "track_cash_flow",
        "track_revenue",
        "record_only_verified_transactions",
        "track_profit",
        "track_expenses",
    ):
        if not isinstance(finance.get(key), bool):
            raise ConfigurationError(f"finance.{key} must be a boolean")

    approvals = _require_object(config.get("approvals"), "approvals")
    required_approvals = (
        "publishing",
        "deleting_files",
        "production_changes",
        "spending",
        "external_messages",
    )
    for key in required_approvals:
        if approvals.get(key) != "required":
            raise ConfigurationError(
                f"approvals.{key} must remain 'required'"
            )

    github = _require_object(config.get("github_skills"), "github_skills")
    for key in (
        "enabled",
        "require_security_review",
        "validate_before_use",
        "require_license_review",
    ):
        if not isinstance(github.get(key), bool):
            raise ConfigurationError(f"github_skills.{key} must be a boolean")

    skill_roots = config.get("skill_roots", [])
    if (
        not isinstance(skill_roots, list)
        or any(
            not isinstance(root, str) or not root.strip()
            for root in skill_roots
        )
        or len(set(skill_roots)) != len(skill_roots)
    ):
        raise ConfigurationError(
            "skill_roots must be a list of unique non-empty paths"
        )

    config["skill_roots"] = [root.strip() for root in skill_roots]

    return config


def load_config(path: str | Path) -> dict:
    config_path = Path(path)

    try:
        with config_path.open("r", encoding="utf-8-sig") as handle:
            data = json.load(handle, object_pairs_hook=_unique_object)
    except ConfigurationError:
        raise
    except json.JSONDecodeError as exc:
        raise ConfigurationError(
            f"Invalid JSON at line {exc.lineno}, column {exc.colno}"
        ) from exc

    return validate_config(data)

