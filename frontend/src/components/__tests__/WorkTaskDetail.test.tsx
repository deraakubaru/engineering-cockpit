import { describe, it, expect, vi, afterEach, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { WorkTaskDetail } from '../WorkTaskDetail';
import * as api from '../../lib/api';
import { workTaskApi, type WorkTask } from '../../lib/workTasks';

beforeEach(() => {
  vi.spyOn(api, 'apiGet').mockResolvedValue([]);
});

const STAGES = ['DITERIMA', 'SOLUSI_AWAL', 'BRANCH_SIAP', 'PLANNING', 'DIKERJAKAN', 'DITEST', 'SIAP_SUBMIT', 'DISUBMIT'];

const task: WorkTask = {
  id: 't1', reference: 'TKT-42', title: 'Fix export', description: 'Export gagal', workspace_id: null, repo_names: [], planned_repos: [], stage: 'SOLUSI_AWAL', stage_index: 1,
  stage_count: 8, next_step: 'Siapkan branch di repo terkait.', can_advance: true, created_at: null, updated_at: null,
  submitted_at: null, history: [{ from: 'DITERIMA', to: 'SOLUSI_AWAL', at: '2026-12-04T10:00:00Z' }],
};

afterEach(() => vi.restoreAllMocks());

describe('WorkTaskDetail', () => {
  it('shows the task, its stage, history, and the sections still to be designed', async () => {
    vi.spyOn(workTaskApi, 'get').mockResolvedValue(task);
    vi.spyOn(workTaskApi, 'list').mockResolvedValue({ tasks: [task], stages: STAGES });
    render(<WorkTaskDetail taskId="t1" onBack={vi.fn()} />);

    expect(await screen.findByRole('heading', { name: 'Fix export' })).toBeInTheDocument();
    expect(screen.getByText(/Tahap 2 dari 8/)).toBeInTheDocument();
    expect(screen.getAllByText('akan dibahas')).toHaveLength(3);
  });

  it('saves edits to title and description', async () => {
    vi.spyOn(workTaskApi, 'get').mockResolvedValue(task);
    vi.spyOn(workTaskApi, 'list').mockResolvedValue({ tasks: [task], stages: STAGES });
    const update = vi.spyOn(workTaskApi, 'update').mockResolvedValue({ ...task, title: 'Fix export CSV' });
    render(<WorkTaskDetail taskId="t1" onBack={vi.fn()} />);

    fireEvent.click(await screen.findByRole('button', { name: 'Perbarui task' }));
    const title = screen.getByLabelText('Judul task');
    fireEvent.change(title, { target: { value: 'Fix export CSV' } });
    fireEvent.click(screen.getByRole('button', { name: 'Simpan perubahan' }));

    await waitFor(() => expect(update).toHaveBeenCalledWith('t1', expect.objectContaining({ title: 'Fix export CSV', reference: 'TKT-42', description: 'Export gagal' })));
  });

  it('goes back when asked', async () => {
    vi.spyOn(workTaskApi, 'get').mockResolvedValue(task);
    vi.spyOn(workTaskApi, 'list').mockResolvedValue({ tasks: [task], stages: STAGES });
    const onBack = vi.fn();
    render(<WorkTaskDetail taskId="t1" onBack={onBack} />);
    fireEvent.click(await screen.findByRole('button', { name: /Kembali ke Workin/ }));
    expect(onBack).toHaveBeenCalled();
  });
});
