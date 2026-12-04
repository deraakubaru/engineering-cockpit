/** Repository controls: branches (read and switch) and the services each repo produces. */
import { apiGet, apiPost } from './api';

export interface RepoBranches {
  current: string | null;
  branches: string[];
  dirty: boolean;
  changed_files: number;
}

export interface RepoService {
  id: string;
  canonical_name: string;
  registry_status: string;
}

export interface RepoReadiness {
  current_branch: string | null;
  dirty: boolean;
  changed_files: number;
  base_branch: string | null;
  base_vs_remote: { remote_branch: string | null; ahead: number | null; behind: number | null };
  fetch: { ok: boolean | null; error: string | null; skipped?: boolean };
  docs: { docs_checked: string[]; findings: number; possibly_stale: boolean; docs_last_changed: string | null; code_last_changed: string | null };
}

export interface RepoLayer {
  layer: string | null;
  suggested: string | null;
  reason: string;
  options: string[];
}

export const repoApi = {
  layer: (resourceId: string) => apiGet<RepoLayer>(`/resources/${encodeURIComponent(resourceId)}/layer`),
  setLayer: (resourceId: string, layer: string) =>
    apiPost<{ layer: string }>(`/resources/${encodeURIComponent(resourceId)}/layer`, { layer }),
  readiness: (resourceId: string, fetch: boolean) =>
    apiGet<RepoReadiness>(`/resources/${encodeURIComponent(resourceId)}/readiness?fetch=${fetch ? 'true' : 'false'}`),
  setBaseBranch: (resourceId: string, branch: string) =>
    apiPost<{ base_branch: string }>(`/resources/${encodeURIComponent(resourceId)}/base-branch`, { branch }),
  /** Ids of registered repositories whose folder is a real Git checkout. */
  gitCheckoutIds: () => apiGet<{ ids: string[] }>('/repositories/git-checkouts'),
  branches: (resourceId: string) => apiGet<RepoBranches>(`/resources/${encodeURIComponent(resourceId)}/git/branches`),
  checkout: (resourceId: string, branch: string) =>
    apiPost<{ switched: boolean; current: string; previous: string | null }>(
      `/resources/${encodeURIComponent(resourceId)}/git/checkout`,
      { branch },
    ),
  services: (resourceId: string) =>
    apiGet<{ services: RepoService[] }>(`/resources/${encodeURIComponent(resourceId)}/services`),
  startService: (serviceId: string) => apiPost<{ message?: string }>(`/runtime/services/${encodeURIComponent(serviceId)}/start`, {}),
  /** Stop and restart need explicit confirmation on the server, matching the Runtime page. */
  stopService: (serviceId: string) =>
    apiPost<{ message?: string; status?: string }>(
      `/runtime/services/${encodeURIComponent(serviceId)}/stop?confirmed=true&allow_external_override=false`,
      {},
    ),
  restartService: (serviceId: string) =>
    apiPost<{ message?: string; status?: string }>(
      `/runtime/services/${encodeURIComponent(serviceId)}/restart?confirmed=true&allow_external_override=false`,
      {},
    ),
};
