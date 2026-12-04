import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react';
import { DriftTaskPanel } from '../DriftTaskPanel';
import { governanceApi, type DriftTask, type DriftTaskList } from '../../../lib/governance';

const task = (over: Partial<DriftTask>): DriftTask => ({
  scope_key: 'HTTP:MISSING_FROM_GATEWAY',
  kind: 'ACCEPT',
  domain: 'HTTP',
  classification_code: 'MISSING_FROM_GATEWAY',
  findings_count: 841,
  resources: ['web-daily'],
  samples: [{ title: 'GET /api/x missing from gateway', resource: 'web-daily', severity: 'HIGH' }],
  allowed_limitation_categories: [],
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

const renderPanel = (props: Partial<React.ComponentProps<typeof DriftTaskPanel>> = {}) => {
  const onChanged = vi.fn();
  render(
    <DriftTaskPanel
      workspaceId="ws"
      tasks={LIST}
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
    expect(screen.getByText(/Claiming needs the operator key/)).toBeInTheDocument();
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
});
