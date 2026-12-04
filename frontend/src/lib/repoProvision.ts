/** Bring repos into a workspace: clone from GitHub, or register an existing folder. */
import { apiPost } from './api';

export const repoProvisionApi = {
  clone: (workspaceId: string, body: { url: string; name: string }) =>
    apiPost<{ id: string; canonical_name: string; physical_path: string }>(
      `/workspaces/${encodeURIComponent(workspaceId)}/repositories/clone`,
      body,
    ),
  register: (workspaceId: string, body: { name: string }) =>
    apiPost<{ id: string; canonical_name: string; physical_path: string }>(
      `/workspaces/${encodeURIComponent(workspaceId)}/repositories/register`,
      body,
    ),
};
