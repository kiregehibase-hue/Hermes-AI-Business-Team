"""Verified, local-only YouTube thumbnail production."""
import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from integrations import youtube_production as production


def _digest(path):
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def _source_image(root, relative):
    candidate = root / relative
    if candidate.is_symlink() or not candidate.is_file():
        raise production.YouTubeProductionError(
            "Thumbnail source artwork is missing or unsafe."
        )
    resolved = candidate.resolve(strict=True)
    resolved.relative_to(root)
    if resolved.suffix.lower() != ".png" or resolved.stat().st_size <= 0:
        raise production.YouTubeProductionError(
            "Thumbnail source artwork is not a valid PNG file."
        )
    return resolved


def _verified_longform_checkpoint(context, workflow_id):
    record = context.workflow_stage_checkpoint("longform_production")
    if (
        not isinstance(record, dict)
        or not isinstance(record.get("task_id"), str)
        or isinstance(record.get("checkpoint_number"), bool)
        or not isinstance(record.get("checkpoint_number"), int)
        or record["checkpoint_number"] < 1
    ):
        raise production.YouTubeProductionError(
            "Verified long-form checkpoint is unavailable."
        )

    payload = record.get("payload")
    if (
        not isinstance(payload, dict)
        or payload.get("schema_version") != production.SCHEMA_VERSION
        or payload.get("kind") != "youtube_longform_registration"
        or payload.get("workflow") != production.WORKFLOW
        or payload.get("workflow_id") != workflow_id
        or payload.get("task_id") != record["task_id"]
        or payload.get("stage") != "longform_production"
        or payload.get("status") != "completed"
        or payload.get("publishing_performed") is not False
        or payload.get("external_actions_performed") != []
    ):
        raise production.YouTubeProductionError(
            "Long-form checkpoint failed identity validation."
        )

    artifact = payload.get("artifact")
    if not isinstance(artifact, dict):
        raise production.YouTubeProductionError(
            "Long-form manifest reference is missing."
        )

    manifest_path = production._safe_project_file(artifact.get("path"))
    content = manifest_path.read_bytes()
    if (
        len(content) != artifact.get("size_bytes")
        or hashlib.sha256(content).hexdigest() != artifact.get("sha256")
    ):
        raise production.YouTubeProductionError(
            "Long-form manifest integrity check failed."
        )

    manifest = json.loads(content.decode("utf-8"))
    if (
        manifest.get("kind") != "youtube_longform_registration"
        or manifest.get("workflow_id") != workflow_id
        or manifest.get("task_id") != record["task_id"]
        or manifest.get("publishing_performed") is not False
        or manifest.get("external_actions_performed") != []
    ):
        raise production.YouTubeProductionError(
            "Long-form manifest failed validation."
        )
    return manifest


def execute_thumbnail_stage(task, context, workflow_id):
    if not callable(getattr(context, "workflow_stage_checkpoint", None)):
        raise production.YouTubeProductionError(
            "Thumbnail production requires workflow-specific original artwork and originality verification."
        )
    from integrations.youtube_thumbnail_original import execute_original_thumbnail
    return execute_original_thumbnail(task, context, workflow_id)

