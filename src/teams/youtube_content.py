"""Governed, resumable YouTube content planning handler."""

from __future__ import annotations

import json
from typing import Any


SCHEMA_VERSION = 1
WORKFLOW = "youtube_content"

STAGES = (
    "topic_and_audience",
    "research_brief",
    "script_outline",
    "retention_review",
    "visual_production",
    "title_and_thumbnail",
    "quality_assurance",
    "human_approval",
)


class YouTubeRequestError(ValueError):
    """Raised when a YouTube workflow request is invalid."""


def parse_request(description: str) -> dict[str, Any]:
    """Parse and validate the versioned JSON request."""
    try:
        request = json.loads(description)
    except (TypeError, json.JSONDecodeError) as exc:
        raise YouTubeRequestError(
            "Task description must contain a valid JSON request."
        ) from exc

    if not isinstance(request, dict):
        raise YouTubeRequestError("Request must be a JSON object.")

    if request.get("schema_version") != SCHEMA_VERSION:
        raise YouTubeRequestError("Unsupported schema_version.")

    if request.get("workflow") != WORKFLOW:
        raise YouTubeRequestError("Unsupported workflow.")

    required = (
        "channel_goal",
        "topic",
        "target_audience",
        "target_duration_minutes",
        "output_language",
    )
    for field in required:
        if field not in request:
            raise YouTubeRequestError(f"Missing required field: {field}")

    for field in (
        "channel_goal",
        "topic",
        "target_audience",
        "output_language",
    ):
        value = request[field]
        if not isinstance(value, str) or not value.strip():
            raise YouTubeRequestError(
                f"{field} must be a non-empty string."
            )

    duration = request["target_duration_minutes"]
    if (
        isinstance(duration, bool)
        or not isinstance(duration, int)
        or not 1 <= duration <= 180
    ):
        raise YouTubeRequestError(
            "target_duration_minutes must be an integer from 1 to 180."
        )

    return request


def build_plan(request: dict[str, Any]) -> dict[str, Any]:
    """Build a production plan without inventing research or script facts."""
    duration = request["target_duration_minutes"]

    return {
        "workflow": WORKFLOW,
        "schema_version": SCHEMA_VERSION,
        "goal": request["channel_goal"].strip(),
        "topic": request["topic"].strip(),
        "target_audience": request["target_audience"].strip(),
        "target_duration_minutes": duration,
        "output_language": request["output_language"].strip(),
        "stages": [
            {
                "id": stage,
                "status": "pending",
            }
            for stage in STAGES
        ],
        "script_guidance": {
            "target_duration_minutes": duration,
            "research_required": True,
            "claims_must_be_verified": True,
            "unsupported_facts_allowed": False,
        },
        "governance": {
            "external_research": "not_performed",
            "external_ai_calls": "not_performed",
            "publishing": "requires_human_approval",
            "spending": "requires_human_approval",
            "external_messages": "requires_human_approval",
        },
    }


def _validate_research_result(result, topic):
    """Validate adapter output and persisted research before use."""
    from integrations.youtube_research_sources import (
        SourceIntegrationError,
        validate_https_url,
    )

    def invalid(message):
        raise YouTubeRequestError(f"Research result is invalid: {message}")

    def valid_url(value, field):
        try:
            validate_https_url(value)
        except SourceIntegrationError:
            invalid(f"{field} is not an acceptable HTTPS URL.")
        return value.strip()

    def optional_string(record, field, allow_none=False):
        if field not in record:
            return
        value = record[field]
        if allow_none and value is None:
            return
        if not isinstance(value, str):
            invalid(f"{field} must be a string.")

    if not isinstance(result, dict):
        invalid("expected an object.")

    try:
        json.dumps(result, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError):
        invalid("must contain only finite JSON-compatible values.")

    if (
        result.get("topic") != topic
        or result.get("status") != "research_collected"
        or result.get("verification_status") != "not_performed"
    ):
        invalid("topic or status fields do not match.")

    sources = result.get("sources")
    extracted = result.get("extracted_sources")
    if not isinstance(sources, list) or not isinstance(extracted, list):
        invalid("sources and extracted_sources must be lists.")
    if len(sources) > 5 or len(extracted) > 3:
        invalid("source or extraction limit exceeded.")
    if not sources:
        invalid("research requires at least one discovered source.")

    for field, expected in (
        ("discovered_count", len(sources)),
        ("extraction_attempt_count", len(extracted)),
    ):
        value = result.get(field)
        if type(value) is not int or value != expected:
            invalid(f"{field} does not match its records.")

    discovered_urls = set()
    for source in sources:
        if not isinstance(source, dict):
            invalid("each source must be an object.")
        title = source.get("title")
        if not isinstance(title, str) or not title.strip():
            invalid("each source needs a non-empty title.")
        url = valid_url(source.get("url"), "source.url")
        discovered_urls.add(url)
        for field in ("domain", "snippet", "search_provider", "evidence_status"):
            optional_string(source, field)
        optional_string(source, "published_date", allow_none=True)

    allowed_statuses = {
        "not_attempted", "content_extracted", "insufficient_content",
        "invalid_url", "request_failed", "extraction_error",
    }
    usable_count = 0

    for item in extracted:
        if not isinstance(item, dict):
            invalid("each extraction must be an object.")

        source_url = item.get("source_url", item.get("url"))
        source_url = valid_url(source_url, "extraction source URL")
        if discovered_urls and source_url not in discovered_urls:
            invalid("extraction URL does not match a discovered source.")

        text = item.get("extracted_text")
        length = item.get("content_length")
        status = item.get("fetch_status")
        evidence = item.get("evidence_status")

        if not isinstance(text, str):
            invalid("extracted_text must be a string.")
        if type(length) is not int or length < 0 or length != len(text):
            invalid("content_length does not match extracted_text.")
        if status not in allowed_statuses:
            invalid("fetch_status is not recognized.")

        if status == "content_extracted":
            if length < 200 or evidence != "extracted_unverified":
                invalid("successful extraction has invalid length or evidence status.")
            usable_count += 1
        elif evidence != "not_usable":
            invalid("unsuccessful extraction must be marked not_usable.")

        if status in {"not_attempted", "invalid_url", "request_failed"} and text:
            invalid("this extraction status must not contain text.")

        for field in ("page_title", "error_reason"):
            optional_string(item, field)
        optional_string(item, "published_date", allow_none=True)

    value = result.get("extracted_count")
    if type(value) is not int or value != usable_count:
        invalid("extracted_count does not match usable extraction records.")
    if usable_count < 1:
        invalid("research requires at least one usable extraction.")

    return result


def validate_research_result(result, topic):
    """Public validator for YouTube research results and handoffs."""
    return _validate_research_result(result, topic)


def youtube_content_handler(task, context, *, research_adapter=None) -> str:
    """Create or resume a YouTube plan with optional injected research."""
    if task.required_capabilities != ("team:youtube_content",):
        raise YouTubeRequestError(
            "YouTube handler accepts only team:youtube_content tasks."
        )

    if research_adapter is not None and not callable(
        getattr(research_adapter, "research", None)
    ):
        raise YouTubeRequestError("research_adapter must provide research(topic).")

    request = parse_request(task.description)
    plan = build_plan(request)
    topic = request["topic"].strip()

    checkpoint = context.latest_checkpoint()
    research_result = None
    completed = []

    if checkpoint is not None:
        payload = checkpoint.get("payload")

        if (
            not isinstance(payload, dict)
            or payload.get("workflow") != WORKFLOW
            or payload.get("schema_version") != SCHEMA_VERSION
            or payload.get("task_id") != task.task_id
            or not isinstance(payload.get("completed_stages"), list)
        ):
            raise YouTubeRequestError(
                "Existing checkpoint is invalid; refusing unsafe recovery."
            )

        previous_completed = payload["completed_stages"]
        if (
            any(
                not isinstance(stage, str) or stage not in STAGES
                for stage in previous_completed
            )
            or len(previous_completed) != len(set(previous_completed))
        ):
            raise YouTubeRequestError(
                "Checkpoint contains invalid or duplicate stages."
            )

        research_result = payload.get("research_result")
        if research_result is not None:
            research_result = _validate_research_result(
                research_result, topic
            )
            if "research_brief" not in previous_completed:
                raise YouTubeRequestError(
                    "Checkpoint contains research without a completed research stage."
                )
            completed = ["research_brief"]

    # Only the research adapter performs a real workflow stage. Planning
    # stages are not execution evidence and must not be checkpointed.
    if research_result is None and research_adapter is not None:
        research_result = _validate_research_result(
            research_adapter.research(topic), topic
        )
        completed = ["research_brief"]
        context.checkpoint({
            "workflow": WORKFLOW,
            "schema_version": SCHEMA_VERSION,
            "task_id": task.task_id,
            "completed_stages": list(completed),
            "research_result": research_result,
        })

    plan["completed_stages"] = list(completed)
    plan["planned_stages"] = list(STAGES)

    if research_result is not None:
        plan["research_brief"] = research_result
        for stage in plan["stages"]:
            if stage["id"] == "research_brief":
                stage["status"] = "research_collected"
        plan["governance"]["external_research"] = "collected_not_verified"

    plan["status"] = "plan_created"
    plan["next_action"] = (
        "Review research evidence and verify claims; assign script tasks; "
        "obtain human approval before publishing or spending."
    )

    return json.dumps(plan, ensure_ascii=False, sort_keys=True)

