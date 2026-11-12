import '@testing-library/jest-dom/vitest';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { QualityTestingCenter } from '../QualityTestingCenter';
import { LiveLogViewer } from '../LiveLogViewer';
import { GitDiffViewer } from '../GitDiffViewer';
import { SystemObservabilityPanel } from '../NavigationDomainPanels';
import * as api from '../../lib/api';

describe('Phase C1 — Workspace Scoping & Safe Cross-Domain Navigation', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    (window as any).EventSource = class MockEventSource {
      onmessage: ((ev: any) => void) | null = null;
      close() {}
    };
  });

  it('QualityTestingCenter queries workspace_id cleanly, highlights initialRepoHint, and triggers zero auto-runs', async () => {
    const apiGetSpy = vi.spyOn(api, 'apiGet').mockImplementation(async (path: string) => {
      if (path.startsWith('/quality/registry')) {
        return [
          {
            repo_name: 'backend-wms-daily',
            repository_resource_id: 'res-wms',
            domain: 'WMS',
            tech_stack: 'PHP 8.3',
            test_framework: 'PHPUnit 10',
            official_test_command: 'vendor/bin/phpunit',
            test_db_tier: 'SQLite :memory:',
            config_file: 'phpunit.xml',
            config_verified_on_disk: true,
            resolved_toolchain: 'C:/laragon/bin/php/php.exe',
            available_test_files: [],
          },
        ];
      }
      return [];
    });
    const apiPostSpy = vi.spyOn(api, 'apiPost').mockResolvedValue({});

    render(
      <QualityTestingCenter
        selectedWorkspaceId="ws-alpha"
        initialRepoHint="backend-wms-daily"
        onSelectResource={vi.fn()}
        showToast={vi.fn()}
      />
    );

    await waitFor(() => {
      expect(apiGetSpy).toHaveBeenCalledWith('/quality/registry?workspace_id=ws-alpha');
      expect(apiGetSpy).toHaveBeenCalledWith('/quality/test-history?limit=40&workspace_id=ws-alpha');
    });
    expect(await screen.findByText('backend-wms-daily')).toBeInTheDocument();
    expect(apiPostSpy).not.toHaveBeenCalled();
  });

  it('LiveLogViewer scopes sources/tail by workspace_id, applies initialLevelHint, and shows UNBOUND badge in Global mode', async () => {
    const apiGetSpy = vi.spyOn(api, 'apiGet').mockImplementation(async (path: string) => {
      if (path.startsWith('/logs/sources')) {
        return [
          {
            source_id: 'managed:svc-a',
            resource_id: 'res-svc-a',
            name: 'svc-a',
            category: 'MANAGED_PROCESS',
            ownership_status: 'BOUND',
            file_path: 'logs/svc-a.log',
            size_kb: 1.5,
            updated_at: '2026-11-12T00:00:00Z',
          },
          {
            source_id: 'unbound:orphan',
            resource_id: null,
            name: 'orphan (Unbound Log)',
            category: 'UNBOUND',
            ownership_status: 'AMBIGUOUS_UNBOUND',
            file_path: 'logs/orphan.log',
            size_kb: 0.5,
            updated_at: '2026-11-12T00:00:00Z',
          },
        ];
      }
      return {
        found: true,
        counts: { INFO: 1, WARNING: 0, ERROR: 1 },
        total_matched: 1,
        entries: [{ line_no: 2, severity: 'ERROR', text: 'Sample error line' }],
      };
    });

    render(
      <LiveLogViewer
        selectedWorkspaceId="ws-alpha"
        initialSourceHint="res-svc-a|svc-a"
        initialLevelHint="ERROR"
        showToast={vi.fn()}
      />
    );

    await waitFor(() => {
      expect(apiGetSpy).toHaveBeenCalledWith('/logs/sources?workspace_id=ws-alpha');
      expect(apiGetSpy).toHaveBeenCalledWith(
        expect.stringContaining('/logs/tail?source_id=managed%3Asvc-a&max_lines=150&workspace_id=ws-alpha&level_filter=ERROR')
      );
    });
    expect(await screen.findByText('UNBOUND')).toBeInTheDocument();
  });

  it('GitDiffViewer and SystemObservabilityPanel provide read-only cross-domain navigation without side-effect mutations', async () => {
    const apiPostSpy = vi.spyOn(api, 'apiPost').mockResolvedValue({});
    const apiPatchSpy = vi.spyOn(api, 'apiPatch').mockResolvedValue({});
    const onOpenQuality = vi.fn();
    const onInspectLogs = vi.fn();

    vi.spyOn(api, 'apiGet').mockImplementation(async (path: string) => {
      if (path.includes('/git-diff')) {
        return { changed_files: [], diff_patch: '' };
      }
      if (path.includes('/investigation')) {
        return {
          alert: {
            id: 'al-1',
            rule_code: 'SVC_DOWN',
            title: 'Service stopped',
            lifecycle_status: 'OPEN',
          },
          resource: {
            id: 'res-svc-1',
            canonical_name: 'backend-wms-daily-service',
            resource_type: 'SERVICE',
            health_status: 'STOPPED',
          },
          timeline: [],
        };
      }
      return {};
    });

    render(
      <>
        <GitDiffViewer
          resourceId="res-repo-1"
          repoName="backend-wms-daily"
          branches={[{ name: 'main', last_activity: 'now', is_current: true }]}
          currentBranch="main"
          onOpenQuality={onOpenQuality}
        />
        <SystemObservabilityPanel
          alerts={[
            {
              id: 'al-1',
              rule_code: 'SVC_DOWN',
              severity: 'HIGH',
              lifecycle_status: 'OPEN',
              title: 'Service stopped',
              message: 'Port closed',
              occurrence_count: 1,
            },
          ]}
          selectedWorkspaceId="ws-alpha"
          onRefresh={vi.fn().mockResolvedValue(undefined)}
          onOpenDetail={vi.fn()}
          onInspectLogsForResource={onInspectLogs}
          showToast={vi.fn()}
        />
      </>
    );

    const openQualityBtn = screen.getByRole('button', { name: /Open in Quality Center/i });
    fireEvent.click(openQualityBtn);
    expect(onOpenQuality).toHaveBeenCalledWith('backend-wms-daily');

    const investigateBtn = screen.getByRole('button', { name: /Investigate/i });
    fireEvent.click(investigateBtn);

    const inspectLogsBtn = await screen.findByRole('button', { name: /Inspect Logs/i });
    fireEvent.click(inspectLogsBtn);
    expect(onInspectLogs).toHaveBeenCalledWith('res-svc-1|backend-wms-daily-service', 'ERROR');

    // Pure navigation: zero mutating POST/PATCH calls
    expect(apiPostSpy).not.toHaveBeenCalled();
    expect(apiPatchSpy).not.toHaveBeenCalled();
  });
});
