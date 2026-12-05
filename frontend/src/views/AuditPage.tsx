import React, { useCallback, useEffect, useState } from 'react';
import { apiGet, describeApiError } from '../lib/api';
import { AuditLogView } from './AuditLogView';

/** Owns the audit log for the Audit page. */
export const AuditPage: React.FC<{
  selectedWorkspaceId: string | null;
  refreshToken: number;
  onTestRestrictedAction: () => void;
  showToast: (text: string, kind?: 'info' | 'warn' | 'error') => void;
}> = ({ selectedWorkspaceId, refreshToken, onTestRestrictedAction, showToast }) => {
  const [auditLogs, setAuditLogs] = useState<any[]>([]);
  const wsQuery = selectedWorkspaceId ? `?workspace_id=${encodeURIComponent(selectedWorkspaceId)}` : '';

  const load = useCallback(async () => {
    try {
      setAuditLogs(await apiGet<any[]>(`/audit-logs${wsQuery}`));
    } catch (err) {
      showToast(describeApiError(err), 'error');
    }
  }, [wsQuery, showToast]);

  useEffect(() => {
    void load();
  }, [load, refreshToken]);

  return <AuditLogView auditLogs={auditLogs} onTestRestrictedAction={onTestRestrictedAction} />;
};
