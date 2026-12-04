import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react';
import { DriftTaskPanel } from '../DriftTaskPanel';
import { governanceApi, type DriftDispatch, type DriftTask, type DriftTaskList } from '../../../lib/governance';

const task = (over: Partial<DriftTask>): DriftTask => ({
  scope_key: 'HTTP:MISSING_FROM_GATEWAY',
  kind: 'ACCEPT',
  domain: 'HTTP',
  classification_code: 'MISSING_FROM_GATEWAY',
  findings_count: 841,
  resources: ['web-daily'],
  samples: [{ title: 'GET /api/x missing from gateway', resource: 'web-daily', severity: 'HIGH' }],
  allowed_limitation_categories: [],
  tables: [],
  related: [],
  derived: false,
  parent: null,
  children: [],
  prompt: 'Task: fix drift scope HTTP:MISSING_FROM_GATEWAY',
  status: 'OPEN',
  claimed_by: null,
  claimed_at: null,
  ...over,
});

const LIST: DriftTaskList = {
  workspace_id: 'ws',
  evidence_digest: 'd'.repeat(64),
  hard_blockers: [],
  tasks: [
    task({}),
    task({ scope_key: 'DATABASE:LIVE_TABLE_MISSING', domain: 'DATABASE', classification_code: 'LIVE_TABLE_MISSING', status: 'CLAIMED', claimed_by: 'budi' }),
    task({ scope_key: 'HTTP:HARDCODED_IP', kind: null, status: 'RESOLVED', claimed_by: 'budi', prompt: null }),
  ],
  counts: { OPEN: 1, CLAIMED: 1, RESOLVED: 1 },
};

afterEach(() => vi.restoreAllMocks());

const run = (over: Partial<DriftDispatch>): DriftDispatch => ({
  id: 'run-1234abcd', scope_key: 'DATABASE:LIVE_TABLE_MISSING', repo_name: 'web-daily', actor: 'local-operator',
  status: 'RUNNING', branch: 'cockpit/drift-x-run-1234', worktree_path: 'C:/wt/run-1234', error: null, exit_code: null,
  started_at: null, finished_at: null, ...over,
});

const renderPanel = (props: Partial<React.ComponentProps<typeof DriftTaskPanel>> = {}) => {
  const onChanged = vi.fn();
  render(
    <DriftTaskPanel
      workspaceId="ws"
      tasks={LIST}
      dispatches={[]}
      canMutate
      onRequestAuth={vi.fn()}
      onChanged={onChanged}
      {...props}
    />,
  );
  return { onChanged };
};

describe('DriftTaskPanel', () => {
  it('groups tasks by status, in progress first', () => {
    renderPanel();
    const headings = screen.getAllByRole('heading', { level: 3 }).map((h) => h.textContent);
    expect(headings).toEqual(['In progress (1)', 'Open (1)', 'Resolved in the latest audit (1)']);
  });

  it('shows who holds a claimed task', () => {
    renderPanel();
    expect(within(screen.getByTestId('task-DATABASE:LIVE_TABLE_MISSING')).getByText('Claimed by budi')).toBeInTheDocument();
  });

  it('claims an open task and refreshes the list', async () => {
    const claim = vi.spyOn(governanceApi, 'claimDriftTask').mockResolvedValue({
      scope_key: 'HTTP:MISSING_FROM_GATEWAY', claimed_by: 'me', claimed_at: '2026-12-04T00:00:00Z',
    });
    const { onChanged } = renderPanel();

    fireEvent.click(within(screen.getByTestId('task-HTTP:MISSING_FROM_GATEWAY')).getByRole('button', { name: 'Claim' }));

    await waitFor(() => expect(onChanged).toHaveBeenCalledTimes(1));
    expect(claim).toHaveBeenCalledWith('ws', 'HTTP:MISSING_FROM_GATEWAY');
  });

  it('copies the agent prompt to the clipboard', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
    renderPanel();

    fireEvent.click(within(screen.getByTestId('task-HTTP:MISSING_FROM_GATEWAY')).getByRole('button', { name: /Copy prompt/ }));

    await waitFor(() => expect(writeText).toHaveBeenCalledWith('Task: fix drift scope HTTP:MISSING_FROM_GATEWAY'));
    expect(await screen.findByText('Copied')).toBeInTheDocument();
  });

  it('disables claiming without the operator key but still allows copying', () => {
    renderPanel({ canMutate: false });
    expect(within(screen.getByTestId('task-HTTP:MISSING_FROM_GATEWAY')).getByRole('button', { name: 'Claim' })).toBeDisabled();
    expect(within(screen.getByTestId('task-HTTP:MISSING_FROM_GATEWAY')).getByRole('button', { name: /Copy prompt/ })).toBeEnabled();
    expect(screen.getByText(/Claiming and sending to an agent need the operator key/)).toBeInTheDocument();
  });

  it('shows the server error when a claim is refused', async () => {
    const { ApiError } = await import('../../../lib/api');
    vi.spyOn(governanceApi, 'claimDriftTask').mockRejectedValue(
      new ApiError('POST', '/x', 409, { message: 'Already claimed by someone-else' }),
    );
    renderPanel();
    fireEvent.click(within(screen.getByTestId('task-HTTP:MISSING_FROM_GATEWAY')).getByRole('button', { name: 'Claim' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Already claimed by someone-else');
  });

  it('sends a claimed task to an agent only after confirming, and shows the run', async () => {
    const dispatch = vi.spyOn(governanceApi, 'dispatchDriftTask').mockResolvedValue(
      run({ status: 'SUCCEEDED', branch: 'cockpit/drift-database-live-table-missing-run-1234', worktree_path: 'C:/wt/run-1234' }),
    );
    renderPanel();
    const card = screen.getByTestId('task-DATABASE:LIVE_TABLE_MISSING');

    fireEvent.click(within(card).getByRole('button', { name: 'Send to agent' }));
    const start = within(card).getByRole('button', { name: 'Start agent run' });
    expect(start).toBeDisabled();
    fireEvent.click(within(card).getByRole('checkbox'));
    expect(start).toBeEnabled();
    fireEvent.click(start);

    await waitFor(() => expect(dispatch).toHaveBeenCalledWith('ws', 'DATABASE:LIVE_TABLE_MISSING', 'web-daily'));
    expect(await within(card).findByText(/Finished. Review the changes on branch/)).toBeInTheDocument();
    expect(within(card).getByText(/Nothing was pushed/)).toBeInTheDocument();
  });

  it('does not offer to send an open task, which must be claimed first', () => {
    renderPanel();
    expect(within(screen.getByTestId('task-HTTP:MISSING_FROM_GATEWAY')).queryByRole('button', { name: 'Send to agent' })).toBeNull();
  });

  it('shows an existing run that is still going, and blocks a second one', () => {
    renderPanel({ dispatches: [run({ scope_key: 'DATABASE:LIVE_TABLE_MISSING', status: 'RUNNING' })] });
    const card = screen.getByTestId('task-DATABASE:LIVE_TABLE_MISSING');
    expect(within(card).getByText(/Agent is running on branch/)).toBeInTheDocument();
    expect(within(card).getByRole('button', { name: 'Agent running…' })).toBeDisabled();
  });

  it('shows why a run failed', () => {
    renderPanel({ dispatches: [run({ status: 'FAILED', error: 'Agent command claude was not found on PATH.' })] });
    expect(screen.getByText(/Failed: Agent command claude was not found/)).toBeInTheDocument();
  });

  it('nests a derived task under its root cause instead of listing it separately', () => {
    const root = task({ scope_key: 'DATABASE:LIVE_TABLE_MISSING', domain: 'DATABASE', classification_code: 'LIVE_TABLE_MISSING', status: 'OPEN', children: ['COMPOSITE:CORRELATED_PERSISTENCE_FAULT_RISK'] });
    const child = task({ scope_key: 'COMPOSITE:CORRELATED_PERSISTENCE_FAULT_RISK', domain: 'COMPOSITE', classification_code: 'CORRELATED_PERSISTENCE_FAULT_RISK', kind: 'ACCEPT', derived: true, parent: 'DATABASE:LIVE_TABLE_MISSING', status: 'OPEN' });
    render(
      <DriftTaskPanel workspaceId="ws" tasks={{ ...LIST, tasks: [root, child], counts: { OPEN: 2, CLAIMED: 0, RESOLVED: 0 } }}
        dispatches={[]} canMutate onRequestAuth={vi.fn()} onChanged={vi.fn()} />,
    );
    const nested = screen.getByTestId('children-of-DATABASE:LIVE_TABLE_MISSING');
    expect(within(nested).getByTestId('task-COMPOSITE:CORRELATED_PERSISTENCE_FAULT_RISK')).toBeInTheDocument();
    expect(screen.getByText('Open (1)')).toBeInTheDocument();
  });

  it('hides claim, agent and release controls on a nested child, but keeps the prompt', () => {
    const root = task({ scope_key: 'DATABASE:LIVE_TABLE_MISSING', domain: 'DATABASE', classification_code: 'LIVE_TABLE_MISSING', status: 'CLAIMED', claimed_by: 'me', children: ['COMPOSITE:CORRELATED_PERSISTENCE_FAULT_RISK'] });
    const child = task({ scope_key: 'COMPOSITE:CORRELATED_PERSISTENCE_FAULT_RISK', domain: 'COMPOSITE', classification_code: 'CORRELATED_PERSISTENCE_FAULT_RISK', kind: 'ACCEPT', derived: true, parent: 'DATABASE:LIVE_TABLE_MISSING', status: 'OPEN' });
    render(
      <DriftTaskPanel workspaceId="ws" tasks={{ ...LIST, tasks: [root, child], counts: { OPEN: 1, CLAIMED: 1, RESOLVED: 0 } }}
        dispatches={[]} canMutate onRequestAuth={vi.fn()} onChanged={vi.fn()} />,
    );
    const nested = within(screen.getByTestId('children-of-DATABASE:LIVE_TABLE_MISSING')).getByTestId('task-COMPOSITE:CORRELATED_PERSISTENCE_FAULT_RISK');
    expect(within(nested).queryByRole('button', { name: 'Claim' })).toBeNull();
    expect(within(nested).queryByRole('button', { name: /Release|Send to agent/ })).toBeNull();
    expect(within(nested).getByRole('button', { name: /Copy prompt/ })).toBeInTheDocument();
    // The root itself keeps its controls
    expect(within(screen.getByTestId('task-DATABASE:LIVE_TABLE_MISSING')).getByRole('button', { name: 'Send to agent' })).toBeInTheDocument();
  });
});
