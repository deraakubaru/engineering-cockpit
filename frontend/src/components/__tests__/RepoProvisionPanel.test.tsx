import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { RepoProvisionPanel } from '../RepoProvisionPanel';
import * as api from '../../lib/api';
import { repoProvisionApi } from '../../lib/repoProvision';

afterEach(() => vi.restoreAllMocks());

describe('RepoProvisionPanel', () => {
  it('clones a GitHub URL into the chosen workspace and then refreshes the list', async () => {
    vi.spyOn(api, 'apiGet').mockResolvedValue([{ id: 'w1', name: 'Daily' }]);
    const clone = vi.spyOn(repoProvisionApi, 'clone').mockResolvedValue({ id: 'r1', canonical_name: 'backend-export', physical_path: 'C:/x' });
    const onChanged = vi.fn();
    render(<RepoProvisionPanel onChanged={onChanged} />);

    fireEvent.click(screen.getByRole('button', { name: 'Tambah repo' }));
    fireEvent.change(await screen.findByLabelText('URL GitHub'), { target: { value: 'https://github.com/owner/backend-export' } });
    fireEvent.change(screen.getByLabelText('Nama folder'), { target: { value: 'backend-export' } });
    fireEvent.click(screen.getByRole('button', { name: 'Clone' }));

    await waitFor(() => expect(clone).toHaveBeenCalledWith('w1', { url: 'https://github.com/owner/backend-export', name: 'backend-export' }));
    await waitFor(() => expect(onChanged).toHaveBeenCalled());
  });

  it('shows the server reason when a clone is refused', async () => {
    vi.spyOn(api, 'apiGet').mockResolvedValue([{ id: 'w1', name: 'Daily' }]);
    vi.spyOn(repoProvisionApi, 'clone').mockRejectedValue(new api.ApiError('POST', '/x', 422, { message: 'Hanya URL GitHub yang diterima' }));
    render(<RepoProvisionPanel onChanged={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: 'Tambah repo' }));
    fireEvent.change(await screen.findByLabelText('URL GitHub'), { target: { value: 'https://evil.com/a/b' } });
    fireEvent.change(screen.getByLabelText('Nama folder'), { target: { value: 'x' } });
    fireEvent.click(screen.getByRole('button', { name: 'Clone' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Hanya URL GitHub yang diterima');
  });
});
