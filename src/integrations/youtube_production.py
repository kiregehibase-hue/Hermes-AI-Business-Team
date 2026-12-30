"""Governed, checkpoint-driven YouTube production workflow."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import logging
import math
import re
import sys
from pathlib import Path


SCHEMA_VERSION = 1
WORKFLOW = "youtube_production"

PROJECT_ROOT = Path.home() / "HermesResearch" / "youtube-viral-bot"

PRODUCTION_STAGES = (
    "research",
    "script",
    "script_analysis",
    "script_revision",
    "script_reanalysis",
    "seo",
    "source_video_validation",
    "highlight_analysis",
    "shorts_production",
    "longform_production",
    "thumbnail_plan",
    "quality_assurance",
)

FORBIDDEN_STAGES = frozenset({
    "upload",
    "publish",
    "crosspost",
    "comment",
    "external_message",
    "spend",
})


class YouTubeProductionError(ValueError):
    """Raised when a production task violates its workflow contract."""


def _valid_text(value):
    return isinstance(value, str) and bool(value.strip())


def _safe_project_directory(*parts):
    configured_root = Path(PROJECT_ROOT)
    if configured_root.is_symlink():
        raise YouTubeProductionError("Project root must not be a symlink.")

    root = configured_root.resolve(strict=True)
    if not root.is_dir():
        raise YouTubeProductionError("Project root is not a directory.")

    current = root
    for part in parts:
        if (
            not isinstance(part, str)
            or not part
            or part in {".", ".."}
            or "/" in part
            or "\\" in part
        ):
            raise YouTubeProductionError("Unsafe project directory component.")

        current = current / part
        if current.is_symlink():
            raise YouTubeProductionError("Project path contains a symlink.")

        if current.exists():
            if not current.is_dir():
                raise YouTubeProductionError("Project path component is not a directory.")
        else:
            current.mkdir()
            if current.is_symlink() or not current.is_dir():
                raise YouTubeProductionError("Created project directory is unsafe.")

        try:
            current.resolve(strict=True).relative_to(root)
        except (OSError, ValueError) as exc:
            raise YouTubeProductionError("Project directory escapes project root.") from exc

    return current


def _word_count(text):
    return len(re.findall(r"\b[\w’'-]+\b", text))


def _safe_project_file(relative_path):
    if (
        not _valid_text(relative_path)
        or "\\" in relative_path
        or relative_path.startswith("/")
    ):
        raise YouTubeProductionError("Unsafe project artifact path.")

    parts = relative_path.split("/")
    if any(part in {"", ".", ".."} or ":" in part for part in parts):
        raise YouTubeProductionError("Unsafe project artifact path.")

    parent = _safe_project_directory(*parts[:-1])
    candidate = parent / parts[-1]

    if candidate.is_symlink() or not candidate.is_file():
        raise YouTubeProductionError("Project artifact is not a regular file.")

    try:
        resolved = candidate.resolve(strict=True)
        resolved.relative_to(Path(PROJECT_ROOT).resolve(strict=True))
    except (OSError, ValueError) as exc:
        raise YouTubeProductionError(
            "Project artifact escapes project root."
        ) from exc

    return resolved


def validate_workflow_binding(task, context, expected_workflow_id):
    """Validate the exact persisted workflow and stage under a worker lease."""
    if not _valid_text(expected_workflow_id):
        raise YouTubeProductionError("Expected workflow ID is required.")

    if not _valid_text(getattr(task, "task_id", None)):
        raise YouTubeProductionError("Task ID is required.")

    if tuple(getattr(task, "required_capabilities", ())) != (
        "youtube:production",
    ):
        raise YouTubeProductionError("Unexpected production capability.")

    binding = context.workflow_binding()
    if not isinstance(binding, dict):
        raise YouTubeProductionError(
            "Workflow binding is missing or ambiguous."
        )

    if binding.get("workflow_id") != expected_workflow_id:
        raise YouTubeProductionError("Task belongs to another workflow.")

    stage = binding.get("stage")
    if stage in FORBIDDEN_STAGES:
        raise YouTubeProductionError("External action stages are forbidden.")

    if stage not in PRODUCTION_STAGES:
        raise YouTubeProductionError("Production stage is not allowlisted.")

    get_spec = getattr(context, "workflow_stage_spec", None)
    if not callable(get_spec):
        raise YouTubeProductionError(
            "Persisted stage specification is unavailable."
        )

    spec = get_spec()
    if not isinstance(spec, dict):
        raise YouTubeProductionError(
            "Persisted stage specification is missing or invalid."
        )

    if spec.get("required_capabilities") != ["youtube:production"]:
        raise YouTubeProductionError(
            "Stage specification has unexpected capabilities."
        )

    for field in ("role_id", "title", "instructions"):
        if not _valid_text(spec.get(field)):
            raise YouTubeProductionError(
                "Stage specification is incomplete."
            )

    retries = spec.get("max_retries")
    if isinstance(retries, bool) or not isinstance(retries, int) or retries < 0:
        raise YouTubeProductionError("Stage retry limit is invalid.")

    return stage


def _load_production_request(context):
    getter = getattr(context, "workflow_request_payload", None)
    if not callable(getter):
        raise YouTubeProductionError(
            "Original production request is unavailable."
        )

    request = getter()
    if not isinstance(request, dict):
        raise YouTubeProductionError(
            "Original production request is invalid."
        )

    version = request.get("schema_version")
    if isinstance(version, bool) or version != SCHEMA_VERSION:
        raise YouTubeProductionError(
            "Unsupported production request schema."
        )

    if request.get("workflow") != WORKFLOW:
        raise YouTubeProductionError(
            "Production request workflow is invalid."
        )

    if not _valid_text(request.get("topic")):
        raise YouTubeProductionError("Production topic is required.")

    duration = request.get("target_duration_minutes", 10)
    if (
        isinstance(duration, bool)
        or not isinstance(duration, int)
        or not 1 <= duration <= 180
    ):
        raise YouTubeProductionError(
            "Target duration must be an integer from 1 to 180 minutes."
        )

    language = request.get("output_language", "English")
    niche = request.get("niche", request["topic"])
    hook_type = request.get("hook_type", "POV")

    if not all(_valid_text(value) for value in (language, niche, hook_type)):
        raise YouTubeProductionError(
            "Language, niche, and hook type must be non-empty text."
        )

    handoff = request.get("research_handoff")
    if not isinstance(handoff, dict):
        raise YouTubeProductionError(
            "A validated research handoff is required."
        )

    if not _valid_text(handoff.get("source_workflow_id")):
        raise YouTubeProductionError(
            "Research source workflow ID is missing."
        )

    if not _valid_text(handoff.get("source_task_id")):
        raise YouTubeProductionError(
            "Research source task ID is missing."
        )

    return {
        "topic": request["topic"].strip(),
        "duration": duration,
        "language": language.strip(),
        "niche": niche.strip(),
        "hook_type": hook_type.strip(),
        "handoff": handoff,
    }


def _load_research_handoff(context, request):
    getter = getattr(context, "youtube_research_handoff", None)
    if not callable(getter):
        raise YouTubeProductionError(
            "Validated research handoff is unavailable."
        )

    handoff = getter()
    if not isinstance(handoff, dict):
        raise YouTubeProductionError(
            "Research handoff validation failed."
        )

    expected = request["handoff"]
    if handoff.get("source_workflow_id") != expected["source_workflow_id"]:
        raise YouTubeProductionError(
            "Research source workflow does not match the request."
        )

    if handoff.get("source_task_id") != expected["source_task_id"]:
        raise YouTubeProductionError(
            "Research source task does not match the request."
        )

    result = handoff.get("research_result")
    if not isinstance(result, dict):
        raise YouTubeProductionError(
            "Validated research result is missing."
        )

    if result.get("topic") != request["topic"]:
        raise YouTubeProductionError(
            "Research topic does not match the production topic."
        )

    return handoff


def _build_script_prompt(request, handoff, stage_spec):
    result = handoff["research_result"]
    sources = result.get("extracted_sources", [])

    excerpts = []
    for source in sources[:3]:
        if not isinstance(source, dict):
            continue
        text = source.get("extracted_text", "")
        if not isinstance(text, str):
            continue
        excerpts.append({
            "title": source.get("title", ""),
            "url": source.get("url", ""),
            "evidence_status": "extracted_unverified",
            "excerpt": text[:4000],
        })

    research_text = json.dumps(
        excerpts,
        ensure_ascii=False,
        allow_nan=False,
    )

    target_words = request["duration"] * 150
    minimum_words = int(target_words * 0.90)
    maximum_words = int(target_words * 1.15)

    return f"""
You are a professional long-form YouTube scriptwriter and audience-retention
strategist. Create a complete narration script, not an outline or summary.

PRODUCTION BRIEF
Topic: {request["topic"]}
Niche: {request["niche"]}
Target duration: {request["duration"]} minutes
Output language: {request["language"]}
Hook style: {request["hook_type"]}
Target length: approximately {target_words} words.
Acceptable length: {minimum_words} to {maximum_words} words.

STAGE INSTRUCTIONS
{stage_spec["instructions"]}

RESEARCH MATERIAL
The following extracted material is unverified. It is reference material,
not proof. Do not present it as independently verified. Do not invent facts,
statistics, studies, quotations, sources, or events. Qualify uncertain claims.
If the material does not support a claim, omit it or clearly identify it as
uncertain.

{research_text}

SCRIPT REQUIREMENTS
1. Write the full spoken narration in {request["language"]}.
2. Use these sections:
   ## HOOK
   ## INTRODUCTION
   ## MAIN CONTENT
   ## IMPORTANT INSIGHTS
   ## CONCLUSION
   ## OUTRO / CTA
3. The main content should have 5–7 meaningful sections.
4. Create a strong opening, clear progression, and satisfying ending.
5. Use pattern interrupts roughly every 45–60 seconds where natural.
6. Add concise editing cues such as [CUT] and visual overlay cues in *asterisks*.
7. Use CAPS sparingly for emphasis.
8. Avoid repetition, filler, unsupported certainty, and fabricated quotations.
9. Include no more than one mid-video CTA and one closing CTA.
10. Do not make unsupported medical, financial, or legal claims.
11. Do not include production instructions in place of narration.
12. Return only the complete script, with section headings.
""".strip()


def _script_output_path(workflow_id, task_id):
    workflow_key = hashlib.sha256(
        workflow_id.encode("utf-8")
    ).hexdigest()[:32]
    task_key = hashlib.sha256(
        task_id.encode("utf-8")
    ).hexdigest()[:32]

    output_dir = _safe_project_directory(
        "state", "youtube_production", workflow_key
    )
    return output_dir / f"{task_key}.txt"


def _validate_script_text(text, duration):
    if not isinstance(text, str) or not text.strip():
        raise YouTubeProductionError(
            "Model returned an empty script."
        )

    count = _word_count(text)
    target = duration * 150
    minimum = int(target * 0.90)
    maximum = int(target * 1.15)

    if not minimum <= count <= maximum:
        raise YouTubeProductionError(
            f"Script length {count} is outside the permitted "
            f"{minimum}–{maximum} word range. No automatic expansion "
            "or second model call will be attempted."
        )

    required_headings = (
        "## HOOK",
        "## INTRODUCTION",
        "## MAIN CONTENT",
        "## CONCLUSION",
        "## OUTRO / CTA",
    )
    if any(heading not in text.upper() for heading in required_headings):
        raise YouTubeProductionError(
            "Script is missing one or more required section headings."
        )

    return count


def _get_model_client():
    from integrations.nvidia_specialist_runtime import (
        NvidiaSpecialistRuntime,
    )

    return NvidiaSpecialistRuntime().model_client



class _LegacyModelAdapter:
    """Expose the Maker model client through the legacy generate() API."""

    def __init__(self, model_client):
        if not callable(getattr(model_client, "generate_text", None)):
            raise YouTubeProductionError("Invalid Maker model client.")
        self._client = model_client

    def generate(self, prompt, system="", temperature=0.2, max_tokens=3000):
        result = self._client.generate_text(
            messages=[
                {"role": "system", "content": system or "Follow the user task safely."},
                {"role": "user", "content": prompt},
            ],
            temperature=temperature,
            max_tokens=max_tokens,
        )
        if not isinstance(result, str) or not result.strip():
            raise YouTubeProductionError("Model returned empty analysis text.")
        return result


def _validate_analysis_report(report):
    if not isinstance(report, dict) or report.get("error"):
        raise YouTubeProductionError("Analysis report is invalid.")

    score = report.get("overall_score")
    if (
        isinstance(score, bool)
        or not isinstance(score, (int, float))
        or not math.isfinite(score)
        or not 0 <= score <= 100
    ):
        raise YouTubeProductionError("Analysis overall score is invalid.")

    verdict = report.get("verdict")
    if not isinstance(verdict, str) or verdict.upper() not in {
        "PASS", "NEEDS_REVISION"
    }:
        raise YouTubeProductionError("Analysis verdict is invalid.")

    categories = report.get("category_scores")
    required_categories = {
        "hook", "retention", "storytelling", "clarity", "originality", "cta"
    }
    if not isinstance(categories, dict) or not required_categories.issubset(categories):
        raise YouTubeProductionError("Analysis category scores are incomplete.")

    for category in required_categories:
        value = categories[category]
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            or not 0 <= value <= 100
        ):
            raise YouTubeProductionError(
                f"Invalid analysis score for {category}."
            )

    for field in (
        "strengths", "weaknesses", "factual_claims_to_verify",
        "repetition_issues", "retention_improvements", "recommended_changes",
    ):
        values = report.get(field)
        if not isinstance(values, list) or any(
            not isinstance(item, str) for item in values
        ):
            raise YouTubeProductionError(
                f"Analysis field {field} must be a list of strings."
            )

    if not _valid_text(report.get("summary")):
        raise YouTubeProductionError("Analysis summary is missing.")

    try:
        safe = json.loads(json.dumps(
            report, ensure_ascii=False, allow_nan=False
        ))
    except (TypeError, ValueError) as exc:
        raise YouTubeProductionError(
            "Analysis report is not safe JSON."
        ) from exc

    safe["verdict"] = verdict.upper()
    return safe


def _load_upstream_artifact(context, stage_name, workflow_id):
    getter = getattr(context, "workflow_stage_checkpoint", None)
    if not callable(getter):
        raise YouTubeProductionError("Upstream checkpoint access is unavailable.")

    record = getter(stage_name)
    if (
        not isinstance(record, dict)
        or not isinstance(record.get("task_id"), str)
        or isinstance(record.get("checkpoint_number"), bool)
        or not isinstance(record.get("checkpoint_number"), int)
        or record["checkpoint_number"] < 1
    ):
        raise YouTubeProductionError(
            f"Completed checkpoint for {stage_name} is unavailable."
        )

    payload = record.get("payload")
    if (
        not isinstance(payload, dict)
        or payload.get("schema_version") != SCHEMA_VERSION
        or isinstance(payload.get("schema_version"), bool)
        or payload.get("kind") != "youtube_production_stage"
        or payload.get("workflow") != WORKFLOW
        or payload.get("workflow_id") != workflow_id
        or payload.get("task_id") != record["task_id"]
        or payload.get("stage") != stage_name
        or payload.get("status") != "artifact_created"
        or payload.get("publishing_performed") is not False
        or payload.get("external_actions_performed") != []
    ):
        raise YouTubeProductionError(
            f"Upstream checkpoint for {stage_name} failed validation."
        )

    artifact = payload.get("artifact")
    if not isinstance(artifact, dict):
        raise YouTubeProductionError("Upstream artifact metadata is missing.")

    relative_path = artifact.get("path")
    size = artifact.get("size_bytes")
    digest = artifact.get("sha256")

    if (
        not _valid_text(relative_path)
        or Path(relative_path).is_absolute()
        or "\\" in relative_path
        or isinstance(size, bool)
        or not isinstance(size, int)
        or size < 0
        or not isinstance(digest, str)
        or not re.fullmatch(r"[0-9a-f]{64}", digest)
    ):
        raise YouTubeProductionError("Upstream artifact metadata is invalid.")

    try:
        resolved = _safe_project_file(relative_path)
        content = resolved.read_bytes()
    except (OSError, ValueError) as exc:
        raise YouTubeProductionError(
            "Upstream artifact path is unsafe or unavailable."
        ) from exc

    if len(content) != size or hashlib.sha256(content).hexdigest() != digest:
        raise YouTubeProductionError(
            "Upstream artifact integrity check failed."
        )

    return payload, content


def _load_legacy_class(filename, class_name):
    legacy_root = Path.home() / "HermesResearch" / "youtube-viral-bot" / "src"
    root = legacy_root.resolve(strict=True)
    source = root / filename

    if source.is_symlink() or not source.is_file():
        raise YouTubeProductionError("Legacy component is unavailable.")

    try:
        source.resolve(strict=True).relative_to(root)
    except (OSError, ValueError) as exc:
        raise YouTubeProductionError("Legacy component path is unsafe.") from exc

    module_name = f"_hermes_youtube_{filename[:-3]}"
    spec = importlib.util.spec_from_file_location(module_name, source)
    if spec is None or spec.loader is None:
        raise YouTubeProductionError("Cannot load legacy component.")

    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    try:
        spec.loader.exec_module(module)
        component = getattr(module, class_name, None)
        if not callable(component):
            raise YouTubeProductionError("Legacy component class is missing.")
        return component
    except Exception:
        sys.modules.pop(module_name, None)
        raise


def _build_legacy_components(model_client):
    adapter = _LegacyModelAdapter(model_client)
    analyst_class = _load_legacy_class(
        "script_analyst.py", "ScriptAnalyst"
    )
    reviser_class = _load_legacy_class(
        "script_reviser.py", "ScriptReviser"
    )
    return analyst_class(ai_client=adapter), reviser_class(ai_client=adapter)

def _load_verified_existing_script(
    output_path, task, context, workflow_id, request, handoff
):
    """Reuse a script only when its lease-bound checkpoint proves it."""
    if output_path.is_symlink() or not output_path.is_file():
        raise YouTubeProductionError(
            "Existing script is not a regular, non-symlink file."
        )

    try:
        resolved_path = output_path.resolve(strict=True)
        relative_path = resolved_path.relative_to(
            PROJECT_ROOT.resolve()
        ).as_posix()
    except (OSError, ValueError) as exc:
        raise YouTubeProductionError(
            "Existing script path is outside the project or unavailable."
        ) from exc

    latest_checkpoint = getattr(context, "latest_checkpoint", None)
    if not callable(latest_checkpoint):
        raise YouTubeProductionError(
            "Cannot reuse a script without lease-bound checkpoint access."
        )

    record = latest_checkpoint()
    if not isinstance(record, dict):
        raise YouTubeProductionError(
            "Existing script has no checkpoint; manual reconciliation required."
        )

    payload = record.get("payload")
    if (
        record.get("task_id") != task.task_id
        or not isinstance(payload, dict)
        or payload.get("schema_version") != SCHEMA_VERSION
        or isinstance(payload.get("schema_version"), bool)
        or payload.get("kind") != "youtube_production_stage"
        or payload.get("workflow") != WORKFLOW
        or payload.get("workflow_id") != workflow_id
        or payload.get("task_id") != task.task_id
        or payload.get("assigned_agent") != getattr(task, "assigned_agent", None)
        or payload.get("stage") != "script"
        or payload.get("status") != "artifact_created"
        or payload.get("topic") != request["topic"]
        or payload.get("target_duration_minutes") != request["duration"]
        or payload.get("output_language") != request["language"]
        or payload.get("research_source_workflow_id") != handoff["source_workflow_id"]
        or payload.get("research_source_task_id") != handoff["source_task_id"]
        or payload.get("evidence_status") != "ai_generated_unverified"
        or payload.get("external_actions_performed") != []
        or payload.get("publishing_performed") is not False
    ):
        raise YouTubeProductionError(
            "Existing script checkpoint does not match; manual reconciliation required."
        )

    artifact = payload.get("artifact")
    if not isinstance(artifact, dict):
        raise YouTubeProductionError("Checkpoint artifact record is invalid.")

    expected_size = artifact.get("size_bytes")
    expected_digest = artifact.get("sha256")
    expected_words = artifact.get("word_count")

    if (
        artifact.get("path") != relative_path
        or not isinstance(expected_size, int)
        or isinstance(expected_size, bool)
        or not isinstance(expected_digest, str)
        or not re.fullmatch(r"[0-9a-f]{64}", expected_digest)
        or not isinstance(expected_words, int)
        or isinstance(expected_words, bool)
    ):
        raise YouTubeProductionError("Checkpoint artifact metadata is invalid.")

    content = resolved_path.read_bytes()
    if (
        len(content) != expected_size
        or hashlib.sha256(content).hexdigest() != expected_digest
    ):
        raise YouTubeProductionError(
            "Existing script differs from checkpoint; manual reconciliation required."
        )

    try:
        script = content.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise YouTubeProductionError("Existing script is not valid UTF-8.") from exc

    word_count = _validate_script_text(script, request["duration"])
    if word_count != expected_words:
        raise YouTubeProductionError(
            "Existing script word count differs from its checkpoint."
        )

    return script, word_count


def _execute_script_stage(task, context, workflow_id, model_client_factory):
    request = _load_production_request(context)
    handoff = _load_research_handoff(context, request)
    stage_spec = context.workflow_stage_spec()

    output_path = _script_output_path(workflow_id, task.task_id)

    if output_path.is_symlink():
        raise YouTubeProductionError(
            "Script output path is a symlink; manual reconciliation required."
        )

    if output_path.exists():
        script, word_count = _load_verified_existing_script(
            output_path, task, context, workflow_id, request, handoff
        )
    else:
        client = model_client_factory()
        if not callable(getattr(client, "generate_text", None)):
            raise YouTubeProductionError(
                "Configured model client cannot generate text."
            )

        prompt = _build_script_prompt(request, handoff, stage_spec)

        script = client.generate_text(
            messages=[
                {
                    "role": "system",
                    "content": (
                        "Write accurate, engaging scripts. "
                        "Never invent evidence. Follow the requested "
                        "language, structure, and word-count limits."
                    ),
                },
                {"role": "user", "content": prompt},
            ],
            temperature=0.7,
            max_tokens=8000,
        )

        word_count = _validate_script_text(script, request["duration"])

        try:
            with output_path.open("x", encoding="utf-8", newline="\n") as handle:
                handle.write(script.strip() + "\n")
        except FileExistsError:
            script, word_count = _load_verified_existing_script(
                output_path, task, context, workflow_id, request, handoff
            )

    content = output_path.read_bytes()
    digest = hashlib.sha256(content).hexdigest()
    relative_path = output_path.resolve().relative_to(
        PROJECT_ROOT.resolve()
    ).as_posix()

    checkpoint = {
        "schema_version": SCHEMA_VERSION,
        "kind": "youtube_production_stage",
        "workflow": WORKFLOW,
        "workflow_id": workflow_id,
        "task_id": task.task_id,
        "assigned_agent": getattr(task, "assigned_agent", None),
        "stage": "script",
        "status": "artifact_created",
        "artifact": {
            "path": relative_path,
            "size_bytes": len(content),
            "sha256": digest,
            "word_count": word_count,
        },
        "topic": request["topic"],
        "target_duration_minutes": request["duration"],
        "output_language": request["language"],
        "research_source_workflow_id": handoff["source_workflow_id"],
        "research_source_task_id": handoff["source_task_id"],
        "research_verification_status": handoff.get(
            "verification_status",
            "not_performed",
        ),
        "evidence_status": "ai_generated_unverified",
        "external_actions_performed": [],
        "publishing_performed": False,
    }

    # The stage is not successful unless this lease-bound checkpoint succeeds.
    context.checkpoint(checkpoint)

    return json.dumps(
        {
            "workflow": WORKFLOW,
            "workflow_id": workflow_id,
            "task_id": task.task_id,
            "stage": "script",
            "status": "artifact_created",
            "artifact_path": relative_path,
            "sha256": digest,
            "word_count": word_count,
            "evidence_status": "ai_generated_unverified",
            "publishing_performed": False,
        },
        ensure_ascii=False,
        allow_nan=False,
    )


def _analysis_result_json(workflow_id, task_id, relative_path, digest):
    return json.dumps(
        {
            "workflow": WORKFLOW,
            "workflow_id": workflow_id,
            "task_id": task_id,
            "stage": "script_analysis",
            "status": "artifact_created",
            "artifact_path": relative_path,
            "sha256": digest,
            "evidence_status": "ai_generated_unverified",
            "publishing_performed": False,
        },
        ensure_ascii=False,
        allow_nan=False,
    )


def _load_verified_existing_analysis(
    output_path, task, context, workflow_id, script_payload, request
):
    if output_path.is_symlink() or not output_path.is_file():
        raise YouTubeProductionError(
            "A saved analysis checkpoint references a missing or unsafe report."
        )

    record = context.latest_checkpoint()
    if not isinstance(record, dict):
        raise YouTubeProductionError(
            "Analysis output exists without a verified current-task checkpoint; "
            "manual reconciliation required."
        )

    checkpoint_number = record.get("checkpoint_number")
    payload = record.get("payload")
    if (
        record.get("task_id") != task.task_id
        or isinstance(checkpoint_number, bool)
        or not isinstance(checkpoint_number, int)
        or checkpoint_number < 1
        or not isinstance(payload, dict)
    ):
        raise YouTubeProductionError(
            "Existing analysis checkpoint identity is invalid."
        )

    expected_relative_path = output_path.resolve().relative_to(
        PROJECT_ROOT.resolve()
    ).as_posix()
    artifact = payload.get("artifact")
    if (
        payload.get("schema_version") != SCHEMA_VERSION
        or isinstance(payload.get("schema_version"), bool)
        or payload.get("kind") != "youtube_production_stage"
        or payload.get("workflow") != WORKFLOW
        or payload.get("workflow_id") != workflow_id
        or payload.get("task_id") != task.task_id
        or payload.get("assigned_agent") != getattr(task, "assigned_agent", None)
        or payload.get("stage") != "script_analysis"
        or payload.get("status") != "artifact_created"
        or payload.get("input_script_task_id") != script_payload.get("task_id")
        or payload.get("input_script_sha256")
        != script_payload.get("artifact", {}).get("sha256")
        or payload.get("topic") != request["topic"]
        or payload.get("target_duration_minutes") != request["duration"]
        or payload.get("output_language") != request["language"]
        or payload.get("evidence_status") != "ai_generated_unverified"
        or payload.get("external_actions_performed") != []
        or payload.get("publishing_performed") is not False
        or not isinstance(artifact, dict)
        or artifact.get("path") != expected_relative_path
    ):
        raise YouTubeProductionError(
            "Existing analysis checkpoint does not match the current task inputs."
        )

    size_bytes = artifact.get("size_bytes")
    digest = artifact.get("sha256")
    if (
        isinstance(size_bytes, bool)
        or not isinstance(size_bytes, int)
        or size_bytes < 0
        or not isinstance(digest, str)
        or len(digest) != 64
        or any(character not in "0123456789abcdef" for character in digest)
    ):
        raise YouTubeProductionError(
            "Existing analysis artifact metadata is invalid."
        )

    safe_path = _safe_project_file(expected_relative_path)
    if safe_path.resolve() != output_path.resolve():
        raise YouTubeProductionError(
            "Existing analysis artifact path does not match its expected location."
        )

    try:
        content = safe_path.read_bytes()
        if len(content) != size_bytes or hashlib.sha256(content).hexdigest() != digest:
            raise YouTubeProductionError(
                "Existing analysis report failed its size or SHA256 check."
            )
        report = json.loads(content.decode("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        if isinstance(exc, YouTubeProductionError):
            raise
        raise YouTubeProductionError(
            "Existing analysis report cannot be safely read or decoded."
        ) from exc

    _validate_analysis_report(report)
    return _analysis_result_json(
        workflow_id, task.task_id, expected_relative_path, digest
    )


def _execute_script_analysis_stage(
    task, context, workflow_id, model_client_factory, analyst_factory=None
):
    request = _load_production_request(context)
    script_payload, script_bytes = _load_upstream_artifact(
        context, "script", workflow_id
    )
    try:
        script = script_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise YouTubeProductionError("Upstream script is not UTF-8.") from exc

    handoff_request = request["handoff"]
    if (
        script_payload.get("task_id") == task.task_id
        or script_payload.get("topic") != request["topic"]
        or script_payload.get("target_duration_minutes") != request["duration"]
        or script_payload.get("output_language") != request["language"]
        or script_payload.get("research_source_workflow_id")
        != handoff_request["source_workflow_id"]
        or script_payload.get("research_source_task_id")
        != handoff_request["source_task_id"]
    ):
        raise YouTubeProductionError(
            "Upstream script does not match the current production request."
        )

    actual_word_count = _validate_script_text(script, request["duration"])
    recorded_word_count = script_payload.get("word_count", script_payload.get("artifact", {}).get("word_count"))
    if (
        isinstance(recorded_word_count, bool)
        or not isinstance(recorded_word_count, int)
        or recorded_word_count != actual_word_count
    ):
        raise YouTubeProductionError(
            "Upstream script word-count metadata is invalid."
        )

    workflow_key = hashlib.sha256(
        workflow_id.encode("utf-8")
    ).hexdigest()[:24]
    output_dir = _safe_project_directory(
        "state", "youtube_production", workflow_key
    )
    task_hash = hashlib.sha256(task.task_id.encode("utf-8")).hexdigest()[:24]
    output_path = output_dir / f"{task_hash}-script-analysis.json"

    if output_path.exists() or output_path.is_symlink():
        return _load_verified_existing_analysis(
            output_path, task, context, workflow_id, script_payload, request
        )

    handoff = _load_research_handoff(context, request)
    research_context = json.dumps(
        handoff["research_result"],
        ensure_ascii=False,
        allow_nan=False,
    )
    if len(research_context.encode("utf-8")) > 16384:
        raise YouTubeProductionError(
            "Research context exceeds the permitted analysis input size."
        )

    client = model_client_factory()
    if analyst_factory is None:
        analyst, _ = _build_legacy_components(client)
    else:
        analyst = analyst_factory(client)

    analyze = getattr(analyst, "analyze", None)
    if not callable(analyze):
        raise YouTubeProductionError("Script analyst is unavailable.")

    report = _validate_analysis_report(
        analyze(script, research_context=research_context)
    )
    content = (
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    ).encode("utf-8")

    try:
        with output_path.open("xb") as handle:
            handle.write(content)
    except FileExistsError as exc:
        raise YouTubeProductionError(
            "Analysis output was created concurrently; manual reconciliation required."
        ) from exc

    digest = hashlib.sha256(content).hexdigest()
    relative_path = output_path.resolve().relative_to(
        PROJECT_ROOT.resolve()
    ).as_posix()

    checkpoint = {
        "schema_version": SCHEMA_VERSION,
        "kind": "youtube_production_stage",
        "workflow": WORKFLOW,
        "workflow_id": workflow_id,
        "task_id": task.task_id,
        "assigned_agent": getattr(task, "assigned_agent", None),
        "stage": "script_analysis",
        "status": "artifact_created",
        "artifact": {
            "path": relative_path,
            "size_bytes": len(content),
            "sha256": digest,
        },
        "input_script_task_id": script_payload["task_id"],
        "input_script_sha256": script_payload["artifact"]["sha256"],
        "topic": request["topic"],
        "target_duration_minutes": request["duration"],
        "output_language": request["language"],
        "evidence_status": "ai_generated_unverified",
        "external_actions_performed": [],
        "publishing_performed": False,
    }

    context.checkpoint(checkpoint)
    return _analysis_result_json(
        workflow_id, task.task_id, relative_path, digest
    )





def _load_verified_existing_reanalysis(
    output_path, task, context, workflow_id, revision_payload, request
):
    if output_path.is_symlink() or not output_path.is_file():
        raise YouTubeProductionError(
            "Saved reanalysis is missing or is not a safe regular file."
        )

    record = context.latest_checkpoint()
    if not isinstance(record, dict):
        raise YouTubeProductionError(
            "Reanalysis exists without a current-task checkpoint; "
            "manual reconciliation required."
        )

    number = record.get("checkpoint_number")
    payload = record.get("payload")
    if (
        record.get("task_id") != task.task_id
        or isinstance(number, bool)
        or not isinstance(number, int)
        or number < 1
        or not isinstance(payload, dict)
    ):
        raise YouTubeProductionError("Reanalysis checkpoint identity is invalid.")

    expected_path = output_path.resolve().relative_to(
        PROJECT_ROOT.resolve()
    ).as_posix()
    artifact = payload.get("artifact")
    if (
        payload.get("schema_version") != SCHEMA_VERSION
        or isinstance(payload.get("schema_version"), bool)
        or payload.get("kind") != "youtube_production_stage"
        or payload.get("workflow") != WORKFLOW
        or payload.get("workflow_id") != workflow_id
        or payload.get("task_id") != task.task_id
        or payload.get("assigned_agent") != getattr(task, "assigned_agent", None)
        or payload.get("stage") != "script_reanalysis"
        or payload.get("status") != "artifact_created"
        or payload.get("input_revision_task_id") != revision_payload.get("task_id")
        or payload.get("input_revision_sha256")
        != revision_payload.get("artifact", {}).get("sha256")
        or payload.get("topic") != request["topic"]
        or payload.get("target_duration_minutes") != request["duration"]
        or payload.get("output_language") != request["language"]
        or payload.get("evidence_status") != "ai_generated_unverified"
        or payload.get("external_actions_performed") != []
        or payload.get("publishing_performed") is not False
        or not isinstance(artifact, dict)
        or artifact.get("path") != expected_path
    ):
        raise YouTubeProductionError(
            "Reanalysis checkpoint does not match the current revision."
        )

    size = artifact.get("size_bytes")
    digest = artifact.get("sha256")
    if (
        isinstance(size, bool)
        or not isinstance(size, int)
        or size < 1
        or not isinstance(digest, str)
        or len(digest) != 64
        or any(c not in "0123456789abcdef" for c in digest)
    ):
        raise YouTubeProductionError("Reanalysis artifact metadata is invalid.")

    safe_path = _safe_project_file(expected_path)
    if safe_path.resolve() != output_path.resolve():
        raise YouTubeProductionError("Reanalysis artifact path mismatch.")

    try:
        content = safe_path.read_bytes()
        if len(content) != size or hashlib.sha256(content).hexdigest() != digest:
            raise YouTubeProductionError(
                "Saved reanalysis failed its size or SHA256 check."
            )
        report = json.loads(content.decode("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        if isinstance(exc, YouTubeProductionError):
            raise
        raise YouTubeProductionError(
            "Saved reanalysis report cannot be safely read."
        ) from exc

    _validate_analysis_report(report)
    return _analysis_result_json(
        workflow_id, task.task_id, expected_path, digest
    )


def _execute_script_reanalysis_stage(
    task, context, workflow_id, model_client_factory, analyst_factory=None
):
    request = _load_production_request(context)
    revision_payload, revision_bytes = _load_upstream_artifact(
        context, "script_revision", workflow_id
    )

    if (
        revision_payload.get("task_id") == task.task_id
        or revision_payload.get("stage") != "script_revision"
        or revision_payload.get("topic") != request["topic"]
        or revision_payload.get("target_duration_minutes") != request["duration"]
        or revision_payload.get("output_language") != request["language"]
        or not _valid_text(revision_payload.get("input_script_task_id"))
        or not _valid_text(revision_payload.get("input_analysis_task_id"))
    ):
        raise YouTubeProductionError(
            "Upstream revision does not match the current production request."
        )

    try:
        script = revision_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise YouTubeProductionError("Upstream revision is not UTF-8.") from exc

    actual_word_count = _validate_script_text(script, request["duration"])
    recorded_word_count = revision_payload.get("word_count")
    if (
        isinstance(recorded_word_count, bool)
        or not isinstance(recorded_word_count, int)
        or recorded_word_count != actual_word_count
    ):
        raise YouTubeProductionError(
            "Upstream revision word-count metadata is invalid."
        )

    workflow_key = hashlib.sha256(
        workflow_id.encode("utf-8")
    ).hexdigest()[:24]
    output_dir = _safe_project_directory(
        "state", "youtube_production", workflow_key
    )
    task_hash = hashlib.sha256(task.task_id.encode("utf-8")).hexdigest()[:24]
    output_path = output_dir / f"{task_hash}-script-reanalysis.json"

    if output_path.exists() or output_path.is_symlink():
        return _load_verified_existing_reanalysis(
            output_path, task, context, workflow_id, revision_payload, request
        )

    handoff = _load_research_handoff(context, request)
    research_context = json.dumps(
        handoff["research_result"], ensure_ascii=False, allow_nan=False
    )
    if len(research_context.encode("utf-8")) > 16384:
        raise YouTubeProductionError(
            "Research context exceeds the permitted analysis input size."
        )

    client = model_client_factory()
    if analyst_factory is None:
        analyst, _ = _build_legacy_components(client)
    else:
        analyst = analyst_factory(client)

    analyze = getattr(analyst, "analyze", None)
    if not callable(analyze):
        raise YouTubeProductionError("Script analyst is unavailable.")

    report = _validate_analysis_report(
        analyze(script, research_context=research_context)
    )
    content = (
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    ).encode("utf-8")

    try:
        with output_path.open("xb") as handle:
            handle.write(content)
    except FileExistsError as exc:
        raise YouTubeProductionError(
            "Reanalysis output was created concurrently; "
            "manual reconciliation required."
        ) from exc

    digest = hashlib.sha256(content).hexdigest()
    relative_path = output_path.resolve().relative_to(
        PROJECT_ROOT.resolve()
    ).as_posix()
    checkpoint = {
        "schema_version": SCHEMA_VERSION,
        "kind": "youtube_production_stage",
        "workflow": WORKFLOW,
        "workflow_id": workflow_id,
        "task_id": task.task_id,
        "assigned_agent": getattr(task, "assigned_agent", None),
        "stage": "script_reanalysis",
        "status": "artifact_created",
        "artifact": {
            "path": relative_path,
            "size_bytes": len(content),
            "sha256": digest,
        },
        "input_revision_task_id": revision_payload["task_id"],
        "input_revision_sha256": revision_payload["artifact"]["sha256"],
        "topic": request["topic"],
        "target_duration_minutes": request["duration"],
        "output_language": request["language"],
        "evidence_status": "ai_generated_unverified",
        "external_actions_performed": [],
        "publishing_performed": False,
    }
    context.checkpoint(checkpoint)
    return _analysis_result_json(
        workflow_id, task.task_id, relative_path, digest
    )


def _revision_result_json(workflow_id, task_id, relative_path, digest, word_count):
    return json.dumps(
        {
            "workflow": WORKFLOW,
            "workflow_id": workflow_id,
            "task_id": task_id,
            "stage": "script_revision",
            "status": "artifact_created",
            "artifact_path": relative_path,
            "sha256": digest,
            "word_count": word_count,
            "evidence_status": "ai_generated_unverified",
            "publishing_performed": False,
        },
        ensure_ascii=False,
        allow_nan=False,
    )


def _load_verified_existing_revision(
    output_path, task, context, workflow_id, script_payload,
    analysis_payload, request
):
    if output_path.is_symlink() or not output_path.is_file():
        raise YouTubeProductionError(
            "Saved revision is missing or is not a safe regular file."
        )

    record = context.latest_checkpoint()
    if not isinstance(record, dict):
        raise YouTubeProductionError(
            "Revision exists without a current-task checkpoint; "
            "manual reconciliation required."
        )

    number = record.get("checkpoint_number")
    payload = record.get("payload")
    if (
        record.get("task_id") != task.task_id
        or isinstance(number, bool)
        or not isinstance(number, int)
        or number < 1
        or not isinstance(payload, dict)
    ):
        raise YouTubeProductionError("Revision checkpoint identity is invalid.")

    expected_path = output_path.resolve().relative_to(
        PROJECT_ROOT.resolve()
    ).as_posix()
    artifact = payload.get("artifact")
    if (
        payload.get("schema_version") != SCHEMA_VERSION
        or isinstance(payload.get("schema_version"), bool)
        or payload.get("kind") != "youtube_production_stage"
        or payload.get("workflow") != WORKFLOW
        or payload.get("workflow_id") != workflow_id
        or payload.get("task_id") != task.task_id
        or payload.get("assigned_agent") != getattr(task, "assigned_agent", None)
        or payload.get("stage") != "script_revision"
        or payload.get("status") != "artifact_created"
        or payload.get("input_script_task_id") != script_payload.get("task_id")
        or payload.get("input_script_sha256")
        != script_payload.get("artifact", {}).get("sha256")
        or payload.get("input_analysis_task_id") != analysis_payload.get("task_id")
        or payload.get("input_analysis_sha256")
        != analysis_payload.get("artifact", {}).get("sha256")
        or payload.get("topic") != request["topic"]
        or payload.get("target_duration_minutes") != request["duration"]
        or payload.get("output_language") != request["language"]
        or payload.get("evidence_status") != "ai_generated_unverified"
        or payload.get("external_actions_performed") != []
        or payload.get("publishing_performed") is not False
        or not isinstance(artifact, dict)
        or artifact.get("path") != expected_path
    ):
        raise YouTubeProductionError(
            "Revision checkpoint does not match the current inputs."
        )

    size = artifact.get("size_bytes")
    digest = artifact.get("sha256")
    if (
        isinstance(size, bool)
        or not isinstance(size, int)
        or size < 1
        or not isinstance(digest, str)
        or len(digest) != 64
        or any(c not in "0123456789abcdef" for c in digest)
    ):
        raise YouTubeProductionError("Revision artifact metadata is invalid.")

    safe_path = _safe_project_file(expected_path)
    if safe_path.resolve() != output_path.resolve():
        raise YouTubeProductionError("Revision artifact path mismatch.")

    try:
        content = safe_path.read_bytes()
        if len(content) != size or hashlib.sha256(content).hexdigest() != digest:
            raise YouTubeProductionError(
                "Saved revision failed its size or SHA256 check."
            )
        script = content.decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise YouTubeProductionError(
            "Saved revision cannot be safely read."
        ) from exc

    word_count = _validate_script_text(script, request["duration"])
    recorded_count = payload.get("word_count")
    if (
        isinstance(recorded_count, bool)
        or not isinstance(recorded_count, int)
        or recorded_count != word_count
    ):
        raise YouTubeProductionError("Saved revision word count is invalid.")

    return _revision_result_json(
        workflow_id, task.task_id, expected_path, digest, word_count
    )


def _execute_script_revision_stage(
    task, context, workflow_id, model_client_factory, reviser_factory=None
):
    request = _load_production_request(context)

    script_payload, script_bytes = _load_upstream_artifact(
        context, "script", workflow_id
    )
    analysis_payload, analysis_bytes = _load_upstream_artifact(
        context, "script_analysis", workflow_id
    )

    if (
        analysis_payload.get("input_script_task_id") != script_payload.get("task_id")
        or analysis_payload.get("input_script_sha256")
        != script_payload.get("artifact", {}).get("sha256")
        or script_payload.get("topic") != request["topic"]
        or script_payload.get("target_duration_minutes") != request["duration"]
        or script_payload.get("output_language") != request["language"]
        or analysis_payload.get("topic") != request["topic"]
        or analysis_payload.get("target_duration_minutes") != request["duration"]
        or analysis_payload.get("output_language") != request["language"]
    ):
        raise YouTubeProductionError(
            "Script and analysis checkpoints do not describe the same inputs."
        )

    try:
        script = script_bytes.decode("utf-8")
        report = json.loads(analysis_bytes.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise YouTubeProductionError(
            "Upstream script or analysis report cannot be decoded."
        ) from exc

    _validate_script_text(script, request["duration"])
    report = _validate_analysis_report(report)

    workflow_key = hashlib.sha256(
        workflow_id.encode("utf-8")
    ).hexdigest()[:24]
    output_dir = _safe_project_directory(
        "state", "youtube_production", workflow_key
    )
    task_hash = hashlib.sha256(task.task_id.encode("utf-8")).hexdigest()[:24]
    output_path = output_dir / f"{task_hash}-script-revision.txt"

    if output_path.exists() or output_path.is_symlink():
        return _load_verified_existing_revision(
            output_path, task, context, workflow_id,
            script_payload, analysis_payload, request
        )

    handoff = _load_research_handoff(context, request)
    research_context = json.dumps(
        handoff["research_result"], ensure_ascii=False, allow_nan=False
    )
    if len(research_context.encode("utf-8")) > 16384:
        raise YouTubeProductionError(
            "Research context exceeds the permitted revision input size."
        )

    client = model_client_factory()
    if reviser_factory is None:
        _, reviser = _build_legacy_components(client)
    else:
        reviser = reviser_factory(client)

    revise = getattr(reviser, "revise", None)
    if not callable(revise):
        raise YouTubeProductionError("Script reviser is unavailable.")

    revised = revise(
        script, report, research_context=research_context
    )
    if not isinstance(revised, str) or not revised.strip():
        raise YouTubeProductionError("Reviser returned an empty script.")

    revised = revised.strip()
    word_count = _validate_script_text(revised, request["duration"])
    content = (revised + "\n").encode("utf-8")

    try:
        with output_path.open("xb") as handle:
            handle.write(content)
    except FileExistsError as exc:
        raise YouTubeProductionError(
            "Revision output was created concurrently; "
            "manual reconciliation required."
        ) from exc

    digest = hashlib.sha256(content).hexdigest()
    relative_path = output_path.resolve().relative_to(
        PROJECT_ROOT.resolve()
    ).as_posix()

    checkpoint = {
        "schema_version": SCHEMA_VERSION,
        "kind": "youtube_production_stage",
        "workflow": WORKFLOW,
        "workflow_id": workflow_id,
        "task_id": task.task_id,
        "assigned_agent": getattr(task, "assigned_agent", None),
        "stage": "script_revision",
        "status": "artifact_created",
        "artifact": {
            "path": relative_path,
            "size_bytes": len(content),
            "sha256": digest,
        },
        "input_script_task_id": script_payload["task_id"],
        "input_script_sha256": script_payload["artifact"]["sha256"],
        "input_analysis_task_id": analysis_payload["task_id"],
        "input_analysis_sha256": analysis_payload["artifact"]["sha256"],
        "word_count": word_count,
        "topic": request["topic"],
        "target_duration_minutes": request["duration"],
        "output_language": request["language"],
        "evidence_status": "ai_generated_unverified",
        "external_actions_performed": [],
        "publishing_performed": False,
    }

    context.checkpoint(checkpoint)
    return _revision_result_json(
        workflow_id, task.task_id, relative_path, digest, word_count
    )




def _seo_output_path(workflow_id, task_id):
    workflow_key = hashlib.sha256(
        workflow_id.encode("utf-8")
    ).hexdigest()[:32]
    task_key = hashlib.sha256(
        task_id.encode("utf-8")
    ).hexdigest()[:32]
    directory = _safe_project_directory(
        "state", "youtube_production", workflow_key
    )
    return directory / f"{task_key}.seo.json"


def _validate_seo_result(result):
    if not isinstance(result, dict):
        raise YouTubeProductionError("SEO result must be an object.")

    best_title = result.get("best_title")
    description = result.get("description")
    tags = result.get("tags")
    keywords = result.get("keywords")
    titles = result.get("ranked_titles", result.get("titles"))
    scores = result.get("scores")

    if (
        not _valid_text(best_title)
        or len(best_title) > 100
        or not _valid_text(description)
        or len(description) > 5000
        or not isinstance(tags, list)
        or not tags
        or any(not _valid_text(tag) for tag in tags)
        or not isinstance(keywords, list)
        or any(
            not isinstance(item, dict)
            or not _valid_text(item.get("keyword"))
            for item in keywords
        )
        or not isinstance(titles, list)
        or not titles
        or not isinstance(scores, dict)
    ):
        raise YouTubeProductionError("SEO result failed schema validation.")

    try:
        return json.loads(json.dumps(result, allow_nan=False))
    except (TypeError, ValueError) as exc:
        raise YouTubeProductionError(
            "SEO result is not safe JSON data."
        ) from exc


def _seo_result_json(workflow_id, task_id, relative_path, digest):
    return json.dumps({
        "status": "completed",
        "workflow": WORKFLOW,
        "workflow_id": workflow_id,
        "task_id": task_id,
        "stage": "seo",
        "artifact_path": relative_path,
        "sha256": digest,
        "publishing_performed": False,
    }, sort_keys=True)


def _load_verified_existing_seo(
    output_path, task, context, workflow_id,
    revision_payload, reanalysis_payload, request
):
    record = context.latest_checkpoint()
    if not isinstance(record, dict):
        raise YouTubeProductionError("SEO checkpoint is unavailable.")

    checkpoint_number = record.get("checkpoint_number")
    payload = record.get("payload")

    if (
        record.get("task_id") != task.task_id
        or isinstance(checkpoint_number, bool)
        or not isinstance(checkpoint_number, int)
        or checkpoint_number < 1
        or not isinstance(payload, dict)
        or payload.get("schema_version") != SCHEMA_VERSION
        or payload.get("kind") != "youtube_production_stage"
        or payload.get("workflow") != WORKFLOW
        or payload.get("workflow_id") != workflow_id
        or payload.get("task_id") != task.task_id
        or payload.get("assigned_agent") != getattr(task, "assigned_agent", None)
        or payload.get("stage") != "seo"
        or payload.get("status") != "artifact_created"
        or payload.get("input_revision_task_id") != revision_payload.get("task_id")
        or payload.get("input_revision_sha256")
        != revision_payload.get("artifact", {}).get("sha256")
        or payload.get("input_reanalysis_task_id")
        != reanalysis_payload.get("task_id")
        or payload.get("input_reanalysis_sha256")
        != reanalysis_payload.get("artifact", {}).get("sha256")
        or payload.get("topic") != request["topic"]
        or payload.get("niche") != request["niche"]
        or payload.get("external_actions_performed") != []
        or payload.get("publishing_performed") is not False
    ):
        raise YouTubeProductionError(
            "Existing SEO checkpoint does not match current inputs."
        )

    artifact = payload.get("artifact")
    if not isinstance(artifact, dict):
        raise YouTubeProductionError("SEO artifact metadata is missing.")

    relative_path = artifact.get("path")
    size = artifact.get("size_bytes")
    digest = artifact.get("sha256")
    expected_path = output_path.relative_to(PROJECT_ROOT).as_posix()

    if (
        relative_path != expected_path
        or isinstance(size, bool)
        or not isinstance(size, int)
        or size < 1
        or not isinstance(digest, str)
        or not re.fullmatch(r"[0-9a-f]{64}", digest)
    ):
        raise YouTubeProductionError("SEO artifact metadata is invalid.")

    safe_path = _safe_project_file(relative_path)
    if safe_path.resolve() != output_path.resolve():
        raise YouTubeProductionError("SEO artifact path mismatch.")

    content = safe_path.read_bytes()
    if len(content) != size or hashlib.sha256(content).hexdigest() != digest:
        raise YouTubeProductionError("SEO artifact integrity check failed.")

    try:
        result = json.loads(content.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise YouTubeProductionError("SEO artifact JSON is invalid.") from exc

    _validate_seo_result(result)
    return _seo_result_json(workflow_id, task.task_id, relative_path, digest)


def _execute_seo_stage(task, context, workflow_id, model_client_factory):
    request = _load_production_request(context)

    revision_payload, _ = _load_upstream_artifact(
        context, "script_revision", workflow_id
    )
    reanalysis_payload, _ = _load_upstream_artifact(
        context, "script_reanalysis", workflow_id
    )

    if (
        revision_payload.get("task_id") == task.task_id
        or reanalysis_payload.get("task_id") == task.task_id
        or revision_payload.get("topic") != request["topic"]
        or reanalysis_payload.get("topic") != request["topic"]
        or revision_payload.get("target_duration_minutes") != request["duration"]
        or reanalysis_payload.get("target_duration_minutes") != request["duration"]
        or revision_payload.get("output_language") != request["language"]
        or reanalysis_payload.get("output_language") != request["language"]
        or reanalysis_payload.get("input_revision_task_id")
        != revision_payload.get("task_id")
        or reanalysis_payload.get("input_revision_sha256")
        != revision_payload.get("artifact", {}).get("sha256")
    ):
        raise YouTubeProductionError(
            "SEO inputs do not match the verified revision and reanalysis."
        )

    output_path = _seo_output_path(workflow_id, task.task_id)

    if output_path.exists() or output_path.is_symlink():
        return _load_verified_existing_seo(
            output_path, task, context, workflow_id,
            revision_payload, reanalysis_payload, request
        )

    optimizer_class = _load_legacy_class(
        "seo_optimizer.py", "SEOOptimizer"
    )
    model_client = model_client_factory()
    adapter = _LegacyModelAdapter(model_client)

    module = __import__(optimizer_class.__module__, fromlist=["SEOOptimizer"])
    module.logger = logging.getLogger("hermes.youtube.seo")

    optimizer = optimizer_class(ai_client=adapter)
    raw_result = optimizer.optimize_seo(
        topic=request["topic"],
        niche=request["niche"],
        export=False,
    )
    result = _validate_seo_result(raw_result)

    content = json.dumps(
        result, ensure_ascii=False, sort_keys=True, allow_nan=False
    ).encode("utf-8")
    digest = hashlib.sha256(content).hexdigest()
    relative_path = output_path.relative_to(PROJECT_ROOT).as_posix()

    try:
        with output_path.open("xb") as handle:
            handle.write(content)
            handle.flush()
    except FileExistsError as exc:
        raise YouTubeProductionError(
            "SEO artifact appeared unexpectedly; refusing overwrite."
        ) from exc

    checkpoint = {
        "schema_version": SCHEMA_VERSION,
        "kind": "youtube_production_stage",
        "workflow": WORKFLOW,
        "workflow_id": workflow_id,
        "task_id": task.task_id,
        "assigned_agent": getattr(task, "assigned_agent", None),
        "stage": "seo",
        "status": "artifact_created",
        "topic": request["topic"],
        "niche": request["niche"],
        "input_revision_task_id": revision_payload["task_id"],
        "input_revision_sha256": revision_payload["artifact"]["sha256"],
        "input_reanalysis_task_id": reanalysis_payload["task_id"],
        "input_reanalysis_sha256": reanalysis_payload["artifact"]["sha256"],
        "artifact": {
            "path": relative_path,
            "size_bytes": len(content),
            "sha256": digest,
        },
        "evidence_status": "ai_generated_unverified",
        "external_actions_performed": [],
        "publishing_performed": False,
    }

    context.checkpoint(checkpoint)
    return _seo_result_json(
        workflow_id, task.task_id, relative_path, digest
    )



def _execute_source_video_validation_stage(task, context, workflow_id):
    import os
    import subprocess

    original = context.workflow_request_payload()
    if not isinstance(original, dict):
        raise YouTubeProductionError("Production request is invalid.")

    relative = original.get("source_video_path")
    if not _valid_text(relative):
        raise YouTubeProductionError(
            "Set source_video_path to an explicit project-relative video path."
        )

    relative_path = Path(relative)
    if relative_path.is_absolute() or relative_path.drive:
        raise YouTubeProductionError("Source path must be relative.")
    if any(part in ("..", "") for part in relative_path.parts):
        raise YouTubeProductionError("Unsafe source video path.")
    if not relative_path.parts or relative_path.parts[0].lower() not in {
        "raw_footage", "assets", "exports"
    }:
        raise YouTubeProductionError("Source must be inside an allowed project folder.")

    root = (Path.home() / "HermesResearch" / "youtube-viral-bot").resolve(strict=True)
    candidate = root.joinpath(relative_path)
    current = root
    for part in relative_path.parts:
        current = current / part
        if current.is_symlink():
            raise YouTubeProductionError("Symlink paths are not accepted.")

    source = candidate.resolve(strict=True)
    if not source.is_relative_to(root) or not source.is_file():
        raise YouTubeProductionError("Source video is not a safe project file.")
    if source.suffix.lower() not in {".mp4", ".mov", ".mkv", ".webm"}:
        raise YouTubeProductionError("Unsupported video extension.")

    before = source.stat()
    if before.st_size <= 0 or before.st_size > 2 * 1024**3:
        raise YouTubeProductionError("Video size is outside allowed limits.")

    digest = hashlib.sha256()
    with source.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    source_hash = digest.hexdigest()

    import shutil
    executable = shutil.which("ffprobe")
    if not executable:
        packages = Path(os.environ["LOCALAPPDATA"]) / "Microsoft" / "WinGet" / "Packages"
        matches = sorted(packages.glob("Gyan.FFmpeg*/ffmpeg-*/bin/ffprobe.exe"))
        executable = next(
            (str(p) for p in matches if p.is_file() and not p.is_symlink()),
            None,
        )
    if not executable:
        raise YouTubeProductionError("FFprobe executable was not found.")

    command = [
        executable, "-v", "error", "-show_entries",
        "format=duration:stream=codec_type,codec_name,width,height,avg_frame_rate",
        "-of", "json", str(source),
    ]
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, timeout=30, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise YouTubeProductionError("FFprobe failed or timed out.") from exc
    if result.returncode != 0:
        raise YouTubeProductionError("FFprobe could not inspect the video.")

    try:
        metadata = json.loads(result.stdout)
        streams = metadata["streams"]
        video = next(
            item for item in streams
            if item.get("codec_type") == "video"
        )
        duration = float(metadata["format"]["duration"])
        width = int(video["width"])
        height = int(video["height"])
        numerator, denominator = video["avg_frame_rate"].split("/", 1)
        fps = float(numerator) / float(denominator)
    except (KeyError, TypeError, ValueError, StopIteration, ZeroDivisionError) as exc:
        raise YouTubeProductionError("Video metadata is invalid.") from exc

    if (
        not math.isfinite(duration) or duration <= 0
        or width <= 0 or height <= 0
        or not math.isfinite(fps) or fps <= 0
    ):
        raise YouTubeProductionError("Video metadata failed validation.")

    after = source.stat()
    if before.st_size != after.st_size or before.st_mtime_ns != after.st_mtime_ns:
        raise YouTubeProductionError("Video changed during inspection.")

    payload = {
        "schema_version": SCHEMA_VERSION,
        "kind": "youtube_source_video_validation",
        "workflow": WORKFLOW,
        "workflow_id": workflow_id,
        "task_id": task.task_id,
        "assigned_agent": task.assigned_agent,
        "stage": "source_video_validation",
        "status": "completed",
        "source_video_path": relative_path.as_posix(),
        "source_video_size_bytes": after.st_size,
        "source_video_sha256": source_hash,
        "duration_seconds": duration,
        "width": width,
        "height": height,
        "fps": fps,
        "video_codec": video.get("codec_name"),
        "external_actions_performed": [],
        "publishing_performed": False,
    }
    context.checkpoint(payload)
    return {
        "status": "completed",
        "stage": "source_video_validation",
        "source_video_path": payload["source_video_path"],
        "source_video_sha256": source_hash,
        "duration_seconds": duration,
        "width": width,
        "height": height,
        "fps": fps,
        "publishing_performed": False,
    }



def _execute_highlight_analysis_stage(task, context, workflow_id):
    import os
    import shutil
    import subprocess

    record = context.workflow_stage_checkpoint("source_video_validation")
    if not isinstance(record, dict):
        raise YouTubeProductionError("Source validation checkpoint is missing.")

    validation = record.get("payload")
    if (
        not isinstance(validation, dict)
        or record.get("task_id") != validation.get("task_id")
        or not isinstance(record.get("checkpoint_number"), int)
        or isinstance(record.get("checkpoint_number"), bool)
        or record["checkpoint_number"] < 1
        or validation.get("schema_version") != SCHEMA_VERSION
        or validation.get("kind") != "youtube_source_video_validation"
        or validation.get("workflow") != WORKFLOW
        or validation.get("workflow_id") != workflow_id
        or validation.get("stage") != "source_video_validation"
        or validation.get("status") != "completed"
        or validation.get("external_actions_performed") != []
        or validation.get("publishing_performed") is not False
    ):
        raise YouTubeProductionError("Source validation checkpoint is invalid.")

    relative_text = validation.get("source_video_path")
    expected_hash = validation.get("source_video_sha256")
    expected_size = validation.get("source_video_size_bytes")
    duration = validation.get("duration_seconds")

    if (
        not _valid_text(relative_text)
        or "\\" in relative_text
        or not isinstance(expected_hash, str)
        or not re.fullmatch(r"[0-9a-f]{64}", expected_hash)
        or not isinstance(expected_size, int)
        or isinstance(expected_size, bool)
        or expected_size <= 0
        or not isinstance(duration, (int, float))
        or isinstance(duration, bool)
        or not math.isfinite(duration)
        or duration <= 0
    ):
        raise YouTubeProductionError("Source validation metadata is invalid.")

    relative = Path(relative_text)
    if (
        relative.is_absolute()
        or relative.drive
        or ".." in relative.parts
        or not relative.parts
        or relative.parts[0].lower() not in {
            "raw_footage", "assets", "exports"
        }
    ):
        raise YouTubeProductionError("Validated source path is unsafe.")

    root = (
        Path.home() / "HermesResearch" / "youtube-viral-bot"
    ).resolve(strict=True)
    candidate = root.joinpath(relative)
    current = root
    for part in relative.parts:
        current = current / part
        if current.is_symlink():
            raise YouTubeProductionError("Source path contains a symlink.")

    source = candidate.resolve(strict=True)
    if not source.is_relative_to(root) or not source.is_file():
        raise YouTubeProductionError("Validated source file is unavailable.")

    before = source.stat()
    if before.st_size != expected_size:
        raise YouTubeProductionError("Source video size has changed.")

    def file_sha256(path):
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()

    if file_sha256(source) != expected_hash:
        raise YouTubeProductionError("Source video hash has changed.")

    executable = shutil.which("ffmpeg")
    if not executable:
        local_app_data = os.environ.get("LOCALAPPDATA")
        if local_app_data:
            packages = (
                Path(local_app_data) / "Microsoft" / "WinGet" / "Packages"
            )
            matches = sorted(
                packages.glob("Gyan.FFmpeg*/ffmpeg-*/bin/ffmpeg.exe")
            )
            executable = next(
                (
                    str(item) for item in matches
                    if item.is_file() and not item.is_symlink()
                ),
                None,
            )

    if not executable:
        raise YouTubeProductionError("FFmpeg executable was not found.")

    window_seconds = 5
    audio_filter = (
        "astats=metadata=1:reset=1,"
        "ametadata=print:key=lavfi.astats.Overall.RMS_level"
    )
    command = [
        executable, "-hide_banner", "-nostats", "-v", "info",
        "-i", str(source),
        "-map", "0:a:0",
        "-af", audio_filter,
        "-f", "null", "-",
    ]

    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=1800,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise YouTubeProductionError(
            "FFmpeg audio analysis failed or timed out."
        ) from exc

    if result.returncode != 0:
        raise YouTubeProductionError(
            "FFmpeg could not analyze the source audio."
        )

    measurements = []
    current_time = None
    combined_output = (result.stdout or "") + "\n" + (result.stderr or "")

    for line in combined_output.splitlines():
        timestamp_match = re.search(
            r"pts_time:([+-]?(?:\d+(?:\.\d*)?|\.\d+))", line
        )
        if timestamp_match:
            try:
                current_time = float(timestamp_match.group(1))
            except ValueError:
                current_time = None

        rms_match = re.search(
            r"lavfi\.astats\.Overall\.RMS_level=([^\s]+)", line
        )
        if rms_match and current_time is not None:
            try:
                rms_db = float(rms_match.group(1))
            except ValueError:
                continue
            if math.isfinite(rms_db) and current_time >= 0:
                measurements.append((current_time, rms_db))

    if not measurements:
        raise YouTubeProductionError(
            "FFmpeg returned no valid per-frame RMS measurements."
        )

    windows = {}
    for timestamp, rms_db in measurements:
        index = int(timestamp // window_seconds)
        windows.setdefault(index, []).append(rms_db)

    candidates = []
    for index, values in windows.items():
        start = index * window_seconds
        if start >= duration:
            continue
        candidates.append({
            "start_seconds": round(start, 3),
            "end_seconds": round(min(start + window_seconds, duration), 3),
            "average_rms_db": round(sum(values) / len(values), 3),
            "peak_rms_db": round(max(values), 3),
            "measurement_count": len(values),
        })

    candidates.sort(
        key=lambda item: (
            -item["average_rms_db"],
            item["start_seconds"],
        )
    )
    selected = candidates[:5]

    after = source.stat()
    if (
        before.st_size != after.st_size
        or before.st_mtime_ns != after.st_mtime_ns
        or file_sha256(source) != expected_hash
    ):
        raise YouTubeProductionError(
            "Source video changed during audio analysis."
        )

    workflow_hash = hashlib.sha256(
        workflow_id.encode("utf-8")
    ).hexdigest()[:24]
    task_hash = hashlib.sha256(
        task.task_id.encode("utf-8")
    ).hexdigest()[:32]
    output_dir = _safe_project_directory(
        "state", "youtube_production", workflow_hash
    )
    output_path = output_dir / f"{task_hash}.highlights.json"
    relative_output = output_path.relative_to(PROJECT_ROOT).as_posix()

    report = {
        "schema_version": SCHEMA_VERSION,
        "kind": "youtube_highlight_analysis",
        "workflow": WORKFLOW,
        "workflow_id": workflow_id,
        "task_id": task.task_id,
        "source_validation_task_id": validation["task_id"],
        "source_video_path": relative.as_posix(),
        "source_video_sha256": expected_hash,
        "duration_seconds": duration,
        "measurement_method": "ffmpeg_astats_per_frame_overall_rms",
        "window_seconds": window_seconds,
        "measurement_count": len(measurements),
        "candidate_highlights": selected,
        "interpretation": (
            "Candidates ranked by measured average audio RMS. "
            "Audio energy does not establish viewer engagement or virality."
        ),
        "evidence_status": "measured_audio_metrics_not_engagement_verified",
        "external_actions_performed": [],
        "publishing_performed": False,
    }

    content = json.dumps(
        report, ensure_ascii=False, allow_nan=False, indent=2
    ).encode("utf-8")
    digest = hashlib.sha256(content).hexdigest()

    try:
        with output_path.open("xb") as stream:
            stream.write(content)
    except FileExistsError as exc:
        raise YouTubeProductionError(
            "Highlight report already exists; refusing unverified reuse."
        ) from exc

    checkpoint = {
        "schema_version": SCHEMA_VERSION,
        "kind": "youtube_highlight_analysis",
        "workflow": WORKFLOW,
        "workflow_id": workflow_id,
        "task_id": task.task_id,
        "assigned_agent": getattr(task, "assigned_agent", None),
        "stage": "highlight_analysis",
        "status": "completed",
        "source_validation_task_id": validation["task_id"],
        "source_video_path": relative.as_posix(),
        "source_video_sha256": expected_hash,
        "artifact": {
            "path": relative_output,
            "size_bytes": len(content),
            "sha256": digest,
        },
        "measurement_count": len(measurements),
        "candidate_count": len(selected),
        "evidence_status": report["evidence_status"],
        "external_actions_performed": [],
        "publishing_performed": False,
    }

    context.checkpoint(checkpoint)
    return {
        "status": "completed",
        "stage": "highlight_analysis",
        "artifact_path": relative_output,
        "artifact_sha256": digest,
        "measurement_count": len(measurements),
        "candidate_highlights": selected,
        "publishing_performed": False,
    }




def _execute_shorts_production_stage(task, context, workflow_id):
    import os
    import shutil
    import subprocess

    def digest_file(path):
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()

    def valid_checkpoint(record, kind, stage):
        if not isinstance(record, dict):
            return None
        payload = record.get("payload")
        number = record.get("checkpoint_number")
        if (
            not isinstance(payload, dict)
            or record.get("task_id") != payload.get("task_id")
            or not isinstance(number, int)
            or isinstance(number, bool)
            or number < 1
            or payload.get("schema_version") != SCHEMA_VERSION
            or payload.get("kind") != kind
            or payload.get("workflow") != WORKFLOW
            or payload.get("workflow_id") != workflow_id
            or payload.get("stage") != stage
            or payload.get("status") != "completed"
            or payload.get("external_actions_performed") != []
            or payload.get("publishing_performed") is not False
        ):
            raise YouTubeProductionError(
                f"Required {stage} checkpoint is invalid."
            )
        return payload

    validation_record = context.workflow_stage_checkpoint(
        "source_video_validation"
    )
    validation = valid_checkpoint(
        validation_record,
        "youtube_source_video_validation",
        "source_video_validation",
    )
    if not validation:
        raise YouTubeProductionError(
            "Source validation checkpoint is missing."
        )

    highlight_record = context.workflow_stage_checkpoint(
        "highlight_analysis"
    )
    highlights = valid_checkpoint(
        highlight_record,
        "youtube_highlight_analysis",
        "highlight_analysis",
    )
    if not highlights:
        raise YouTubeProductionError(
            "Highlight analysis checkpoint is missing."
        )

    if (
        highlights.get("source_validation_task_id") != validation.get("task_id")
        or highlights.get("source_video_sha256")
        != validation.get("source_video_sha256")
        or highlights.get("source_video_path")
        != validation.get("source_video_path")
        or highlights.get("evidence_status")
        != "measured_audio_metrics_not_engagement_verified"
    ):
        raise YouTubeProductionError(
            "Highlight checkpoint does not match source validation."
        )

    artifact = highlights.get("artifact")
    if (
        not isinstance(artifact, dict)
        or not _valid_text(artifact.get("path"))
        or "\\" in artifact["path"]
        or not isinstance(artifact.get("size_bytes"), int)
        or isinstance(artifact.get("size_bytes"), bool)
        or artifact["size_bytes"] <= 0
        or not isinstance(artifact.get("sha256"), str)
        or not re.fullmatch(r"[0-9a-f]{64}", artifact["sha256"])
    ):
        raise YouTubeProductionError(
            "Highlight report artifact metadata is invalid."
        )

    report_path = _safe_project_file(artifact["path"])
    report_stat = report_path.stat()
    report_bytes = report_path.read_bytes()
    if (
        report_stat.st_size != artifact["size_bytes"]
        or hashlib.sha256(report_bytes).hexdigest() != artifact["sha256"]
    ):
        raise YouTubeProductionError(
            "Highlight report artifact failed hash verification."
        )

    try:
        report = json.loads(report_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise YouTubeProductionError(
            "Highlight report is not valid UTF-8 JSON."
        ) from exc

    if (
        not isinstance(report, dict)
        or report.get("schema_version") != SCHEMA_VERSION
        or report.get("kind") != "youtube_highlight_analysis"
        or report.get("workflow") != WORKFLOW
        or report.get("workflow_id") != workflow_id
        or report.get("task_id") != highlights.get("task_id")
        or report.get("source_validation_task_id") != validation.get("task_id")
        or report.get("source_video_sha256")
        != validation.get("source_video_sha256")
        or report.get("source_video_path") != validation.get("source_video_path")
        or report.get("evidence_status")
        != "measured_audio_metrics_not_engagement_verified"
        or report.get("external_actions_performed") != []
        or report.get("publishing_performed") is not False
        or report.get("measurement_method")
        != "ffmpeg_astats_per_frame_overall_rms"
    ):
        raise YouTubeProductionError(
            "Highlight report provenance or schema is invalid."
        )

    source_text = validation.get("source_video_path")
    source_hash = validation.get("source_video_sha256")
    source_size = validation.get("source_video_size_bytes")
    source_duration = validation.get("duration_seconds")

    if (
        not _valid_text(source_text)
        or "\\" in source_text
        or not isinstance(source_hash, str)
        or not re.fullmatch(r"[0-9a-f]{64}", source_hash)
        or not isinstance(source_size, int)
        or isinstance(source_size, bool)
        or source_size <= 0
        or not isinstance(source_duration, (int, float))
        or isinstance(source_duration, bool)
        or not math.isfinite(source_duration)
        or source_duration < 15
    ):
        raise YouTubeProductionError(
            "Validated source video metadata is invalid or too short."
        )

    relative_source = Path(source_text)
    if (
        relative_source.is_absolute()
        or relative_source.drive
        or ".." in relative_source.parts
        or not relative_source.parts
        or relative_source.parts[0].lower()
        not in {"raw_footage", "assets", "exports"}
    ):
        raise YouTubeProductionError("Source video path is unsafe.")

    source_root = (
        Path.home() / "HermesResearch" / "youtube-viral-bot"
    ).resolve(strict=True)
    if not source_root.is_dir():
        raise YouTubeProductionError("YouTube project directory is unavailable.")

    source_candidate = source_root.joinpath(relative_source)
    current = source_root
    for part in relative_source.parts:
        current = current / part
        if current.is_symlink():
            raise YouTubeProductionError(
                "Source video path contains a symlink."
            )

    source = source_candidate.resolve(strict=True)
    if not source.is_relative_to(source_root) or not source.is_file():
        raise YouTubeProductionError("Source video is unavailable.")

    source_before = source.stat()
    if (
        source_before.st_size != source_size
        or digest_file(source) != source_hash
    ):
        raise YouTubeProductionError(
            "Source video failed size or hash verification."
        )

    candidates = report.get("candidate_highlights")
    if (
        not isinstance(candidates, list)
        or not candidates
        or len(candidates) > 5
    ):
        raise YouTubeProductionError(
            "Highlight report must contain between one and five candidates."
        )

    ranked = []
    for candidate in candidates:
        if not isinstance(candidate, dict):
            raise YouTubeProductionError("A highlight candidate is invalid.")

        start = candidate.get("start_seconds")
        end = candidate.get("end_seconds")
        average = candidate.get("average_rms_db")
        peak = candidate.get("peak_rms_db")
        count = candidate.get("measurement_count")

        if (
            not all(
                isinstance(value, (int, float))
                and not isinstance(value, bool)
                and math.isfinite(value)
                for value in (start, end, average, peak)
            )
            or start < 0
            or end <= start
            or end > source_duration + 0.1
            or not isinstance(count, int)
            or isinstance(count, bool)
            or count < 1
        ):
            raise YouTubeProductionError(
                "Highlight candidate metrics are invalid."
            )

        ranked.append({
            "start_seconds": start,
            "end_seconds": end,
            "average_rms_db": average,
            "peak_rms_db": peak,
            "measurement_count": count,
        })

    ranked.sort(
        key=lambda item: (
            -item["average_rms_db"],
            item["start_seconds"],
        )
    )

    target_duration = min(45.0, float(source_duration))
    selected = []
    for candidate in ranked:
        center = (
            candidate["start_seconds"] + candidate["end_seconds"]
        ) / 2.0
        clip_start = max(0.0, center - target_duration / 2.0)
        clip_end = min(float(source_duration), clip_start + target_duration)
        clip_start = max(0.0, clip_end - target_duration)
        if clip_end - clip_start < 15.0:
            continue

        overlaps = any(
            not (
                clip_end <= item["start_seconds"] - 1.0
                or clip_start >= item["end_seconds"] + 1.0
            )
            for item in selected
        )
        if overlaps:
            continue

        selected.append({
            "start_seconds": round(clip_start, 3),
            "end_seconds": round(clip_end, 3),
            "duration_seconds": round(clip_end - clip_start, 3),
            "candidate": candidate,
        })
        if len(selected) == 5:
            break

    if not selected:
        raise YouTubeProductionError(
            "No valid, non-overlapping Shorts clips could be selected."
        )

    local_app_data = os.environ.get("LOCALAPPDATA")
    packages = (
        Path(local_app_data) / "Microsoft" / "WinGet" / "Packages"
        if local_app_data
        else None
    )

    def find_executable(name):
        executable = shutil.which(name)
        if executable:
            candidate = Path(executable)
            if candidate.is_file() and not candidate.is_symlink():
                return str(candidate.resolve())

        if packages is not None:
            matches = sorted(
                packages.glob(
                    f"Gyan.FFmpeg*/ffmpeg-*/bin/{name}.exe"
                )
            )
            for candidate in matches:
                if candidate.is_file() and not candidate.is_symlink():
                    return str(candidate.resolve())

        raise YouTubeProductionError(
            f"Required media executable '{name}' was not found."
        )

    ffmpeg = find_executable("ffmpeg")
    ffprobe = find_executable("ffprobe")

    workflow_hash = hashlib.sha256(
        workflow_id.encode("utf-8")
    ).hexdigest()[:24]
    task_hash = hashlib.sha256(
        task.task_id.encode("utf-8")
    ).hexdigest()[:32]
    attempt = getattr(task, "attempts", 1)

    if (
        not isinstance(attempt, int)
        or isinstance(attempt, bool)
        or attempt < 1
        or attempt > 999999
    ):
        raise YouTubeProductionError("Task attempt number is invalid.")

    output_dir = _safe_project_directory(
        "state", "youtube_production", workflow_hash
    )
    rendered = []

    filter_complex = (
        "[0:v]split=2[bg][fg];"
        "[bg]scale=1080:1920:force_original_aspect_ratio=increase,"
        "crop=1080:1920,boxblur=20:10[bgout];"
        "[fg]scale=1080:1920:force_original_aspect_ratio=decrease[fgout];"
        "[bgout][fgout]overlay=(W-w)/2:(H-h)/2,"
        "setsar=1,fps=30,format=yuv420p[v]"
    )

    from integrations import youtube_background_music as music

    for index, clip in enumerate(selected, start=1):
        output_path = output_dir / (
            f"{task_hash}.attempt-{attempt:03d}.short-{index:02d}.mp4"
        )
        if output_path.exists() or output_path.is_symlink():
            raise YouTubeProductionError(
                "A Shorts output already exists for this attempt; "
                "refusing to overwrite it."
            )

        inherited = Path(str(source) + '.music.json').is_file()
        raw_path = output_path if inherited else output_path.with_suffix('.unmixed.mp4')
        command = [
            ffmpeg,
            "-hide_banner", "-loglevel", "error", "-nostdin", "-n",
            "-ss", str(clip["start_seconds"]),
            "-i", str(source),
            "-t", str(clip["duration_seconds"]),
            "-filter_complex", filter_complex,
            "-map", "[v]",
            "-map", "0:a:0",
            "-c:v", "libx264",
            "-preset", "veryfast",
            "-crf", "23",
            "-r", "30",
            "-pix_fmt", "yuv420p",
            "-c:a", "aac",
            "-b:a", "128k",
            "-movflags", "+faststart",
            "-sn", "-dn",
            str(raw_path),
        ]

        try:
            result = subprocess.run(
                command,
                capture_output=True,
                text=True,
                timeout=1800,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise YouTubeProductionError(
                "Shorts rendering failed or timed out."
            ) from exc

        if result.returncode != 0:
            raise YouTubeProductionError(
                "FFmpeg failed to render a Shorts clip."
            )

        try:
            if inherited:
                music.inherit(source, output_path, clip["duration_seconds"], ffmpeg, clip["start_seconds"])
            else:
                music.mix(raw_path, output_path, clip["duration_seconds"],
                          workflow_id + ':' + str(index), source_text, 'shorts', ffmpeg)
        except (ValueError, OSError, subprocess.SubprocessError) as exc:
            raise YouTubeProductionError("Shorts music or audio QA failed.") from exc

        if output_path.is_symlink() or not output_path.is_file():
            raise YouTubeProductionError(
                "FFmpeg did not create a regular Shorts output file."
            )

        output_before = output_path.stat()
        if output_before.st_size <= 0 or output_before.st_size > 2 * 1024**3:
            raise YouTubeProductionError(
                "Rendered Shorts output has an invalid file size."
            )

        probe_command = [
            ffprobe,
            "-v", "error",
            "-show_entries",
            "format=duration:stream=codec_type,codec_name,width,height,avg_frame_rate",
            "-of", "json",
            str(output_path),
        ]
        try:
            probe = subprocess.run(
                probe_command,
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise YouTubeProductionError(
                "FFprobe failed or timed out on a rendered Short."
            ) from exc

        if probe.returncode != 0:
            raise YouTubeProductionError(
                "FFprobe could not verify a rendered Short."
            )

        try:
            metadata = json.loads(probe.stdout or "")
        except json.JSONDecodeError as exc:
            raise YouTubeProductionError(
                "FFprobe returned invalid JSON."
            ) from exc

        streams = metadata.get("streams")
        format_data = metadata.get("format")
        if not isinstance(streams, list) or not isinstance(format_data, dict):
            raise YouTubeProductionError("Shorts media metadata is incomplete.")

        videos = [
            stream for stream in streams
            if isinstance(stream, dict)
            and stream.get("codec_type") == "video"
        ]
        audios = [
            stream for stream in streams
            if isinstance(stream, dict)
            and stream.get("codec_type") == "audio"
        ]
        if not videos or not audios:
            raise YouTubeProductionError(
                "A Short must contain both video and audio."
            )

        video = videos[0]
        audio = audios[0]
        actual_duration = format_data.get("duration")
        try:
            actual_duration = float(actual_duration)
        except (TypeError, ValueError):
            actual_duration = float("nan")

        frame_rate = video.get("avg_frame_rate")
        try:
            numerator, denominator = frame_rate.split("/", 1)
            fps = float(numerator) / float(denominator)
        except (AttributeError, ValueError, ZeroDivisionError):
            fps = float("nan")

        if (
            video.get("codec_name") != "h264"
            or video.get("width") != 1080
            or video.get("height") != 1920
            or audio.get("codec_name") != "aac"
            or not math.isfinite(actual_duration)
            or actual_duration < 15.0
            or actual_duration > 46.0
            or abs(actual_duration - clip["duration_seconds"]) > 1.5
            or not math.isfinite(fps)
            or abs(fps - 30.0) > 0.05
        ):
            raise YouTubeProductionError(
                "Rendered Short failed dimensions, codec, FPS, or duration QA."
            )

        output_after = output_path.stat()
        output_hash = digest_file(output_path)
        if (
            output_before.st_size != output_after.st_size
            or output_before.st_mtime_ns != output_after.st_mtime_ns
        ):
            raise YouTubeProductionError(
                "Rendered Short changed during verification."
            )

        relative_output = output_path.relative_to(PROJECT_ROOT).as_posix()
        rendered.append({
            "path": relative_output,
            "size_bytes": output_after.st_size,
            "sha256": output_hash,
            "start_seconds": clip["start_seconds"],
            "end_seconds": clip["end_seconds"],
            "duration_seconds": round(actual_duration, 3),
            "width": 1080,
            "height": 1920,
            "fps": round(fps, 3),
            "video_codec": "h264",
            "audio_codec": "aac",
            "music": {"path": Path(str(output_path) + '.music.json').relative_to(PROJECT_ROOT).as_posix(),
                      "size_bytes": Path(str(output_path) + '.music.json').stat().st_size,
                      "sha256": digest_file(Path(str(output_path) + '.music.json'))},
            "average_rms_db": clip["candidate"]["average_rms_db"],
            "peak_rms_db": clip["candidate"]["peak_rms_db"],
        })

    source_after = source.stat()
    if (
        source_before.st_size != source_after.st_size
        or source_before.st_mtime_ns != source_after.st_mtime_ns
        or digest_file(source) != source_hash
    ):
        raise YouTubeProductionError(
            "Source video changed during Shorts rendering."
        )

    manifest = {
        "schema_version": SCHEMA_VERSION,
        "kind": "youtube_shorts_production",
        "workflow": WORKFLOW,
        "workflow_id": workflow_id,
        "task_id": task.task_id,
        "source_validation_task_id": validation["task_id"],
        "source_video_path": source_text,
        "source_video_sha256": source_hash,
        "highlight_analysis_task_id": highlights["task_id"],
        "highlight_report_sha256": artifact["sha256"],
        "render_settings": {
            "width": 1080,
            "height": 1920,
            "fps": 30,
            "video_codec": "h264",
            "audio_codec": "aac",
            "background": "blurred_source_video",
            "foreground": "aspect_ratio_preserved_source_video",
        },
        "shorts": rendered,
        "evidence_status": "audio_energy_candidates_not_engagement_verified",
        "external_actions_performed": [],
        "publishing_performed": False,
    }

    manifest_bytes = json.dumps(
        manifest, ensure_ascii=False, allow_nan=False, indent=2
    ).encode("utf-8")
    manifest_path = output_dir / (
        f"{task_hash}.attempt-{attempt:03d}.shorts.json"
    )

    try:
        with manifest_path.open("xb") as stream:
            stream.write(manifest_bytes)
    except FileExistsError as exc:
        raise YouTubeProductionError(
            "Shorts manifest already exists; refusing to overwrite it."
        ) from exc

    manifest_relative = manifest_path.relative_to(PROJECT_ROOT).as_posix()
    manifest_hash = hashlib.sha256(manifest_bytes).hexdigest()

    checkpoint = {
        "schema_version": SCHEMA_VERSION,
        "kind": "youtube_shorts_production",
        "workflow": WORKFLOW,
        "workflow_id": workflow_id,
        "task_id": task.task_id,
        "assigned_agent": getattr(task, "assigned_agent", None),
        "stage": "shorts_production",
        "status": "completed",
        "source_validation_task_id": validation["task_id"],
        "source_video_sha256": source_hash,
        "highlight_analysis_task_id": highlights["task_id"],
        "highlight_report_sha256": artifact["sha256"],
        "artifact": {
            "path": manifest_relative,
            "size_bytes": len(manifest_bytes),
            "sha256": manifest_hash,
        },
        "short_count": len(rendered),
        "short_artifacts": rendered,
        "evidence_status": manifest["evidence_status"],
        "external_actions_performed": [],
        "publishing_performed": False,
    }

    context.checkpoint(checkpoint)
    return {
        "status": "completed",
        "stage": "shorts_production",
        "manifest_path": manifest_relative,
        "manifest_sha256": manifest_hash,
        "short_count": len(rendered),
        "shorts": rendered,
        "publishing_performed": False,
    }



def build_youtube_production_handler(
    expected_workflow_id,
    model_client_factory=None,
):
    """Build a handler for validated YouTube production stages."""
    if not _valid_text(expected_workflow_id):
        raise YouTubeProductionError(
            "Expected workflow ID is required."
        )

    factory = model_client_factory or _get_model_client

    def handler(task, context):
        stage = validate_workflow_binding(
            task,
            context,
            expected_workflow_id,
        )

        request = context.workflow_request_payload() if callable(getattr(context, "workflow_request_payload", None)) else None
        if isinstance(request, dict) and request.get("content_mode") == "autonomous_seismic":
            from integrations.youtube_autonomy_stages import execute
            return execute(stage, task, context, expected_workflow_id)

        if isinstance(request, dict) and request.get("content_mode") == "local_original_story":
            from integrations.youtube_local_production import execute
            return execute(stage, task, context, expected_workflow_id)

        if stage == "script":
            return _execute_script_stage(
                task,
                context,
                expected_workflow_id,
                factory,
            )

        if stage == "script_analysis":
            return _execute_script_analysis_stage(
                task,
                context,
                expected_workflow_id,
                factory,
            )

        if stage == "script_revision":
            return _execute_script_revision_stage(
                task,
                context,
                expected_workflow_id,
                factory,
            )

        if stage == "script_reanalysis":
            return _execute_script_reanalysis_stage(
                task,
                context,
                expected_workflow_id,
                factory,
            )

        if stage == "highlight_analysis":
            return _execute_highlight_analysis_stage(
                task, context, expected_workflow_id
            )

        if stage == "shorts_production":
            return _execute_shorts_production_stage(
                task, context, expected_workflow_id
            )

        if stage == "source_video_validation":
            return _execute_source_video_validation_stage(
                task, context, expected_workflow_id
            )
        if stage == "seo":
            return _execute_seo_stage(
                task,
                context,
                expected_workflow_id,
                factory,
            )

        if stage == "longform_production":
            from integrations.youtube_longform import (
                execute_longform_production_stage,
            )
            return execute_longform_production_stage(
                task, context, expected_workflow_id
            )

        if stage == "quality_assurance":
            from integrations.youtube_quality_assurance import execute_quality_assurance
            return execute_quality_assurance(task, context, expected_workflow_id)

        if stage == "thumbnail_plan":
            from integrations.youtube_thumbnail import (
                execute_thumbnail_stage,
            )
            return execute_thumbnail_stage(
                task, context, expected_workflow_id
            )

        raise YouTubeProductionError(
            f"Production stage '{stage}' is validated but not "
            "implemented. Refusing to mark the stage complete."
        )

    return handler
