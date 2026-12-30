"""Local integrity and readiness checks for completed YouTube production stages."""
import hashlib
import json
import re
from pathlib import Path

from integrations import youtube_production as production
from integrations.youtube_artwork import render_thumbnail

_KINDS = {
    "script": ("youtube_production_stage", "artifact_created"),
    "script_analysis": ("youtube_production_stage", "artifact_created"),
    "script_revision": ("youtube_production_stage", "artifact_created"),
    "script_reanalysis": ("youtube_production_stage", "artifact_created"),
    "seo": ("youtube_production_stage", "artifact_created"),
    "source_video_validation": ("youtube_source_video_validation", "completed"),
    "highlight_analysis": ("youtube_highlight_analysis", "completed"),
    "shorts_production": ("youtube_shorts_production", "completed"),
    "longform_production": ("youtube_longform_registration", "completed"),
    "thumbnail_plan": ("youtube_thumbnail_original", "completed"),
}
_CORE = ("script", "script_analysis", "script_revision", "script_reanalysis", "seo")


def _fail(message):
    raise production.YouTubeProductionError("Quality assurance: " + message)


def _file(relative):
    if (not isinstance(relative, str) or not relative or "\\" in relative
            or any(part in ("", ".", "..") or ":" in part for part in relative.split("/"))):
        _fail("unsafe artifact path.")
    root = Path(production.PROJECT_ROOT)
    if root.is_symlink():
        _fail("project root is a symlink.")
    root = root.resolve(strict=True)
    candidate = root
    for part in relative.split("/"):
        candidate = candidate / part
        if candidate.is_symlink():
            _fail("artifact path contains a symlink.")
    resolved = candidate.resolve(strict=True)
    if not resolved.is_relative_to(root) or not resolved.is_file():
        _fail("artifact is outside the project or is not a regular file.")
    return resolved


def _verify_artifact(artifact, *, read=False):
    if not isinstance(artifact, dict):
        _fail("artifact reference is missing.")
    size, digest = artifact.get("size_bytes"), artifact.get("sha256")
    if type(size) is not int or not 0 < size <= 2 * 1024**3 or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        _fail("artifact size or hash is invalid.")
    path = _file(artifact.get("path"))
    before = path.stat()
    if before.st_size != size or (read and size > 16 * 1024**2):
        _fail("artifact size does not match or exceeds the metadata limit.")
    hasher = hashlib.sha256()
    data = bytearray() if read else None
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            hasher.update(chunk)
            if data is not None:
                data.extend(chunk)
    after = path.stat()
    if (before.st_size != after.st_size or before.st_mtime_ns != after.st_mtime_ns
            or hasher.hexdigest() != digest):
        _fail("artifact changed or failed its integrity check.")
    return bytes(data) if data is not None else None


def _checkpoint(context, stage, workflow_id):
    record = context.workflow_stage_checkpoint(stage)
    if not isinstance(record, dict) or type(record.get("checkpoint_number")) is not int or record["checkpoint_number"] < 1:
        _fail("completed checkpoint missing for " + stage + ".")
    payload = record.get("payload")
    kind, status = _KINDS[stage]
    if (not isinstance(payload, dict) or type(payload.get("schema_version")) is not int
            or payload["schema_version"] != production.SCHEMA_VERSION
            or payload.get("kind") != kind or payload.get("status") != status
            or payload.get("workflow") != production.WORKFLOW
            or payload.get("workflow_id") != workflow_id
            or not isinstance(record.get("task_id"), str)
            or not record["task_id"] or payload.get("task_id") != record["task_id"]
            or payload.get("stage") != stage
            or payload.get("publishing_performed") is not False
            or payload.get("external_actions_performed") != []):
        _fail("invalid checkpoint identity for " + stage + ".")
    return payload


def execute_quality_assurance(task, context, workflow_id):
    names = context.workflow_stage_names()
    if not isinstance(names, (list, tuple)) or "quality_assurance" not in names:
        _fail("workflow stage list is unavailable.")
    before = list(names[:names.index("quality_assurance")])
    if len(set(names)) != len(names) or any(stage not in _KINDS and stage != "research" for stage in before):
        _fail("unexpected or duplicate stages before quality assurance.")
    if any(stage not in before for stage in _CORE):
        _fail("the script and SEO stages are required.")
    if not ({"longform_production", "shorts_production"} & set(before)):
        _fail("at least one produced media format is required.")
    dependencies = {
        "shorts_production": ("source_video_validation", "highlight_analysis"),
        "highlight_analysis": ("source_video_validation",),
        "thumbnail_plan": ("longform_production",),
        "longform_production": ("thumbnail_plan",),
    }
    for stage, required in dependencies.items():
        if stage in before and any(item not in before for item in required):
            _fail("missing dependencies for " + stage + ".")

    checks, payloads = [], {}
    for stage in before:
        if stage == "research":
            continue
        payload = _checkpoint(context, stage, workflow_id)
        payloads[stage] = payload
        if stage == "source_video_validation":
            _verify_artifact({"path": payload.get("source_video_path"),
                              "size_bytes": payload.get("source_video_size_bytes"),
                              "sha256": payload.get("source_video_sha256")})
        else:
            content = _verify_artifact(payload.get("artifact"), read=stage in (
                "seo", "longform_production", "shorts_production"))
            if stage in ("seo", "longform_production", "shorts_production"):
                try:
                    data = json.loads(content.decode("utf-8"))
                except (ValueError, UnicodeError) as exc:
                    raise production.YouTubeProductionError("Quality assurance: invalid JSON artifact.") from exc
                if not isinstance(data, dict):
                    _fail("expected a JSON object.")
                if stage == "seo":
                    production._validate_seo_result(data)
                else:
                    expected_kind = "youtube_longform_registration" if stage == "longform_production" else "youtube_shorts_production"
                    if (data.get("kind") != expected_kind or data.get("workflow_id") != workflow_id
                            or data.get("task_id") != payload["task_id"]
                            or data.get("publishing_performed") is not False
                            or data.get("external_actions_performed") != []):
                        _fail("invalid media manifest identity.")
                    if stage == "longform_production":
                        _verify_artifact(data.get("video"))
                        _verify_artifact(data.get("subtitles"))
                        from integrations import youtube_background_music as music
                        record = data.get("music")
                        _verify_artifact(record)
                        video_path = _file(data["video"]["path"])
                        if _file(record["path"]) != Path(str(video_path) + '.music.json'):
                            _fail("music record does not match video.")
                        music.verified_record(video_path)
                    else:
                        shorts = data.get("shorts")
                        if not isinstance(shorts, list) or not 1 <= len(shorts) <= 5:
                            _fail("invalid Shorts manifest.")
                        for short in shorts:
                            _verify_artifact(short)
                            from integrations import youtube_background_music as music
                            _verify_artifact(short.get("music"))
                            video_path = _file(short["path"])
                            if _file(short["music"]["path"]) != Path(str(video_path) + '.music.json'):
                                _fail("music record does not match Short.")
                            music.verified_record(video_path)
        checks.append({"stage": stage, "task_id": payload["task_id"], "integrity": "verified"})

    links = (
        ("script_analysis", "input_script_task_id", "input_script_sha256", "script"),
        ("script_revision", "input_script_task_id", "input_script_sha256", "script"),
        ("script_revision", "input_analysis_task_id", "input_analysis_sha256", "script_analysis"),
        ("script_reanalysis", "input_revision_task_id", "input_revision_sha256", "script_revision"),
        ("seo", "input_revision_task_id", "input_revision_sha256", "script_revision"),
        ("seo", "input_reanalysis_task_id", "input_reanalysis_sha256", "script_reanalysis"),
    )
    for target, task_key, hash_key, source in links:
        if (payloads[target].get(task_key) != payloads[source]["task_id"]
                or payloads[target].get(hash_key) != payloads[source]["artifact"]["sha256"]):
            _fail("broken artifact lineage for " + target + ".")
    if "thumbnail_plan" in payloads:
        thumbnail = payloads["thumbnail_plan"]
        seo = payloads["seo"]
        longform = payloads["longform_production"]
        manifest = json.loads(_verify_artifact(longform["artifact"], read=True).decode("utf-8"))
        video = manifest.get("video", {})
        expected_identity = hashlib.sha256((workflow_id + "\0" + seo["artifact"]["sha256"] + "\0" + str(video.get("sha256", ""))).encode()).hexdigest()
        seo_data = json.loads(_verify_artifact(seo["artifact"], read=True).decode("utf-8"))
        if (thumbnail.get("generator") != "local_raster_v1"
                or thumbnail.get("artwork_identity") != expected_identity
                or thumbnail.get("seo_sha256") != seo["artifact"]["sha256"]
                or thumbnail.get("video_sha256") != video.get("sha256")
                or thumbnail.get("title") != seo_data.get("best_title")):
            _fail("thumbnail provenance does not match the verified inputs.")
        png, headline = render_thumbnail(seo_data["best_title"], expected_identity)
        if (thumbnail.get("headline") != headline
                or hashlib.sha256(png).hexdigest() != thumbnail["artifact"]["sha256"]):
            _fail("thumbnail does not match its original rendering recipe.")

    attempt = getattr(task, "attempts", None)
    if type(attempt) is not int or not 1 <= attempt <= 999999:
        _fail("invalid task attempt.")
    report = {
        "schema_version": production.SCHEMA_VERSION, "kind": "youtube_quality_assurance",
        "workflow": production.WORKFLOW, "workflow_id": workflow_id, "task_id": task.task_id,
        "checks": checks, "status": "review_required",
        "review_items": ["Verify factual claims and source rights.",
                         "Review playback, captions, thumbnail and editorial quality.",
                         "Obtain explicit approval before publishing or spending."],
        "publishing_performed": False, "external_actions_performed": [],
    }
    content = json.dumps(report, ensure_ascii=False, sort_keys=True, allow_nan=False).encode("utf-8")
    workflow_hash = hashlib.sha256(workflow_id.encode()).hexdigest()[:24]
    task_hash = hashlib.sha256(task.task_id.encode()).hexdigest()[:32]
    directory = production._safe_project_directory("state", "youtube_production", workflow_hash)
    output = directory / f"{task_hash}.attempt-{attempt:03d}.qa.json"
    try:
        with output.open("xb") as stream:
            stream.write(content)
    except FileExistsError as exc:
        raise production.YouTubeProductionError("QA report already exists; refusing overwrite.") from exc
    artifact = {"path": output.relative_to(production.PROJECT_ROOT).as_posix(),
                "size_bytes": len(content), "sha256": hashlib.sha256(content).hexdigest()}
    context.checkpoint({"schema_version": production.SCHEMA_VERSION, "kind": "youtube_quality_assurance",
                        "workflow": production.WORKFLOW, "workflow_id": workflow_id,
                        "task_id": task.task_id, "stage": "quality_assurance",
                        "status": "completed", "review_status": "review_required", "artifact": artifact,
                        "publishing_performed": False, "external_actions_performed": []})
    return {"status": "completed", "stage": "quality_assurance", "artifact": artifact,
            "review_status": "review_required", "publishing_performed": False}
