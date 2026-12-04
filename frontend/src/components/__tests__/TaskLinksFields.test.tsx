import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { TaskLinksFields } from '../TaskLinksFields';
import * as api from '../../lib/api';

afterEach(() => vi.restoreAllMocks());

describe('TaskLinksFields', () => {
  it('adds a planned repo that does not exist yet, with its purpose', () => {
    vi.spyOn(api, 'apiGet').mockResolvedValue([]);
    const onChange = vi.fn();
    render(<TaskLinksFields value={{ workspace_id: null, repo_names: [], planned_repos: [] }} onChange={onChange} />);

    fireEvent.change(screen.getByLabelText('Nama repo baru'), { target: { value: 'export-service' } });
    fireEvent.change(screen.getByLabelText('Tujuan repo baru'), { target: { value: 'service CSV' } });
    fireEvent.click(screen.getByRole('button', { name: 'Tambah' }));

    expect(onChange).toHaveBeenCalledWith({ workspace_id: null, repo_names: [], planned_repos: [{ name: 'export-service', purpose: 'service CSV' }] });
  });

  it('keeps every link optional: nothing is required to save', () => {
    vi.spyOn(api, 'apiGet').mockResolvedValue([]);
    render(<TaskLinksFields value={{ workspace_id: null, repo_names: [], planned_repos: [] }} onChange={vi.fn()} />);
    expect(screen.getByLabelText('Workspace')).toHaveValue('');
    expect(screen.getByRole('button', { name: 'Tambah' })).toBeDisabled();
  });
});
