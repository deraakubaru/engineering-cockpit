import React, { useCallback, useEffect, useState } from 'react';
import { apiGet, describeApiError } from '../lib/api';
import { SettingsConfigPanel } from '../components/NavigationDomainPanels';
import type { RiskConfirmRequest } from '../components/RiskConfirmationModal';

/** Owns the self-health snapshot for the Settings page. */
export const SettingsPage: React.FC<{
  overview: any | null;
  refreshToken: number;
  onRequestConfirm: (req: RiskConfirmRequest) => void;
  showToast: (text: string, kind?: 'info' | 'warn' | 'error') => void;
}> = ({ overview, refreshToken, onRequestConfirm, showToast }) => {
  const [selfHealth, setSelfHealth] = useState<any | null>(null);

  const load = useCallback(async () => {
    try {
      setSelfHealth(await apiGet<any>('/self-health'));
    } catch (err) {
      showToast(describeApiError(err), 'error');
    }
  }, [showToast]);

  useEffect(() => {
    void load();
  }, [load, refreshToken]);

  return (
    <SettingsConfigPanel
      selfHealth={selfHealth}
      overview={overview}
      onRefreshSelfHealth={load}
      onRequestConfirm={onRequestConfirm}
      showToast={showToast}
    />
  );
};
