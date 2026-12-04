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
    render(<RepoProvisionPanel onChanged={onChanged} onCreateWorkspace={vi.fn()} />);

    fireEvent.click(screen.getByRole('button', { name: '+ New Repository' }));
    fireEvent.change(await screen.findByLabelText('URL GitHub'), { target: { value: 'https://github.com/owner/backend-export' } });
    fireEvent.change(screen.getByLabelText('New folder name'), { target: { value: 'backend-export' } });
    fireEvent.click(screen.getByRole('button', { name: 'Clone' }));

    await waitFor(() => expect(clone).toHaveBeenCalledWith('w1', { url: 'https://github.com/owner/backend-export', name: 'backend-export' }));
    await waitFor(() => expect(onChanged).toHaveBeenCalled());
  });

  it('registers an existing folder by its picked path, with no typed name', async () => {
    vi.spyOn(api, 'apiGet').mockResolvedValue(WS);
    vi.spyOn(api, 'apiPost').mockResolvedValue({ path: 'C:\laragon\www\legacy' });
    const register = vi.spyOn(repoProvisionApi, 'register').mockResolvedValue({ id: 'r2', canonical_name: 'legacy', physical_path: 'C:\laragon\www\legacy' });
    render(<RepoProvisionPanel onChanged={vi.fn()} onCreateWorkspace={vi.fn()} />);

    fireEvent.click(screen.getByRole('button', { name: '+ New Repository' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Register existing folder' }));
    expect(screen.queryByLabelText('New folder name')).toBeNull();
    expect(screen.getByRole('button', { name: 'Register' })).toBeDisabled();

    fireEvent.click(screen.getByRole('button', { name: /Pick folder from this computer/ }));
    await waitFor(() => expect(screen.getByText(/Picked: C:\laragon\www\legacy/)).toBeInTheDocument());
    fireEvent.click(screen.getByRole('button', { name: 'Register' }));

    await waitFor(() => expect(register).toHaveBeenCalledWith('w1', { path: 'C:\laragon\www\legacy' }));
  });

  it('shows the server reason when a clone is refused', async () => {
    vi.spyOn(api, 'apiGet').mockResolvedValue(WS);
    vi.spyOn(repoProvisionApi, 'clone').mockRejectedValue(new api.ApiError('POST', '/x', 422, { message: 'Hanya URL GitHub yang diterima' }));
    render(<RepoProvisionPanel onChanged={vi.fn()} onCreateWorkspace={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: '+ New Repository' }));
    fireEvent.change(await screen.findByLabelText('URL GitHub'), { target: { value: 'https://evil.com/a/b' } });
    fireEvent.change(screen.getByLabelText('New folder name'), { target: { value: 'x' } });
    fireEvent.click(screen.getByRole('button', { name: 'Clone' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Hanya URL GitHub yang diterima');
  });

  it('sends the operator to Projects & Workspaces when they want a new workspace', async () => {
    vi.spyOn(api, 'apiGet').mockResolvedValue(WS);
    const onCreateWorkspace = vi.fn();
    render(<RepoProvisionPanel onChanged={vi.fn()} onCreateWorkspace={onCreateWorkspace} />);
    fireEvent.click(screen.getByRole('button', { name: '+ New Repository' }));

    fireEvent.change(await screen.findByLabelText('Target workspace'), { target: { value: '__new__' } });

    expect(onCreateWorkspace).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole('dialog', { name: '+ New Repository' })).toBeNull();
  });
});
