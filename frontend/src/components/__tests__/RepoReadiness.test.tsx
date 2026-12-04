import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { RepoReadinessPanel } from '../RepoReadiness';
import { repoApi, type RepoReadiness } from '../../lib/repos';

afterEach(() => vi.restoreAllMocks());

const READY: RepoReadiness = {
  current_branch: 'feat-x', dirty: false, changed_files: 0, base_branch: 'dev',
  base_vs_remote: { remote_branch: 'origin/dev', ahead: 0, behind: 3 },
  fetch: { ok: true, error: null }, docs: { docs_checked: ['AGENTS.md'], findings: 0, possibly_stale: true, docs_last_changed: null, code_last_changed: null },
};

describe('RepoReadinessPanel', () => {
  it('compact card view says how far the base branch is behind, without contacting the remote', async () => {
    const readiness = vi.spyOn(repoApi, 'readiness').mockResolvedValue(READY);
    render(<RepoReadinessPanel resourceId="r1" branches={['dev']} compact />);
    expect(await screen.findByText('dev is 3 commits behind')).toBeInTheDocument();
    expect(screen.getByText(/Docs may be out of date/)).toBeInTheDocument();
    expect(readiness).toHaveBeenCalledWith('r1', false);
  });

  it('detail view fetches from the remote and lets the operator change the base branch', async () => {
    const readiness = vi.spyOn(repoApi, 'readiness').mockResolvedValue(READY);
    const setBase = vi.spyOn(repoApi, 'setBaseBranch').mockResolvedValue({ base_branch: 'main' });
    render(<RepoReadinessPanel resourceId="r1" branches={['dev', 'main']} hasOperatorToken />);
    await screen.findByText('dev is 3 commits behind');
    expect(readiness).toHaveBeenCalledWith('r1', true);

    fireEvent.change(screen.getByLabelText('Base branch'), { target: { value: 'main' } });
    await waitFor(() => expect(setBase).toHaveBeenCalledWith('r1', 'main'));
  });

  it('reports when the remote could not be reached instead of hiding it', async () => {
    vi.spyOn(repoApi, 'readiness').mockResolvedValue({ ...READY, fetch: { ok: false, error: 'Could not resolve host' } });
    render(<RepoReadinessPanel resourceId="r1" branches={['dev']} hasOperatorToken />);
    expect(await screen.findByText(/Could not reach remote: Could not resolve host/)).toBeInTheDocument();
  });
});
