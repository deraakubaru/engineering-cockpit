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

export const repoApi = {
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
