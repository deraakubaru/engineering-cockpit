import { describe, it, expect, vi, afterEach, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react';
import { RepoControlView, recordRepoOpened, sortRepos } from '../RepoControlView';
import { repoApi, type RepoBranches } from '../../lib/repos';
import type { ResourceItem } from '../../shell/types';

const repo = { id: 'r1', canonical_name: 'backend-wms-daily', resource_type: 'REPOSITORY' } as ResourceItem;

const clean: RepoBranches = { current: 'main', branches: ['feat-x', 'main'], dirty: false, changed_files: 0 };
const dirty: RepoBranches = { ...clean, dirty: true, changed_files: 2 };

afterEach(() => vi.restoreAllMocks());

// Default: every repo in the fixtures is a git checkout. Individual tests override this.
beforeEach(() => {
  vi.spyOn(repoApi, 'gitCheckoutIds').mockResolvedValue({ ids: ['r1'] });
  vi.spyOn(repoApi, 'layer').mockResolvedValue({ layer: 'backend', suggested: 'backend', reason: 'test', options: ['frontend', 'backend'] });
  vi.spyOn(repoApi, 'readiness').mockResolvedValue({
    current_branch: 'main', dirty: false, changed_files: 0, base_branch: 'main',
    base_vs_remote: { remote_branch: 'origin/main', ahead: 0, behind: 0 }, fetch: { ok: null, error: null, skipped: true },
    docs: { docs_checked: [], findings: 0, possibly_stale: false, docs_last_changed: null, code_last_changed: null },
  });
});

const answerConfirm = async (label: string) => {
  const dialog = await screen.findByRole('alertdialog');
  fireEvent.click(within(dialog).getByRole('button', { name: label }));
};

const open = async (branches: RepoBranches, hasOperatorToken = true) => {
  vi.spyOn(repoApi, 'branches').mockResolvedValue(branches);
  vi.spyOn(repoApi, 'services').mockResolvedValue({
    services: [{ id: 's1', canonical_name: 'backend-wms-daily-service', registry_status: 'REGISTERED' }],
  });
  const onRequestAuth = vi.fn();
  render(<RepoControlView repos={[repo]} hasOperatorToken={hasOperatorToken} onRequestAuth={onRequestAuth} />);
  // Wait for the branch list to load, not just for the select to exist.
  await waitFor(() => expect(screen.getByRole('combobox', { name: 'Branch for backend-wms-daily' })).toHaveValue('main'));
  return { onRequestAuth };
};

describe('RepoControlView', () => {
  it('lets the operator pick another clean branch and switches after confirmation', async () => {
    const checkout = vi.spyOn(repoApi, 'checkout').mockResolvedValue({ switched: true, current: 'feat-x', previous: 'main' });
    await open(clean);

    fireEvent.change(screen.getByRole('combobox', { name: 'Branch for backend-wms-daily' }), { target: { value: 'feat-x' } });
    fireEvent.click(screen.getByRole('button', { name: 'Switch' }));
    await answerConfirm('Switch');

    await waitFor(() => expect(checkout).toHaveBeenCalledWith('r1', 'feat-x'));
    expect(await screen.findByText('Now on feat-x')).toBeInTheDocument();
  });

  it('does not switch when the operator cancels the confirmation', async () => {
    const checkout = vi.spyOn(repoApi, 'checkout');
    await open(clean);

    fireEvent.change(screen.getByRole('combobox', { name: 'Branch for backend-wms-daily' }), { target: { value: 'feat-x' } });
    fireEvent.click(screen.getByRole('button', { name: 'Switch' }));

    expect(checkout).not.toHaveBeenCalled();
  });

  it('blocks switching while the working tree has uncommitted changes', async () => {
    await open(dirty);
    expect(screen.getByRole('button', { name: 'Switch' })).toBeDisabled();
    expect(screen.getByText(/Uncommitted changes/)).toBeInTheDocument();
  });

  it('disables branch and service controls without the operator key', async () => {
    await open(clean, false);
    expect(screen.getByRole('button', { name: 'Switch' })).toBeDisabled();
    const service = screen.getByTestId('repo-backend-wms-daily');
    expect(within(service).getByRole('button', { name: 'Start' })).toBeDisabled();
    expect(within(service).getByRole('button', { name: 'Stop' })).toBeDisabled();
  });

  it('shows the server reason when a switch is refused', async () => {
    const { ApiError } = await import('../../lib/api');
    vi.spyOn(repoApi, 'checkout').mockRejectedValue(new ApiError('POST', '/x', 422, { message: 'Commit or stash them yourself' }));
    await open(clean);

    fireEvent.change(screen.getByRole('combobox', { name: 'Branch for backend-wms-daily' }), { target: { value: 'feat-x' } });
    fireEvent.click(screen.getByRole('button', { name: 'Switch' }));
    await answerConfirm('Switch');

    expect(await screen.findByRole('alert')).toHaveTextContent('Commit or stash them yourself');
  });

  it('opens one repository on its own page and goes back to the list', async () => {
    vi.spyOn(repoApi, 'branches').mockResolvedValue(clean);
    vi.spyOn(repoApi, 'services').mockResolvedValue({ services: [] });
    render(<RepoControlView repos={[repo]} hasOperatorToken onRequestAuth={vi.fn()} />);

    fireEvent.click(await screen.findByRole('button', { name: 'Open' }));
    expect(screen.getByTestId('repo-detail-backend-wms-daily')).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'backend-wms-daily' })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Back to all repositories/ }));
    expect(screen.getByTestId('repo-control')).toBeInTheDocument();
  });

  it('hides folders that are not git checkouts and filters by name or path', async () => {
    const plain = { id: 'r2', canonical_name: 'postman', resource_type: 'REPOSITORY', physical_path: 'C:/laragon/www/postman' } as ResourceItem;
    vi.spyOn(repoApi, 'gitCheckoutIds').mockResolvedValue({ ids: ['r1'] });
    vi.spyOn(repoApi, 'branches').mockResolvedValue(clean);
    vi.spyOn(repoApi, 'services').mockResolvedValue({ services: [] });
    render(<RepoControlView repos={[repo, plain, { ...repo, id: 'r3', canonical_name: 'web-daily', physical_path: 'C:/x/web' } as ResourceItem]} hasOperatorToken onRequestAuth={vi.fn()} />);

    await screen.findByTestId('repo-backend-wms-daily');
    expect(screen.queryByTestId('repo-postman')).toBeNull();
    expect(screen.queryByTestId('repo-web-daily')).toBeNull(); // not in the git set either

    const search = screen.getByRole('searchbox', { name: 'Search repositories' });
    fireEvent.change(search, { target: { value: 'wms' } });
    expect(screen.getByTestId('repo-backend-wms-daily')).toBeInTheDocument();
    fireEvent.change(search, { target: { value: 'nothing-matches' } });
    expect(screen.getByText(/No repos match/)).toBeInTheDocument();
  });
});

describe('repo sorting and usage', () => {
  const mk = (id: string, name: string) => ({ id, canonical_name: name, resource_type: 'REPOSITORY', physical_path: `C:/x/${name}` }) as ResourceItem;
  const a = mk('a', 'alpha');
  const b = mk('b', 'beta');
  const c = mk('c', 'gamma');

  beforeEach(() => localStorage.clear());

  it('records opens and sorts by most recent and by most frequent', () => {
    let usage = recordRepoOpened({}, 'b', 1000);
    usage = recordRepoOpened(usage, 'c', 2000);
    usage = recordRepoOpened(usage, 'c', 3000);
    usage = recordRepoOpened(usage, 'a', 2500);

    expect(sortRepos([a, b, c], 'recent', usage).map((r) => r.id)).toEqual(['c', 'a', 'b']);
    expect(sortRepos([a, b, c], 'frequent', usage).map((r) => r.id)).toEqual(['c', 'a', 'b']);
    expect(sortRepos([a, b, c], 'name', usage).map((r) => r.id)).toEqual(['a', 'b', 'c']);
    expect(JSON.parse(localStorage.getItem('cockpit.repoUsage') ?? '{}').c.count).toBe(2);
  });

  it('never-opened repos go last when sorting by recent', () => {
    const usage = recordRepoOpened({}, 'b', 1000);
    expect(sortRepos([a, b], 'recent', usage).map((r) => r.id)).toEqual(['b', 'a']);
  });
});
