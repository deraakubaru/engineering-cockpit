export type NavDomain =
  | 'OVERVIEW'
  | 'WORKIN'
  | 'REPOS'
  | 'WORKSPACES'
  | 'REGISTRY'
  | 'RUNTIME'
  | 'OBSERVABILITY'
  | 'LOGS'
  | 'QUALITY'
  | 'AGENTS'
  | 'SESSIONS'
  | 'GOVERNANCE'
  | 'AUDIT'
  | 'SETTINGS'
  | 'RESOURCE_DETAIL';

export type ToastKind = 'info' | 'warn' | 'error';
export type ShowToast = (text: string, kind?: ToastKind) => void;

export interface WorkspaceItem {
  id: string;
  slug: string;
  name: string;
  description: string;
  lifecycle_status: string;
  root_paths: string[];
}

export interface ResourceItem {
  id: string;
  resource_type: string;
  canonical_name: string;
  fingerprint: string;
  physical_path: string | null;
  registry_status: string;
  metadata: Record<string, any>;
  health_status: string;
  ownership_mode: string;
  active_pid: number | null;
  active_port: number | null;
  state_summary: Record<string, any>;
  last_checked_at: string | null;
  associations: { workspace_id: string; association_type: string }[];
}
