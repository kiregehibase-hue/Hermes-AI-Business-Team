from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any


class VPSConfigError(ValueError):
    """Raised when VPS configuration is invalid."""


@dataclass(frozen=True)
class VPSConfig:
    enabled: bool
    provider: str
    host: str | None
    port: int
    username: str | None
    ssh_key_path: str | None
    install_dir: str
    service_name: str
    health_check_interval_seconds: int
    restart_limit: int


_ALLOWED_KEYS = {
    "schema_version",
    "enabled",
    "provider",
    "host",
    "port",
    "username",
    "ssh_key_path",
    "install_dir",
    "service_name",
    "health_check_interval_seconds",
    "restart_limit",
}


def validate_vps_config(data: Any) -> VPSConfig:
    if not isinstance(data, dict):
        raise VPSConfigError("VPS configuration must be an object")

    unknown = set(data) - _ALLOWED_KEYS
    if unknown:
        raise VPSConfigError(
            f"Unsupported VPS configuration keys: {sorted(unknown)}"
        )

    if data.get("schema_version") != 1:
        raise VPSConfigError("Unsupported VPS schema_version")

    enabled = data.get("enabled", False)
    if not isinstance(enabled, bool):
        raise VPSConfigError("enabled must be a boolean")

    provider = data.get("provider", "generic")
    if provider != "generic":
        raise VPSConfigError("Only the generic VPS provider is supported")

    host = data.get("host")
    username = data.get("username")
    ssh_key_path = data.get("ssh_key_path")

    if enabled:
        for value, name in (
            (host, "host"),
            (username, "username"),
            (ssh_key_path, "ssh_key_path"),
        ):
            if not isinstance(value, str) or not value.strip():
                raise VPSConfigError(
                    f"{name} is required when VPS deployment is enabled"
                )

        if any(char.isspace() for char in host.strip()):
            raise VPSConfigError("host must not contain whitespace")

        if any(char.isspace() for char in username.strip()):
            raise VPSConfigError("username must not contain whitespace")

    for value, name in (
        (host, "host"),
        (username, "username"),
        (ssh_key_path, "ssh_key_path"),
    ):
        if value is not None and (
            not isinstance(value, str) or not value.strip()
        ):
            raise VPSConfigError(f"{name} must be non-empty text or null")

    port = data.get("port", 22)
    if (
        isinstance(port, bool)
        or not isinstance(port, int)
        or not 1 <= port <= 65535
    ):
        raise VPSConfigError("port must be an integer from 1 to 65535")

    install_dir = data.get("install_dir", "/opt/hermes-business-team")
    if (
        not isinstance(install_dir, str)
        or not install_dir.startswith("/")
        or install_dir == "/"
        or ".." in PurePosixPath(install_dir).parts
    ):
        raise VPSConfigError("install_dir must be a safe absolute Linux path")

    service_name = data.get("service_name", "hermes-business-team")
    if (
        not isinstance(service_name, str)
        or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,62}", service_name)
    ):
        raise VPSConfigError("service_name contains invalid characters")

    health_interval = data.get("health_check_interval_seconds", 30)
    if (
        isinstance(health_interval, bool)
        or not isinstance(health_interval, int)
        or not 5 <= health_interval <= 3600
    ):
        raise VPSConfigError(
            "health_check_interval_seconds must be between 5 and 3600"
        )

    restart_limit = data.get("restart_limit", 5)
    if (
        isinstance(restart_limit, bool)
        or not isinstance(restart_limit, int)
        or not 0 <= restart_limit <= 20
    ):
        raise VPSConfigError("restart_limit must be between 0 and 20")

    return VPSConfig(
        enabled=enabled,
        provider=provider,
        host=host.strip() if host else None,
        port=port,
        username=username.strip() if username else None,
        ssh_key_path=ssh_key_path.strip() if ssh_key_path else None,
        install_dir=install_dir,
        service_name=service_name,
        health_check_interval_seconds=health_interval,
        restart_limit=restart_limit,
    )


def load_vps_config(path: str | Path) -> VPSConfig:
    config_path = Path(path)

    try:
        with config_path.open("r", encoding="utf-8-sig") as handle:
            data = json.load(handle)
    except json.JSONDecodeError as exc:
        raise VPSConfigError(
            f"Invalid VPS JSON at line {exc.lineno}, column {exc.colno}"
        ) from exc

    return validate_vps_config(data)

