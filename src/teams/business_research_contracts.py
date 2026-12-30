"""Business Research market-definition deliverable contract."""

import json

from teams.business_research import STAGES, build_plan, parse_request


CONTRACT_ID = "business_research.market_definition.v1"
CONTRACT_SCHEMA_VERSION = 1
CAPABILITY = "team:business_research"
STAGE = "market_definition"


class MarketDefinitionContractError(ValueError):
    """Raised when a market-definition deliverable is invalid."""


def build_market_definition_deliverable(task, workflow_id):
    """Build a draft using only information supplied in the task request."""
    if not isinstance(workflow_id, str) or not workflow_id.strip():
        raise MarketDefinitionContractError("Invalid workflow ID.")

    if task.required_capabilities != (CAPABILITY,):
        raise MarketDefinitionContractError("Unexpected task capability.")

    if not isinstance(task.task_id, str) or not task.task_id.strip():
        raise MarketDefinitionContractError("Invalid task ID.")

    request = parse_request(task.description)

    return {
        "contract_id": CONTRACT_ID,
        "schema_version": CONTRACT_SCHEMA_VERSION,
        "workflow_id": workflow_id,
        "stage": STAGE,
        "task_id": task.task_id,
        "status": "draft",
        "market_definition": {
            "business_unit": request["business_unit"].strip(),
            "objective": request["objective"].strip(),
            "market": request["market"].strip(),
            "target_customer": request["target_customer"].strip(),
            "geography": request["geography"].strip(),
            "research_questions": [
                item.strip() for item in request["research_questions"]
            ],
            "constraints": [
                item.strip() for item in request.get("constraints", [])
            ],
            "assumptions": [
                "Request fields are user-provided inputs and have not "
                "been independently verified."
            ],
        },
        "provenance": {
            "source_type": "user_input",
            "input_fields": [
                "business_unit",
                "objective",
                "market",
                "target_customer",
                "geography",
                "research_questions",
                "constraints",
            ],
            "verification_status": "not_independently_verified",
            "external_research_performed": False,
            "market_claims_verified": False,
        },
    }


def validate_market_definition_deliverable(result, task, workflow_id):
    """Validate identity, provenance, and every field against the request."""
    if not isinstance(result, str):
        raise MarketDefinitionContractError("Result must be a JSON string.")

    try:
        payload = json.loads(
            result,
            parse_constant=lambda value: (_ for _ in ()).throw(
                ValueError(f"Invalid JSON constant: {value}")
            ),
        )
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        raise MarketDefinitionContractError(
            "Result is not valid strict JSON."
        ) from exc

    expected = build_market_definition_deliverable(task, workflow_id)

    if not isinstance(payload, dict):
        raise MarketDefinitionContractError(
            "Deliverable must be a JSON object."
        )

    if payload != expected:
        raise MarketDefinitionContractError(
            "Deliverable does not match the market-definition contract "
            "or contains unsupported claims."
        )

    return payload


PLANNING_CONTRACT_ID = "business_research.planning.v1"
PLANNING_STAGE = "planning"


class PlanningContractError(ValueError):
    """Raised when a planning deliverable is invalid."""


def build_planning_deliverable(task, workflow_id):
    """Build the exact, evidence-safe planning output for a bound task."""
    if not isinstance(workflow_id, str) or not workflow_id.strip():
        raise PlanningContractError("Invalid workflow ID.")

    if task.required_capabilities != (CAPABILITY,):
        raise PlanningContractError("Unexpected task capability.")

    if not isinstance(task.task_id, str) or not task.task_id.strip():
        raise PlanningContractError("Invalid task ID.")

    request = parse_request(task.description)
    plan = build_plan(request)

    plan["completed_stages"] = []
    plan["planned_stages"] = list(STAGES)
    plan["status"] = "research_plan_created"
    plan["next_action"] = (
        "Collect independent evidence for each research question, "
        "record source URLs and dates, validate findings, and submit "
        "the resulting research report for review."
    )

    return plan


def validate_planning_deliverable(result, task, workflow_id):
    """Reject fabricated claims or any output outside the planning contract."""
    if not isinstance(result, str):
        raise PlanningContractError("Result must be a JSON string.")

    try:
        payload = json.loads(
            result,
            parse_constant=lambda value: (_ for _ in ()).throw(
                ValueError(f"Invalid JSON constant: {value}")
            ),
        )
    except (TypeError, ValueError) as exc:
        raise PlanningContractError(
            "Result is not valid strict JSON."
        ) from exc

    expected = build_planning_deliverable(task, workflow_id)

    if not isinstance(payload, dict):
        raise PlanningContractError(
            "Planning deliverable must be a JSON object."
        )

    if payload != expected:
        raise PlanningContractError(
            "Planning deliverable does not match the planning contract "
            "or contains unsupported claims."
        )

    return payload
