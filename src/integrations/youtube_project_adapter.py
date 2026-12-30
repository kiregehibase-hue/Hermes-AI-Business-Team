"""Read-only inventory of existing YouTube production artifacts."""

from __future__ import annotations

import hashlib
import os
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class ProjectArtifact:
    relative_path: str
    category: str
    size_bytes: int
    modified_at: str
    sha256: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class YouTubeProjectAdapter:
    """Build a verifiable artifact inventory without executing project code."""

    SCHEMA_VERSION = 1

    ALLOWED_DIRECTORIES = (
        "scripts",
        "exports",
        "seo",
        "thumbnails",
        "assets",
    )

    SENSITIVE_NAME_PARTS = (
        ".env",
        "credential",
        "secret",
        "token",
        "cookie",
        "oauth",
        "private_key",
        "id_rsa",
    )

    CATEGORY_EXTENSIONS = {
        "video": {".mp4", ".mov", ".mkv", ".webm", ".avi"},
        "audio": {".mp3", ".wav", ".aac", ".m4a", ".flac"},
        "script": {".py", ".txt", ".md", ".srt", ".vtt"},
        "image": {".png", ".jpg", ".jpeg", ".webp", ".gif"},
        "metadata": {".json", ".yaml", ".yml", ".xml", ".csv"},
    }

    def __init__(
        self,
        project_root: str | Path,
        *,
        max_files: int = 5000,
        max_file_size_bytes: int = 2 * 1024 * 1024 * 1024,
    ) -> None:
        self.project_root = Path(project_root).expanduser().resolve(strict=True)

        if not self.project_root.is_dir():
            raise ValueError("project_root must be a directory.")

        if isinstance(max_files, bool) or not isinstance(max_files, int) or max_files <= 0:
            raise ValueError("max_files must be a positive integer.")

        if (
            isinstance(max_file_size_bytes, bool)
            or not isinstance(max_file_size_bytes, int)
            or max_file_size_bytes <= 0
        ):
            raise ValueError("max_file_size_bytes must be a positive integer.")

        self.max_files = max_files
        self.max_file_size_bytes = max_file_size_bytes

    @classmethod
    def _is_sensitive_name(cls, name: str) -> bool:
        lowered = name.casefold()
        return (
            lowered.startswith(".")
            or any(part in lowered for part in cls.SENSITIVE_NAME_PARTS)
        )

    @classmethod
    def _category(cls, path: Path) -> str:
        suffix = path.suffix.casefold()
        for category, extensions in cls.CATEGORY_EXTENSIONS.items():
            if suffix in extensions:
                return category
        return "other"

    def _hash_file(self, path: Path) -> tuple[int, str, str]:
        before = path.stat()

        if not path.is_file():
            raise ValueError(f"Not a regular file: {path.name}")

        if before.st_size > self.max_file_size_bytes:
            raise ValueError(f"File exceeds configured size limit: {path.name}")

        digest = hashlib.sha256()

        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)

        after = path.stat()

        if (
            before.st_size != after.st_size
            or before.st_mtime_ns != after.st_mtime_ns
        ):
            raise RuntimeError(f"File changed during inventory: {path.name}")

        modified_at = datetime.fromtimestamp(
            after.st_mtime,
            tz=timezone.utc,
        ).isoformat()

        return after.st_size, modified_at, digest.hexdigest()

    def scan(self) -> tuple[ProjectArtifact, ...]:
        """Return metadata and hashes for files in approved artifact folders."""
        artifacts: list[ProjectArtifact] = []

        for directory_name in self.ALLOWED_DIRECTORIES:
            directory = self.project_root / directory_name

            if directory.is_symlink() or not directory.is_dir():
                continue

            for current_root, directory_names, file_names in os.walk(
                directory,
                topdown=True,
                followlinks=False,
            ):
                current = Path(current_root)

                directory_names[:] = sorted(
                    name
                    for name in directory_names
                    if not self._is_sensitive_name(name)
                    and not (current / name).is_symlink()
                )

                for filename in sorted(file_names):
                    if self._is_sensitive_name(filename):
                        continue

                    path = current / filename

                    if path.is_symlink() or not path.is_file():
                        continue

                    resolved = path.resolve(strict=True)

                    try:
                        relative = resolved.relative_to(self.project_root)
                    except ValueError as exc:
                        raise ValueError(
                            "Artifact path escaped the configured project root."
                        ) from exc

                    if len(artifacts) >= self.max_files:
                        raise RuntimeError(
                            f"Artifact limit reached ({self.max_files}). "
                            "Increase max_files explicitly to continue."
                        )

                    size, modified_at, digest = self._hash_file(resolved)

                    artifacts.append(
                        ProjectArtifact(
                            relative_path=relative.as_posix(),
                            category=self._category(resolved),
                            size_bytes=size,
                            modified_at=modified_at,
                            sha256=digest,
                        )
                    )

        return tuple(sorted(artifacts, key=lambda item: item.relative_path))

    def build_manifest(self) -> dict[str, Any]:
        """Build a JSON-serializable inventory; does not write a file."""
        artifacts = self.scan()

        return {
            "schema_version": self.SCHEMA_VERSION,
            "project_root": str(self.project_root),
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "artifact_count": len(artifacts),
            "artifacts": [item.to_dict() for item in artifacts],
        }