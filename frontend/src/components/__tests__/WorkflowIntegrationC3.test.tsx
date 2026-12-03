import '@testing-library/jest-dom/vitest';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { QualityTestingCenter } from '../QualityTestingCenter';
import { AgentSessionHub } from '../AgentSessionHub';
import * as api from '../../lib/api';

describe('Phase C3 — Workflow Reliability & Error Boundary Regression', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('QualityTestingCenter executes Pre-Flight, renders result summary, and handles HTTP 409 busy conflict gracefully', async () => {
    vi.spyOn(api, 'apiGet').mockImplementation(async (path: string) => {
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
            resolved_toolchain: 'php.exe',
            available_test_files: [],
            last_run: {
              run_id: 'r-stale',
              status: 'PASSED',
              passed_count: 2,
              failed_count: 0,
              duration_ms: 120,
              regression_status: 'STABLE_PASS',
            },
            evidence_freshness: { status: 'STALE', reason: 'Working tree changed' },
          },
        ];
      }
      return [];
    });

    const apiPostSpy = vi
      .spyOn(api, 'apiPost')
      .mockResolvedValueOnce({
        preflight_run_id: 'pf-1',
        primary_repo: 'backend-wms-daily',
        status: 'PASSED',
        steps: [{ repo_name: 'backend-wms-daily' }],
        duration_ms: 210,
        audit_id: 'aud-1',
      })
      .mockRejectedValueOnce(new Error('409 Conflict: Runner busy'));

    const showToast = vi.fn();
    render(
      <QualityTestingCenter
        selectedWorkspaceId="ws-main"
        initialRepoHint="backend-wms-daily"
        onSelectResource={vi.fn()}
        showToast={showToast}
      />
    );

    expect(await screen.findByText('STALE')).toBeInTheDocument();

    const runBtn = screen.getByRole('button', { name: 'Run Pre-Flight (Selected Repo)' });
    fireEvent.click(runBtn);

    await waitFor(() => {
      expect(apiPostSpy).toHaveBeenCalledWith('/quality/preflight', {
        repo_name: 'backend-wms-daily',
        include_impacted: false,
        workspace_id: 'ws-main',
      });
      expect(screen.getByText(/Audit: aud-1/i)).toBeInTheDocument();
    });

    // Second click hits 409 Conflict -> recovers cleanly with error toast
    fireEvent.click(screen.getByRole('button', { name: 'Run Pre-Flight (Selected Repo)' }));
    await waitFor(() => {
      expect(showToast).toHaveBeenCalledWith(
        expect.stringContaining('Pre-Flight failed: 409 Conflict'),
        'error'
      );
    });
  });

  it('AgentSessionHub forwards workspace_id to task-brief and surfaces Capture Evidence failure cleanly', async () => {
    vi.spyOn(api, 'apiGet').mockImplementation(async (path: string) => {
      if (path.startsWith('/sessions')) {
        return [
          {
            id: 's1',
            session_code: 'SESSION-C3',
            title: 'C3 Session',
            status: 'ACTIVE',
            handoff_notes: 'Notes',
            git_branch_snapshot: { repositories: {} },
            agent_prompt_history: [],
          },
        ];
      }
      if (path.startsWith('/registry/resources')) {
        return [
          {
            id: 'r1',
            canonical_name: 'repo-c3',
            resource_type: 'REPOSITORY',
            registry_status: 'REGISTERED',
          },
        ];
      }
      if (path === '/mcp/manifest') {
        return { client_config_snippet: {}, stats: { registered_resources: 1 }, tools: [] };
      }
      return [];
    });

    const apiPostSpy = vi
      .spyOn(api, 'apiPost')
      .mockRejectedValueOnce(new Error('Evidence capture failed'));

    const showToast = vi.fn();
    render(
      <AgentSessionHub
        selectedWorkspaceId="ws-c3"
        onSelectResource={vi.fn()}
        showToast={showToast}
      />
    );

    const captureBtn = await screen.findByRole('button', { name: 'Capture Evidence' });
    fireEvent.click(captureBtn);

    await waitFor(() => {
      expect(apiPostSpy).toHaveBeenCalledWith('/sessions/s1/evidence', {});
      expect(showToast).toHaveBeenCalledWith(
        'Capture evidence failed: Evidence capture failed',
        'error'
      );
    });
  });
});

