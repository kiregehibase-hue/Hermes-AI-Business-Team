"""Governed, resumable business research planning handler."""

from __future__ import annotations

import json
from typing import Any


SCHEMA_VERSION = 1
WORKFLOW = "business_research"

STAGES = (
    "market_definition",
    "customer_segments",
    "competitor_landscape",
    "demand_signals",
    "pricing_models",
    "risks_and_constraints",
    "evidence_review",
)


class BusinessResearchError(ValueError):
    """Raised when a business research request is invalid."""


def parse_request(description: str) -> dict[str, Any]:
    """Parse and validate a versioned business research request."""
    try:
        request = json.loads(description)
    except (TypeError, json.JSONDecodeError) as exc:
        raise BusinessResearchError(
            "Task description must contain valid JSON."
        ) from exc

    if not isinstance(request, dict):
        raise BusinessResearchError("Request must be a JSON object.")

    if request.get("schema_version") != SCHEMA_VERSION:
        raise BusinessResearchError("Unsupported schema_version.")

    if request.get("workflow") != WORKFLOW:
        raise BusinessResearchError("Unsupported workflow.")

    required_strings = (
        "business_unit",
        "objective",
        "market",
        "target_customer",
        "geography",
    )

    for field in required_strings:
        value = request.get(field)
        if not isinstance(value, str) or not value.strip():
            raise BusinessResearchError(
                f"{field} must be a non-empty string."
            )

    questions = request.get("research_questions")
    if (
        not isinstance(questions, list)
        or not 1 <= len(questions) <= 12
        or any(
            not isinstance(item, str) or not item.strip()
            for item in questions
        )
    ):
        raise BusinessResearchError(
            "research_questions must contain 1 to 12 non-empty strings."
        )

    constraints = request.get("constraints", [])
    if (
        not isinstance(constraints, list)
        or len(constraints) > 12
        or any(
            not isinstance(item, str) or not item.strip()
            for item in constraints
        )
    ):
        raise BusinessResearchError(
            "constraints must be a list of at most 12 non-empty strings."
        )

    return request


def build_plan(request: dict[str, Any]) -> dict[str, Any]:
    """Create a research plan without inventing market findings."""
    return {
        "schema_version": SCHEMA_VERSION,
        "workflow": WORKFLOW,
        "business_unit": request["business_unit"],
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
        "stages": [
            {"id": stage, "status": "pending"}
            for stage in STAGES
        ],
        "evidence_requirements": {
            "market_size": "require_reliable_sources",
            "demand": "require_independent_evidence",
            "competitors": "identify_and_compare_sources",
            "pricing": "distinguish_list_price_from_verified_sales",
            "financial_claims": "require_verifiable_evidence",
            "source_urls": "require_https",
        },
        "governance": {
            "external_research": "not_performed",
            "market_claims": "not_verified",
            "financial_claims": "not_verified",
            "spending": "requires_human_approval",
            "external_messages": "requires_human_approval",
            "publishing": "requires_human_approval",
        },
    }


def business_research_handler(task, context) -> str:
    """Create or resume a governed business research plan."""
    if task.required_capabilities != ("team:business_research",):
        raise BusinessResearchError(
            "Business Research accepts only team:business_research tasks."
        )

    request = parse_request(task.description)

    binding_method = getattr(context, "workflow_binding", None)
    if callable(binding_method):
        binding = binding_method()

        if binding is not None:
            if not isinstance(binding, dict):
                raise BusinessResearchError(
                    "Persisted workflow binding is invalid."
                )

            workflow_id = binding.get("workflow_id")
            stage = binding.get("stage")

            if not isinstance(workflow_id, str) or not workflow_id.strip():
                raise BusinessResearchError(
                    "Persisted workflow ID is invalid."
                )

            if stage == "market_definition":
                # Lazy import avoids a circular import: the contract module
                # uses parse_request from this module.
                from teams.business_research_contracts import (
                    build_market_definition_deliverable,
                )

                deliverable = build_market_definition_deliverable(
                    task, workflow_id
                )
                return json.dumps(
                    deliverable,
                    ensure_ascii=False,
                    sort_keys=True,
                )

            if stage in STAGES:
                raise BusinessResearchError(
                    f"No executable deliverable contract is implemented "
                    f"for Business Research stage: {stage}"
                )

            if stage != "planning":
                raise BusinessResearchError("Persisted workflow stage is not recognized.")

    plan = build_plan(request)
    checkpoint = context.latest_checkpoint()

    if checkpoint is None:
        completed = []
    else:
        payload = checkpoint.get("payload")

        if (
            not isinstance(payload, dict)
            or payload.get("workflow") != WORKFLOW
            or payload.get("schema_version") != SCHEMA_VERSION
            or payload.get("task_id") != task.task_id
            or payload.get("request") != request
            or not isinstance(payload.get("completed_stages"), list)
        ):
            raise BusinessResearchError(
                "Existing checkpoint is invalid; refusing unsafe recovery."
            )

        completed = payload["completed_stages"]

        if (
            any(
                not isinstance(stage, str) or stage not in STAGES
                for stage in completed
            )
            or len(completed) != len(set(completed))
        ):
            raise BusinessResearchError(
                "Checkpoint contains invalid or duplicate stages."
            )

    # This handler creates a plan only. Older checkpoints recorded planned
    # stages as completed; validate them above, but never trust them as
    # evidence that research was actually executed.
    plan["completed_stages"] = []
    plan["planned_stages"] = list(STAGES)

    plan["status"] = "research_plan_created"
    plan["next_action"] = (
        "Collect independent evidence for each research question, "
        "record source URLs and dates, validate findings, and submit "
        "the resulting research report for review."
    )

    return json.dumps(plan, ensure_ascii=False, sort_keys=True)
