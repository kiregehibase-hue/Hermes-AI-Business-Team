"""Shared path security utilities for Hermes project artifacts."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path


def valid_text(value):
    """Return True if value is a non-empty string."""
    return isinstance(value, str) and bool(value.strip())


def safe_project_directory(root, *parts):
    """Resolve and create a directory under root, rejecting symlinks and escapes.

    Returns the resolved directory path.
    """
    configured_root = Path(root)
    if configured_root.is_symlink():
        raise ValueError("Project root must not be a symlink.")

    root_resolved = configured_root.resolve(strict=True)
    if not root_resolved.is_dir():
        raise ValueError("Project root is not a directory.")

    current = root_resolved
    for part in parts:
        if (
            not isinstance(part, str)
            or not part
            or part in {".", ".."}
            or "/" in part
            or "\\" in part
        ):
            raise ValueError("Unsafe project directory component.")

        current = current / part
        if current.is_symlink():
            raise ValueError("Project path contains a symlink.")

        if current.exists():
            if not current.is_dir():
                raise ValueError("Project path component is not a directory.")
        else:
            current.mkdir()
            if current.is_symlink() or not current.is_dir():
                raise ValueError("Created project directory is unsafe.")

        try:
            current.resolve(strict=True).relative_to(root_resolved)
        except (OSError, ValueError) as exc:
            raise ValueError("Project directory escapes project root.") from exc

    return current


def safe_project_file(root, relative_path):
    """Resolve and return a regular file under root, rejecting symlinks and escapes.

    Returns the resolved file path.
    """
    if (
        not valid_text(relative_path)
        or "\\" in relative_path
        or relative_path.startswith("/")
    ):
        raise ValueError("Unsafe project artifact path.")

    parts = relative_path.split("/")
    if any(part in {"", ".", ".."} or ":" in part for part in parts):
        raise ValueError("Unsafe project artifact path.")

    parent = safe_project_directory(root, *parts[:-1])
    candidate = parent / parts[-1]

    if candidate.is_symlink() or not candidate.is_file():
        raise ValueError("Project artifact is not a regular file.")

    try:
        resolved = candidate.resolve(strict=True)
        resolved.relative_to(Path(root).resolve(strict=True))
    except (OSError, ValueError) as exc:
        raise ValueError("Project artifact escapes project root.") from exc

    return resolved


def file_sha256(path):
    """Return the SHA-256 hex digest of a file."""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()
