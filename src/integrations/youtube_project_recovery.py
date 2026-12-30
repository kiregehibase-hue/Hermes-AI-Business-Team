"""Dedicated read-only recovery handler for the existing YouTube project."""

from __future__ import annotations

import json
import re
from pathlib import Path

from integrations.youtube_project_adapter import YouTubeProjectAdapter


MAX_ARTIFACTS = 5000


def build_youtube_project_recovery_handler(project_root):
    root = Path(project_root).expanduser().resolve(strict=True)

    if not root.is_dir():
        raise ValueError("YouTube project root must be a directory.")

    adapter = YouTubeProjectAdapter(root, max_files=MAX_ARTIFACTS)

    def handler(task, context):
        if task.task_id != "youtube-project-recovery":
            raise ValueError("Unexpected recovery task.")

        saved = context.latest_checkpoint()
        if not isinstance(saved, dict):
            raise ValueError("Recovery checkpoint is missing.")

        payload = saved.get("payload")
        if not isinstance(payload, dict):
            raise ValueError("Invalid recovery checkpoint payload.")

        if (
            payload.get("schema_version") != 1
            or payload.get("workflow") != "youtube_project_recovery"
            or payload.get("provenance") != "recovered_from_artifacts"
        ):
            raise ValueError("Unsupported recovery checkpoint.")

        manifest = payload.get("manifest")
        if not isinstance(manifest, dict):
            raise ValueError("Artifact manifest is missing.")

        if Path(manifest.get("project_root", "")).resolve() != root:
            raise ValueError("Manifest project root does not match.")

        artifacts = manifest.get("artifacts")
        if (
            not isinstance(artifacts, list)
            or len(artifacts) > MAX_ARTIFACTS
            or manifest.get("artifact_count") != len(artifacts)
        ):
            raise ValueError("Artifact manifest count is invalid.")

        allowed_directories = set(adapter.ALLOWED_DIRECTORIES)
        saved_by_path = {}
        problems = []

        for item in artifacts:
            if not isinstance(item, dict):
                problems.append("Invalid artifact record")
                continue

            relative = item.get("relative_path")
            expected_hash = item.get("sha256")
            expected_size = item.get("size_bytes")

            if (
                not isinstance(relative, str)
                or not relative
                or not isinstance(expected_hash, str)
                or not re.fullmatch(r"[0-9a-fA-F]{64}", expected_hash)
                or isinstance(expected_size, bool)
                or not isinstance(expected_size, int)
                or expected_size < 0
            ):
                problems.append("Invalid artifact metadata")
                continue

            relative_path = Path(relative)

            if (
                relative_path.is_absolute()
                or ".." in relative_path.parts
                or not relative_path.parts
                or relative_path.parts[0] not in allowed_directories
            ):
                problems.append(f"Unsafe or disallowed path: {relative}")
                continue

            normalized = relative_path.as_posix()

            if normalized in saved_by_path:
                problems.append(f"Duplicate artifact path: {normalized}")
                continue

            saved_by_path[normalized] = {
                "sha256": expected_hash.lower(),
                "size_bytes": expected_size,
            }

        if len(saved_by_path) != len(artifacts):
            problems.append("Manifest contains invalid or duplicate records.")

        current_artifacts = adapter.scan()
        current_by_path = {
            item.relative_path: item
            for item in current_artifacts
        }

        verified = []
        missing = sorted(set(saved_by_path) - set(current_by_path))
        added = sorted(set(current_by_path) - set(saved_by_path))
        changed = []

        for relative, expected in saved_by_path.items():
            current = current_by_path.get(relative)
            if current is None:
                continue

            if (
                current.sha256 != expected["sha256"]
                or current.size_bytes != expected["size_bytes"]
            ):
                changed.append(relative)
            else:
                verified.append(relative)

        problems.extend(f"Missing artifact: {path}" for path in missing)
        problems.extend(f"New artifact: {path}" for path in added)
        problems.extend(f"Changed artifact: {path}" for path in changed)

        report = {
            "schema_version": 1,
            "workflow": "youtube_project_recovery",
            "task_id": task.task_id,
            "recovery_status": (
                "artifacts_verified"
                if not problems
                else "verification_attention_required"
            ),
            "saved_artifact_count": len(artifacts),
            "current_artifact_count": len(current_artifacts),
            "verified_count": len(verified),
            "missing_count": len(missing),
            "added_count": len(added),
            "changed_count": len(changed),
            "problem_count": len(problems),
            "problems": problems,
            "production_stages_completed": [],
            "production_pipeline_executed": False,
            "publishing_performed": False,
        }

        context.checkpoint(report)
        return json.dumps(report, indent=2)

    return handler
