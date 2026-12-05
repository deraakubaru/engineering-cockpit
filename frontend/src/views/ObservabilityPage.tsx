import React, { useCallback, useEffect, useState } from 'react';
import { apiGet, describeApiError } from '../lib/api';
import { SystemObservabilityPanel } from '../components/NavigationDomainPanels';

/** Owns the alert list for the Observability page. Reloads when the workspace or the refresh token changes. */
export const ObservabilityPage: React.FC<{
  selectedWorkspaceId: string | null;
  refreshToken: number;
  onRefresh: () => Promise<void> | void;
  onOpenDetail: (resourceId: string, tab?: string) => void;
  onInspectLogsForResource: (sourceHint: string, levelHint?: string) => void;
  showToast: (text: string, kind?: 'info' | 'warn' | 'error') => void;
}> = ({ selectedWorkspaceId, refreshToken, onRefresh, onOpenDetail, onInspectLogsForResource, showToast }) => {
  const [alerts, setAlerts] = useState<any[]>([]);
  const wsQuery = selectedWorkspaceId ? `?workspace_id=${encodeURIComponent(selectedWorkspaceId)}` : '';

  const load = useCallback(async () => {
    try {
      setAlerts(await apiGet<any[]>(`/alerts${wsQuery}`));
    } catch (err) {
      showToast(describeApiError(err), 'error');
    }
  }, [wsQuery, showToast]);

  useEffect(() => {
    void load();
  }, [load, refreshToken]);

  return (
    <SystemObservabilityPanel
      alerts={alerts}
      selectedWorkspaceId={selectedWorkspaceId}
      onRefresh={async () => {
        await onRefresh();
      }}
      onOpenDetail={onOpenDetail}
      onInspectLogsForResource={onInspectLogsForResource}
      showToast={showToast}
    />
  );
};
