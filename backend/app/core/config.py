"""
Hierarchical Configuration Management & Deployment Profile Configuration.
Aligned with ADR-040 (Deployment Profiles) & ADR-049 (6-Level Configuration Hierarchy).
"""
from enum import Enum
from pathlib import Path
from typing import Any
from pydantic import BaseModel, Field, field_validator


class DeploymentProfile(str, Enum):
    """ADR-040 Canonical Deployment Profiles."""
    LOCAL = "LOCAL"
    SERVER = "SERVER"
    SELF_HOSTED = "SELF_HOSTED"
    CLOUD = "CLOUD"


class ConfigScopeLevel(str, Enum):
    """ADR-049 Six-Level Configuration Hierarchy."""
    L1_SYSTEM = "L1_SYSTEM"
    L2_DEPLOYMENT = "L2_DEPLOYMENT"
    L3_ORGANIZATION = "L3_ORGANIZATION"
    L4_WORKSPACE = "L4_WORKSPACE"
    L5_PROJECT = "L5_PROJECT"
    L6_USER = "L6_USER"


class CockpitSettings(BaseModel):
    """L1/L2 Base System & Deployment Settings."""
    app_name: str = "Engineering Cockpit"
    version: str = "0.1.0"
    deployment_profile: DeploymentProfile = DeploymentProfile.LOCAL
    host: str = "127.0.0.1"
    port: int = 8765
    cors_origins: list[str] = Field(
        default_factory=lambda: [
            "http://localhost:5175",
            "http://127.0.0.1:5175",
            "http://localhost:8765",
            "http://127.0.0.1:8765",
        ]
    )
    data_dir: Path = Field(
        default_factory=lambda: Path(__file__).resolve().parents[3] / ".cockpit_data"
    )
    # ADR-017 & ADR-038 Resource-efficient monitoring intervals
    host_poll_interval_sec: int = 10
    repo_poll_interval_sec: int = 30
    max_snapshots_per_resource: int = 200
    # Mandatory security policies (ADR-049: cannot be overridden by lower scopes)
    allow_auto_git_mutation: bool = False
    allow_destructive_fs: bool = False
    allow_external_process_kill_by_default: bool = False

    # ADR-060 / Phase H2.5-D.1-A.5 Local Authentication Adapter settings
    local_auth_token_path: Path = Field(
        default_factory=lambda: Path(__file__).resolve().parents[3] / ".cockpit_data" / "local_token"
    )
    local_worker_lock_path: Path = Field(
        default_factory=lambda: Path(__file__).resolve().parents[3] / ".cockpit_data" / "cockpit_worker.lock"
    )
    local_operator_role: str = "operator"
    # Drift task dispatch: the local agent CLI that runs a claimed drift task in a worktree.
    agent_command: str = "claude"
    agent_timeout_sec: int = 1800
    auth_adapter_type: str = "LOCAL"
    testing: bool = False

    @field_validator("testing", mode="before")
    @classmethod
    def prevent_env_testing(cls, v: Any) -> bool:
        # Strictly prevent activating testing flag from env vars or external configurations
        return False

    @property
    def db_path(self) -> Path:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        return self.data_dir / "cockpit.sqlite3"

    @property
    def backup_dir(self) -> Path:
        path = self.data_dir / "backups"
        path.mkdir(parents=True, exist_ok=True)
        return path


settings = CockpitSettings()


def resolve_effective_config(
    workspace_overrides: dict[str, Any] | None = None,
    project_overrides: dict[str, Any] | None = None,
    user_preferences: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    ADR-049 Configuration Resolver:
    Merges L1 -> L6 scopes while strictly enforcing mandatory higher-level security policies.
    """
    effective = settings.model_dump(mode="json")
    for layer in (workspace_overrides, project_overrides, user_preferences):
        if layer:
            effective.update(layer)

    # Mandatory security policy enforcement (cannot be overridden by lower scopes)
    effective["allow_auto_git_mutation"] = False
    effective["allow_destructive_fs"] = False
    return effective

