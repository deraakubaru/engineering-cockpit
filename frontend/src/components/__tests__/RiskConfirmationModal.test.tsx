import '@testing-library/jest-dom/vitest';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { RiskConfirmationModal, RiskConfirmRequest } from '../RiskConfirmationModal';
import { ConfigVersionPanel } from '../ConfigVersionPanel';
import { ObservabilityBackupPanel } from '../ObservabilityBackupPanel';
import * as api from '../../lib/api';

describe('RiskConfirmationModal (Phase B + TD-B01)', () => {
  const baseRequest: RiskConfirmRequest = {
    title: 'Archive Workspace (Non-Destructive)',
    actionName: 'workspace.archive',
    riskLevel: 'CONFIRMED',
    targetLabel: 'Daily Ecosystem',
    description: 'Archive workspace safely.',
    confirmLabel: 'Archive Workspace',
    onConfirm: vi.fn().mockResolvedValue(undefined),
  };

  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('auto-closes via onCancel after successful async confirmation', async () => {
    const onConfirm = vi.fn().mockResolvedValue(undefined);
    const onCancel = vi.fn();

    render(<RiskConfirmationModal request={{ ...baseRequest, onConfirm }} onCancel={onCancel} />);

    fireEvent.click(screen.getByRole('button', { name: 'Archive Workspace' }));

    await waitFor(() => {
      expect(onConfirm).toHaveBeenCalledTimes(1);
      expect(onCancel).toHaveBeenCalledTimes(1);
    });
  });

  it('prevents duplicate submissions while busy and blocks Escape while busy', async () => {
    let resolveConfirm!: () => void;
    const pendingPromise = new Promise<void>((resolve) => {
      resolveConfirm = resolve;
    });
    const onConfirm = vi.fn(() => pendingPromise);
    const onCancel = vi.fn();

    render(<RiskConfirmationModal request={{ ...baseRequest, onConfirm }} onCancel={onCancel} />);

    const confirmBtn = screen.getByRole('button', { name: 'Archive Workspace' });
    fireEvent.click(confirmBtn);
    fireEvent.click(confirmBtn);

    expect(onConfirm).toHaveBeenCalledTimes(1);
    expect(screen.getByRole('button', { name: 'Executing...' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Cancel' })).toBeDisabled();

    // Escape must NOT close modal while busy
    fireEvent.keyDown(window, { key: 'Escape' });
    expect(onCancel).not.toHaveBeenCalled();

    resolveConfirm();
    await waitFor(() => expect(onCancel).toHaveBeenCalledTimes(1));
  });

  it('closes cleanly on Escape when idle', () => {
    const onCancel = vi.fn();
    render(<RiskConfirmationModal request={baseRequest} onCancel={onCancel} />);

    fireEvent.keyDown(window, { key: 'Escape' });
    expect(onCancel).toHaveBeenCalledTimes(1);
  });

  it('TD-B01: catches onConfirm rejection without unhandledRejection, keeps modal open, and displays inline error', async () => {
    const rejections: PromiseRejectionEvent[] = [];
    const listener = (ev: PromiseRejectionEvent) => rejections.push(ev);
    window.addEventListener('unhandledrejection', listener);

    const onConfirm = vi.fn().mockRejectedValue(new Error('HTTP 500 Internal Error'));
    const onCancel = vi.fn();

    const { rerender } = render(
      <RiskConfirmationModal request={{ ...baseRequest, onConfirm }} onCancel={onCancel} />
    );

    fireEvent.click(screen.getByRole('button', { name: 'Archive Workspace' }));

    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent('HTTP 500 Internal Error');
    });
    expect(onCancel).not.toHaveBeenCalled();
    expect(screen.getByRole('button', { name: 'Archive Workspace' })).not.toBeDisabled();

    // Flush microtasks before asserting zero unhandled rejections
    await new Promise((r) => setTimeout(r, 10));
    expect(rejections).toHaveLength(0);
    window.removeEventListener('unhandledrejection', listener);

    // Error state resets when a new request is opened
    rerender(
      <RiskConfirmationModal
        request={{ ...baseRequest, title: 'New Request', onConfirm: vi.fn().mockResolvedValue(undefined) }}
        onCancel={onCancel}
      />
    );
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('ConfigVersionPanel requires CONFIRMED gate before posting rollback', () => {
    const apiPostSpy = vi.spyOn(api, 'apiPost').mockResolvedValue({});
    const onRequestConfirm = vi.fn();

    render(
      <ConfigVersionPanel
        resourceId="res-1"
        canonicalName="backend-wms-daily"
        configurations={[
          { id: 'c2', revision_number: 2, is_active: true, change_reason: 'Current', created_at: '2026-11-12T00:00:00Z', config_payload: {} },
          { id: 'c1', revision_number: 1, is_active: false, change_reason: 'Initial', created_at: '2026-11-11T00:00:00Z', config_payload: {} },
        ]}
        onRefreshDetail={vi.fn()}
        onRequestConfirm={onRequestConfirm}
        showToast={vi.fn()}
      />
    );

    fireEvent.click(screen.getByRole('button', { name: /Rollback to Rev #1/i }));
    expect(apiPostSpy).not.toHaveBeenCalled();
    expect(onRequestConfirm).toHaveBeenCalledWith(
      expect.objectContaining({
        actionName: 'config.rollback',
        riskLevel: 'CONFIRMED',
      })
    );
  });

  it('ObservabilityBackupPanel shows inline confirmation guard even if onRequestConfirm is omitted', async () => {
    vi.spyOn(api, 'apiGet').mockImplementation(async (url: string) => {
      if (url.startsWith('/backups')) {
        return [
          {
            filename: 'cockpit_backup_test.sqlite3',
            created_at: '2026-11-12T00:00:00Z',
            size_kb: 120,
            sha256: 'abcdef1234567890abcdef',
            verified: true,
            sqlite_integrity: 'ok',
            verified_counts: { resources: 60 },
          },
        ];
      }
      return [];
    });
    const apiPostSpy = vi.spyOn(api, 'apiPost').mockResolvedValue({});

    render(
      <ObservabilityBackupPanel
        selfHealth={{
          cockpit_process: { rss_memory_mb: 80, pid: 100, threads: 4 },
          uptime_seconds: 10,
          storage: { db_size_kb: 500, engine: 'SQLite' },
          components: { monitored_resources: 60, monitoring_scheduler: 'RUNNING' },
        }}
        onRefreshSelfHealth={vi.fn().mockResolvedValue(undefined)}
        showToast={vi.fn()}
      />
    );

    const restoreBtn = await screen.findByRole('button', { name: 'Restore' });
    fireEvent.click(restoreBtn);

    expect(apiPostSpy).not.toHaveBeenCalled();
    expect(screen.getByRole('button', { name: 'Confirm Restore' })).toBeInTheDocument();
  });
});

