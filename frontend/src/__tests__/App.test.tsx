import '@testing-library/jest-dom/vitest';
import { afterEach, beforeEach, describe, expect, it, vi, type MockInstance } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import App from '../App';
import * as api from '../lib/api';

/**
 * Shell-level safety net for App: navigation, the inline Overview / Registry /
 * Resource Detail / Audit views, global search, operator auth and toasts.
 * Written against the pre-split App so the refactor can be checked against it.
 */

const OVERVIEW = {
  workspace_health: 'HEALTHY',
  counts: {
    total_resources: 7,
    total_repositories: 3,
    running_services: 1,
    total_services: 2,
    open_alerts: 4,
  },
  open_alerts: [],
  toolchains: { php: { split_detected: false } },
  attention_repositories: [
    {
      id: 'res-dirty',
      canonical_name: 'backend-dirty-repo',
      resource_type: 'REPOSITORY',
      physical_path: 'C:/laragon/www/backend-dirty-repo',
      metadata: { frameworks: ['Laravel'] },
      state_summary: { branch: 'feature/x', counts: { modified: 2, untracked: 1 } },
    },
  ],
  listening_ports: [{ port: 8001, process_name: 'php.exe', known_role: 'Laravel API', pid: 4242 }],
  recent_events: [
    { id: 'ev-1', summary: 'Scan finished for daily ecosystem', event_type: 'SCAN', occurred_at: '2026-12-01T10:00:00Z' },
  ],
};

const RESOURCES = [
  {
    id: 'res-repo',
    resource_type: 'REPOSITORY',
    canonical_name: 'wms-backend',
    fingerprint: 'fp-1',
    physical_path: 'C:/laragon/www/wms-backend',
    registry_status: 'REGISTERED',
    metadata: {},
    health_status: 'HEALTHY',
    ownership_mode: 'UNMANAGED',
    active_pid: null,
    active_port: null,
    state_summary: { branch: 'main', is_dirty: false },
    last_checked_at: null,
    associations: [],
  },
  {
    id: 'res-cand',
    resource_type: 'SERVICE',
    canonical_name: 'mock-gateway',
    fingerprint: 'fp-2',
    physical_path: null,
    registry_status: 'CANDIDATE',
    metadata: { service_kind: 'HTTP' },
    health_status: 'WARNING',
    ownership_mode: 'UNMANAGED',
    active_pid: null,
    active_port: 8090,
    state_summary: {},
    last_checked_at: null,
    associations: [],
  },
];

const DETAIL = {
  shared_shell: {
    id: 'res-repo',
    canonical_name: 'wms-backend',
    resource_type: 'REPOSITORY',
    registry_status: 'REGISTERED',
    health_status: 'HEALTHY',
    physical_path: 'C:/laragon/www/wms-backend',
    fingerprint: 'fp-1',
    metadata: { language: 'php' },
    state_summary: {},
    associations: [{ workspace_id: 'ws-1', association_type: 'PRIMARY' }],
  },
  specialized: {
    tabs: ['Overview', 'Git', 'Activity'],
    git: { branch: 'main', files: { modified: ['app/Http/Kernel.php'], untracked: [] }, branches: [] },
  },
  allowed_actions: [
    {
      action_name: 'registry.archive_resource',
      label: 'Archive Resource',
      enabled: false,
      blocked_reason: 'Blocked in test',
      requires_confirmation: false,
      risk_level: 'CONFIRMED',
      endpoint: '/api/v1/actions/execute',
    },
  ],
  alerts: [],
  relationships: [],
  configurations: [],
  activity_history: [{ id: 'act-1', summary: 'Registered by discovery scan', occurred_at: '2026-12-01T09:00:00Z' }],
};

const AUDIT = [
  {
    id: 'log-1',
    action_name: 'service.start',
    risk_level: 'CONTROLLED',
    execution_status: 'SUCCEEDED',
    outcome_summary: 'Started mock gateway',
    executed_at: '2026-12-01T08:00:00Z',
  },
];

let apiGetSpy: MockInstance<typeof api.apiGet>;
let apiPostSpy: MockInstance<typeof api.apiPost>;

beforeEach(() => {
  window.history.replaceState(null, '', '/');
  (window as any).EventSource = class MockEventSource {
    onopen: (() => void) | null = null;
    onmessage: ((ev: any) => void) | null = null;
    onerror: (() => void) | null = null;
    close() {}
  };
  vi.spyOn(api, 'getStoredAuthToken').mockReturnValue(null);
  apiGetSpy = vi.spyOn(api, 'apiGet').mockImplementation(async (path: string) => {
    if (path.startsWith('/context')) {
      return { workspaces: [{ id: 'ws-1', slug: 'daily', name: 'Daily Ecosystem', description: '', lifecycle_status: 'ACTIVE', root_paths: [] }] };
    }
    if (path === '/overview') return OVERVIEW;
    if (path.startsWith('/sessions')) return [];
    if (path.startsWith('/registry/summary')) {
      return { total_resources: 2, by_status: { REGISTERED: 1, CANDIDATE: 1, CHANGED: 0, UNAVAILABLE: 0 } };
    }
    if (path.startsWith('/registry/resources')) return RESOURCES;
    if (path === '/resources/res-repo/detail') return DETAIL;
    if (path.startsWith('/audit-logs')) return AUDIT;
    if (path.startsWith('/search')) {
      return { resources: [{ id: 'res-repo', canonical_name: 'wms-backend', resource_type: 'REPOSITORY' }], alerts: [], events: [], sessions: [] };
    }
    return [];
  });
  apiPostSpy = vi.spyOn(api, 'apiPost').mockImplementation(async (path: string) => {
    if (path === '/backup') return { size_kb: 128, backup_file: 'cockpit_backup_test.sqlite3' };
    return {};
  });
});

afterEach(() => {
  vi.restoreAllMocks();
});

function sidebar() {
  return within(screen.getByRole('complementary'));
}

describe('App shell', () => {
  it('renders the global overview with header, sidebar counts and overview sections', async () => {
    render(<App />);

    expect(await screen.findByText('Engineering Ecosystem Overview')).toBeInTheDocument();
    expect(screen.getByText('backend-dirty-repo')).toBeInTheDocument();
    expect(screen.getByText('Scan finished for daily ecosystem')).toBeInTheDocument();
    expect(screen.getByText('Laravel API')).toBeInTheDocument();
    expect(screen.getByRole('option', { name: 'Workspace: Daily Ecosystem' })).toBeInTheDocument();
    expect(screen.getByText('Alerts (4)')).toBeInTheDocument();
    expect(sidebar().getByText('Resource Registry').closest('button')).toHaveTextContent('7');
    expect(sidebar().getByText('Runtime & Services').closest('button')).toHaveTextContent('1/2');
  });

  it('navigates to the registry, lists resources and filters by category', async () => {
    render(<App />);
    await screen.findByText('Engineering Ecosystem Overview');

    fireEvent.click(sidebar().getByText('Resource Registry'));

    expect(await screen.findByText('Global Resource Registry')).toBeInTheDocument();
    expect(await screen.findByText('wms-backend')).toBeInTheDocument();
    expect(screen.getByText('mock-gateway')).toBeInTheDocument();
    expect(screen.getByText(/Approve All 1 Candidates/)).toBeInTheDocument();
    expect(window.location.search).toBe('?domain=REGISTRY');

    fireEvent.click(screen.getByRole('button', { name: 'Databases' }));
    await waitFor(() =>
      expect(apiGetSpy).toHaveBeenCalledWith(expect.stringContaining('/registry/resources?category=DATABASE&')),
    );
    expect(window.location.search).toBe('?domain=REGISTRY&cat=DATABASE');
  });

  it('Repositories page lists repositories even when the registry is filtered to another category', async () => {
    render(<App />);
    await screen.findByText('Engineering Ecosystem Overview');
    fireEvent.click(sidebar().getByText('Resource Registry'));
    await screen.findByText('wms-backend');
    fireEvent.click(screen.getByRole('button', { name: 'Databases' }));
    await waitFor(() => expect(apiGetSpy).toHaveBeenCalledWith(expect.stringContaining('category=DATABASE')));

    fireEvent.click(sidebar().getByText('Repositories'));

    expect(await screen.findByTestId('repo-control')).toBeInTheDocument();
    await waitFor(() =>
      expect(apiGetSpy).toHaveBeenCalledWith(expect.stringContaining('/registry/resources?category=REPOSITORY')),
    );
    expect(await screen.findByTestId('repo-wms-backend')).toBeInTheDocument();
  });

  it('opens the resource detail page, switches tabs and goes back to the registry', async () => {
    render(<App />);
    await screen.findByText('Engineering Ecosystem Overview');
    fireEvent.click(sidebar().getByText('Resource Registry'));
    await screen.findByText('wms-backend');

    fireEvent.click(screen.getAllByRole('button', { name: 'Detail Page' })[0]);

    expect(await screen.findByRole('heading', { name: 'wms-backend' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Archive Resource/ })).toBeDisabled();
    expect(screen.getByText('Resource Metadata & State Summary')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Git' }));
    expect(screen.getByText('M app/Http/Kernel.php')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Activity' }));
    expect(screen.getByText('Registered by discovery scan')).toBeInTheDocument();

    fireEvent.click(screen.getByText('← Back to Global Resource Registry'));
    expect(await screen.findByText('Global Resource Registry')).toBeInTheDocument();
  });

  it('shows the audit trail', async () => {
    render(<App />);
    await screen.findByText('Engineering Ecosystem Overview');

    fireEvent.click(sidebar().getByText('Activity History & Audit'));

    expect(await screen.findByText('Started mock gateway')).toBeInTheDocument();
    expect(screen.getByText('service.start')).toBeInTheDocument();
    expect(screen.getByText('SUCCEEDED')).toBeInTheDocument();
    expect(window.location.search).toBe('?domain=AUDIT');
  });

  it('global search shows results and opens the selected resource', async () => {
    render(<App />);
    await screen.findByText('Engineering Ecosystem Overview');

    fireEvent.change(screen.getByPlaceholderText(/Search \(Ctrl\+K\)/), { target: { value: 'wms' } });

    const hit = await screen.findByRole('button', { name: /wms-backend\s*REPOSITORY/ });
    expect(apiGetSpy).toHaveBeenCalledWith('/search?q=wms');
    fireEvent.click(hit);

    expect(await screen.findByRole('heading', { name: 'wms-backend' })).toBeInTheDocument();
  });

  it('opens the operator auth dialog from the header and on an auth_required event', async () => {
    render(<App />);
    await screen.findByText('Engineering Ecosystem Overview');

    fireEvent.click(screen.getByRole('button', { name: /Unlock/ }));
    expect(screen.getByText('Operator Authentication')).toBeInTheDocument();

    fireEvent.keyDown(window, { key: 'Escape' });
    await waitFor(() => expect(screen.queryByText('Operator Authentication')).not.toBeInTheDocument());

    window.dispatchEvent(new CustomEvent('cockpit:auth_required'));
    expect(await screen.findByText('Operator Authentication')).toBeInTheDocument();
    expect(screen.getByText('Operator key required for mutative operations.')).toBeInTheDocument();
  });

  it('backs up the database from the header and shows a toast', async () => {
    render(<App />);
    await screen.findByText('Engineering Ecosystem Overview');

    fireEvent.click(screen.getByRole('button', { name: /Backup DB/ }));

    expect(await screen.findByText(/SQLite WAL Backup created \(128 KB\)/)).toBeInTheDocument();
    expect(apiPostSpy).toHaveBeenCalledWith('/backup');
  });

  it('keeps showToast stable across renders so child effects do not restart', async () => {
    // LiveLogViewer lists showToast in its stream effect deps; an unstable callback
    // would reconnect the live log stream on every App render.
    const seen = new Set<unknown>();
    const nav = await import('../components/NavigationDomainPanels');
    const Original = nav.WorkspacesDomainPanel;
    vi.spyOn(nav, 'WorkspacesDomainPanel').mockImplementation((props: any) => {
      seen.add(props.showToast);
      return Original(props);
    });
    render(<App />);
    await screen.findByText('Engineering Ecosystem Overview');
    fireEvent.click(sidebar().getByText('Projects & Workspaces'));
    await waitFor(() => expect(seen.size).toBeGreaterThan(0));
    fireEvent.click(screen.getByRole('button', { name: /Backup DB/ })); // forces App re-renders (toast)
    await screen.findByText(/SQLite WAL Backup created/);
    expect(seen.size).toBe(1);
  });
});
