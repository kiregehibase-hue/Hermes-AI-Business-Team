from __future__ import annotations

from dataclasses import dataclass

from infrastructure.vps.config import VPSConfig


@dataclass(frozen=True)
class DeploymentStep:
    step_id: str
    description: str
    requires_explicit_approval: bool = True


@dataclass(frozen=True)
class DeploymentPlan:
    status: str
    provider: str
    host: str | None
    port: int
    username: str | None
    install_dir: str
    service_name: str
    health_check_interval_seconds: int
    restart_limit: int
    steps: tuple[DeploymentStep, ...]
    execution_enabled: bool = False
    requires_explicit_approval: bool = True


_DEPLOYMENT_STEPS = (
    DeploymentStep(
        "preflight",
        "Verify Linux compatibility, available disk space, and required system capabilities.",
    ),
    DeploymentStep(
        "verify_ssh_identity",
        "Verify the remote SSH host identity against a trusted known-hosts entry.",
    ),
    DeploymentStep(
        "prepare_service_account",
        "Prepare a dedicated restricted service account with least-privilege access.",
    ),
    DeploymentStep(
        "prepare_install_directory",
        "Prepare the configured installation directory with restricted ownership and permissions.",
    ),
    DeploymentStep(
        "stage_reviewed_release",
        "Stage only a reviewed and approved application release; exclude credentials and local state.",
    ),
    DeploymentStep(
        "install_systemd_unit",
        "Install a systemd unit with controlled restart behavior and explicit resource settings.",
    ),
    DeploymentStep(
        "enable_service",
        "Enable the service for automatic startup after VPS reboot.",
    ),
    DeploymentStep(
        "start_service",
        "Start the service after deployment approval and preflight checks succeed.",
    ),
    DeploymentStep(
        "verify_health",
        "Verify gateway health, worker status, persistent state, and duplicate-process protection.",
    ),
    DeploymentStep(
        "verify_recovery",
        "Verify crash recovery, reboot recovery, backup availability, and restore procedures.",
    ),
)


def build_deployment_plan(config: VPSConfig) -> DeploymentPlan:
    if not isinstance(config, VPSConfig):
        raise TypeError("config must be a validated VPSConfig")

    if not config.enabled:
        return DeploymentPlan(
            status="disabled",
            provider=config.provider,
            host=None,
            port=config.port,
            username=None,
            install_dir=config.install_dir,
            service_name=config.service_name,
            health_check_interval_seconds=config.health_check_interval_seconds,
            restart_limit=config.restart_limit,
            steps=(),
        )

    if not config.host or not config.username or not config.ssh_key_path:
        raise ValueError("Enabled VPS configuration is missing connection settings")

    return DeploymentPlan(
        status="ready_for_review",
        provider=config.provider,
        host=config.host,
        port=config.port,
        username=config.username,
        install_dir=config.install_dir,
        service_name=config.service_name,
        health_check_interval_seconds=config.health_check_interval_seconds,
        restart_limit=config.restart_limit,
        steps=_DEPLOYMENT_STEPS,
    )
