"""Request bodies shared by the v1 endpoints."""

from typing import Any
from pydantic import BaseModel, Field



class WorkspacePreviewScanRequest(BaseModel):
    root_paths: list[str] = Field(default_factory=list)


class WorkspaceInitialMemberItem(BaseModel):
    resource_id: str | None = None
    discovered_fingerprint: str | None = None
    canonical_name: str | None = None
    resource_type: str = "REPOSITORY"
    physical_path: str | None = None
    association_type: str = "PRIMARY"  # PRIMARY | SHARED
    auto_register: bool = True
    metadata: dict[str, Any] = Field(default_factory=dict)


class WorkspaceCreateRequest(BaseModel):
    name: str
    slug: str
    description: str = ""
    root_paths: list[str] = Field(default_factory=list)
    auto_register: bool = False
    link_discovered: bool = False
    isolation_policy: dict[str, Any] | None = None
    initial_members: list[WorkspaceInitialMemberItem] = Field(default_factory=list)


class WorkspaceUpdateRequest(BaseModel):
    name: str | None = None
    description: str | None = None
    root_paths: list[str] | None = None
    lifecycle_status: str | None = None  # DRAFT | ACTIVE | ARCHIVED
    confirmed: bool = False


class WorkspaceResourceAssignRequest(BaseModel):
    resource_id: str
    association_type: str = "PRIMARY"  # PRIMARY | SHARED


class HarnessSnapshotRequest(BaseModel):
    actor: str = "local_engineer"
    note: str = ""


class ActionExecuteRequest(BaseModel):
    action_name: str
    workspace_id: str | None = None
    resource_id: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)
    confirmed: bool = False


class AlertUpdateRequest(BaseModel):
    lifecycle_status: str  # OPEN | ACKNOWLEDGED | SUPPRESSED | RESOLVED
    note: str | None = None


class AlertNoteRequest(BaseModel):
    note: str


class SessionCreateRequest(BaseModel):
    session_code: str
    workspace_id: str | None = None
    title: str
    active_resource_ids: list[str] = Field(default_factory=list)
    handoff_notes: str = ""


class ConfigRevisionCreateRequest(BaseModel):
    config_payload: dict[str, Any] = Field(default_factory=dict)
    change_reason: str = "Updated operational runtime configuration"
    workspace_id: str | None = None


class TestRunRequest(BaseModel):
    test_filter: str | None = None
    test_file: str | None = None


class CustomAdapterRegisterRequest(BaseModel):
    adapter_id: str
    name: str
    supported_resource_types: list[str] = Field(default_factory=lambda: ["REPOSITORY", "TEST_CONFIG"])
    capabilities: list[str] = Field(default_factory=lambda: ["test.execute"])
    binary_resolved: str
    description: str = ""


class SessionLifecycleUpdateRequest(BaseModel):
    status: str = "ACTIVE"
    handoff_notes: str | None = None
    active_resource_ids: list[str] | None = None


class SessionInteractionRequest(BaseModel):
    agent_name: str = "Antigravity"
    task_objective: str
    prompt_text: str = ""
    agent_response: str = ""
    implementation_report: dict[str, Any] = Field(default_factory=dict)


class TaskBriefGenerateRequest(BaseModel):
    resource_ids: list[str] = Field(default_factory=list)
    task_title: str
    task_goal: str
    target_agent: str = "Antigravity"
    session_id: str | None = None
    workspace_id: str | None = None


class PreflightExecuteRequest(BaseModel):
    repo_name: str
    include_impacted: bool = False
    workspace_id: str | None = None


class McpToolCallRequest(BaseModel):
    tool_name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
