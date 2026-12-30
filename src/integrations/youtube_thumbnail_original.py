"""Create a workflow-specific original thumbnail from verified SEO and video identities."""
import hashlib
import json
import re

from integrations import youtube_production as production
from integrations.youtube_artwork import render_thumbnail
from integrations.youtube_thumbnail import _verified_longform_checkpoint


def execute_original_thumbnail(task, context, workflow_id):
    seo, content = production._load_upstream_artifact(context, "seo", workflow_id)
    result = production._validate_seo_result(json.loads(content.decode("utf-8")))
    longform = _verified_longform_checkpoint(context, workflow_id)
    record = context.workflow_stage_checkpoint("longform_production")
    if not isinstance(record, dict) or not isinstance(record.get("payload"), dict):
        raise production.YouTubeProductionError("Long-form identity is unavailable.")
    video = longform.get("video")
    if not isinstance(video, dict) or not re.fullmatch(r"[0-9a-f]{64}", str(video.get("sha256", ""))):
        raise production.YouTubeProductionError("Long-form video identity is invalid.")
    title = result["best_title"]
    identity = hashlib.sha256(
        (workflow_id + "\0" + seo["artifact"]["sha256"] + "\0" + video["sha256"]).encode("utf-8")
    ).hexdigest()
    try:
        png, headline = render_thumbnail(title, identity)
    except ValueError as exc:
        raise production.YouTubeProductionError("Original artwork could not be rendered.") from exc

    attempt = getattr(task, "attempts", None)
    if type(attempt) is not int or not 1 <= attempt <= 999999:
        raise production.YouTubeProductionError("Thumbnail task attempt is invalid.")
    workflow_hash = hashlib.sha256(workflow_id.encode("utf-8")).hexdigest()[:24]
    task_hash = hashlib.sha256(task.task_id.encode("utf-8")).hexdigest()[:32]
    directory = production._safe_project_directory("state", "youtube_production", workflow_hash)
    output = directory / f"{task_hash}.attempt-{attempt:03d}.thumbnail.png"
    try:
        with output.open("xb") as stream:
            stream.write(png)
    except FileExistsError as exc:
        raise production.YouTubeProductionError("Thumbnail already exists; refusing overwrite.") from exc
    artifact = {
        "path": output.relative_to(production.PROJECT_ROOT).as_posix(),
        "size_bytes": len(png),
        "sha256": hashlib.sha256(png).hexdigest(),
    }
    checkpoint = {
        "schema_version": production.SCHEMA_VERSION,
        "kind": "youtube_thumbnail_original",
        "workflow": production.WORKFLOW,
        "workflow_id": workflow_id,
        "task_id": task.task_id,
        "stage": "thumbnail_plan",
        "status": "completed",
        "artifact": artifact,
        "width": 1280,
        "height": 720,
        "generator": "local_raster_v1",
        "artwork_identity": identity,
        "headline": headline,
        "title": title,
        "seo_sha256": seo["artifact"]["sha256"],
        "video_sha256": video["sha256"],
        "external_actions_performed": [],
        "publishing_performed": False,
    }
    context.checkpoint(checkpoint)
    return {"status": "completed", "stage": "thumbnail_plan", "artifact": artifact,
            "publishing_performed": False}
