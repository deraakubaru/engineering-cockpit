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
});

const open = async (branches: RepoBranches, hasOperatorToken = true) => {
  vi.spyOn(repoApi, 'branches').mockResolvedValue(branches);
  vi.spyOn(repoApi, 'services').mockResolvedValue({
    services: [{ id: 's1', canonical_name: 'backend-wms-daily-service', registry_status: 'REGISTERED' }],
  });
  const onRequestAuth = vi.fn();
  render(<RepoControlView repos={[repo]} hasOperatorToken={hasOperatorToken} onRequestAuth={onRequestAuth} />);
  // Wait for the branch list to load, not just for the select to exist.
  await waitFor(() => expect(screen.getByRole('combobox', { name: 'Branch untuk backend-wms-daily' })).toHaveValue('main'));
  return { onRequestAuth };
};

describe('RepoControlView', () => {
  it('lets the operator pick another clean branch and switches after confirmation', async () => {
    const checkout = vi.spyOn(repoApi, 'checkout').mockResolvedValue({ switched: true, current: 'feat-x', previous: 'main' });
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    await open(clean);

    fireEvent.change(screen.getByRole('combobox', { name: 'Branch untuk backend-wms-daily' }), { target: { value: 'feat-x' } });
    fireEvent.click(screen.getByRole('button', { name: 'Ganti' }));

    await waitFor(() => expect(checkout).toHaveBeenCalledWith('r1', 'feat-x'));
    expect(await screen.findByText('Sekarang di feat-x')).toBeInTheDocument();
  });

  it('does not switch when the operator cancels the confirmation', async () => {
    const checkout = vi.spyOn(repoApi, 'checkout');
    vi.spyOn(window, 'confirm').mockReturnValue(false);
    await open(clean);

    fireEvent.change(screen.getByRole('combobox', { name: 'Branch untuk backend-wms-daily' }), { target: { value: 'feat-x' } });
    fireEvent.click(screen.getByRole('button', { name: 'Ganti' }));

    expect(checkout).not.toHaveBeenCalled();
  });

  it('blocks switching while the working tree has uncommitted changes', async () => {
    await open(dirty);
    expect(screen.getByRole('button', { name: 'Ganti' })).toBeDisabled();
    expect(screen.getByText(/Ada perubahan belum di-commit/)).toBeInTheDocument();
  });

  it('disables branch and service controls without the operator key', async () => {
    await open(clean, false);
    expect(screen.getByRole('button', { name: 'Ganti' })).toBeDisabled();
    const service = screen.getByTestId('repo-backend-wms-daily');
    expect(within(service).getByRole('button', { name: 'Start' })).toBeDisabled();
    expect(within(service).getByRole('button', { name: 'Stop' })).toBeDisabled();
  });

  it('shows the server reason when a switch is refused', async () => {
    const { ApiError } = await import('../../lib/api');
    vi.spyOn(repoApi, 'checkout').mockRejectedValue(new ApiError('POST', '/x', 422, { message: 'Commit or stash them yourself' }));
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    await open(clean);

    fireEvent.change(screen.getByRole('combobox', { name: 'Branch untuk backend-wms-daily' }), { target: { value: 'feat-x' } });
    fireEvent.click(screen.getByRole('button', { name: 'Ganti' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('Commit or stash them yourself');
  });

  it('opens one repository on its own page and goes back to the list', async () => {
    vi.spyOn(repoApi, 'branches').mockResolvedValue(clean);
    vi.spyOn(repoApi, 'services').mockResolvedValue({ services: [] });
    render(<RepoControlView repos={[repo]} hasOperatorToken onRequestAuth={vi.fn()} />);

    fireEvent.click(await screen.findByRole('button', { name: 'Buka' }));
    expect(screen.getByTestId('repo-detail-backend-wms-daily')).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'backend-wms-daily' })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Kembali ke semua repository/ }));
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

    const search = screen.getByRole('searchbox', { name: 'Cari repository' });
    fireEvent.change(search, { target: { value: 'wms' } });
    expect(screen.getByTestId('repo-backend-wms-daily')).toBeInTheDocument();
    fireEvent.change(search, { target: { value: 'nothing-matches' } });
    expect(screen.getByText(/Tidak ada repo yang cocok/)).toBeInTheDocument();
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
