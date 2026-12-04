import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { RepoProvisionPanel } from '../RepoProvisionPanel';
import * as api from '../../lib/api';
import { repoProvisionApi, pickFolder } from '../../lib/repoProvision';

afterEach(() => vi.restoreAllMocks());

const WS = [{ id: 'w1', name: 'Daily', root_paths: ['C:\laragon\www'] }];

describe('RepoProvisionPanel', () => {
  it('clones a GitHub URL into a new folder in the chosen workspace and refreshes the list', async () => {
    vi.spyOn(api, 'apiGet').mockResolvedValue(WS);
    const clone = vi.spyOn(repoProvisionApi, 'clone').mockResolvedValue({ id: 'r1', canonical_name: 'backend-export', physical_path: 'C:/x' });
    const onChanged = vi.fn();
    render(<RepoProvisionPanel onChanged={onChanged} />);

    fireEvent.click(screen.getByRole('button', { name: 'Tambah repo' }));
    fireEvent.change(await screen.findByLabelText('URL GitHub'), { target: { value: 'https://github.com/owner/backend-export' } });
    fireEvent.change(screen.getByLabelText('Nama folder baru'), { target: { value: 'backend-export' } });
    fireEvent.click(screen.getByRole('button', { name: 'Clone' }));

    await waitFor(() => expect(clone).toHaveBeenCalledWith('w1', { url: 'https://github.com/owner/backend-export', name: 'backend-export' }));
    await waitFor(() => expect(onChanged).toHaveBeenCalled());
  });

  it('registers an existing folder by its picked path, with no typed name', async () => {
    vi.spyOn(api, 'apiGet').mockResolvedValue(WS);
    vi.spyOn(api, 'apiPost').mockResolvedValue({ path: 'C:\laragon\www\legacy' });
    const register = vi.spyOn(repoProvisionApi, 'register').mockResolvedValue({ id: 'r2', canonical_name: 'legacy', physical_path: 'C:\laragon\www\legacy' });
    render(<RepoProvisionPanel onChanged={vi.fn()} />);

    fireEvent.click(screen.getByRole('button', { name: 'Tambah repo' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Daftarkan folder yang sudah ada' }));
    expect(screen.queryByLabelText('Nama folder baru')).toBeNull();
    expect(screen.getByRole('button', { name: 'Daftarkan' })).toBeDisabled();

    fireEvent.click(screen.getByRole('button', { name: /Pilih folder dari komputer/ }));
    await waitFor(() => expect(screen.getByText(/Dipilih: C:\laragon\www\legacy/)).toBeInTheDocument());
    fireEvent.click(screen.getByRole('button', { name: 'Daftarkan' }));

    await waitFor(() => expect(register).toHaveBeenCalledWith('w1', { path: 'C:\laragon\www\legacy' }));
  });

  it('shows the server reason when a clone is refused', async () => {
    vi.spyOn(api, 'apiGet').mockResolvedValue(WS);
    vi.spyOn(repoProvisionApi, 'clone').mockRejectedValue(new api.ApiError('POST', '/x', 422, { message: 'Hanya URL GitHub yang diterima' }));
    render(<RepoProvisionPanel onChanged={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: 'Tambah repo' }));
    fireEvent.change(await screen.findByLabelText('URL GitHub'), { target: { value: 'https://evil.com/a/b' } });
    fireEvent.change(screen.getByLabelText('Nama folder baru'), { target: { value: 'x' } });
    fireEvent.click(screen.getByRole('button', { name: 'Clone' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Hanya URL GitHub yang diterima');
  });

  it('creates a missing workspace inline, picking its root folder, and selects it for the repo', async () => {
    const list = vi.spyOn(api, 'apiGet').mockResolvedValue(WS);
    const post = vi.spyOn(api, 'apiPost').mockImplementation(async (path: string, body?: any) => {
      if (path === '/repositories/pick-folder') return { path: 'D:\projects' } as any;
      if (path === '/workspaces') return { id: 'w9', name: body.name } as any;
      throw new Error('unexpected ' + path);
    });
    render(<RepoProvisionPanel onChanged={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: 'Tambah repo' }));

    fireEvent.change(await screen.findByLabelText('Workspace tujuan'), { target: { value: '__new__' } });
    fireEvent.change(screen.getByLabelText('Nama workspace baru'), { target: { value: 'Export Team' } });
    fireEvent.click(screen.getByRole('button', { name: 'Pilih folder root…' }));
    await waitFor(() => expect(screen.getByText('D:\projects')).toBeInTheDocument());
    list.mockResolvedValue([...WS, { id: 'w9', name: 'Export Team' }]);
    fireEvent.click(screen.getByRole('button', { name: 'Buat workspace' }));

    await waitFor(() => expect(post).toHaveBeenCalledWith('/workspaces', expect.objectContaining({ name: 'Export Team', slug: 'export-team', root_paths: ['D:\projects'] })));
    await waitFor(() => expect(screen.getByLabelText('Workspace tujuan')).toHaveValue('w9'));
  });
});
