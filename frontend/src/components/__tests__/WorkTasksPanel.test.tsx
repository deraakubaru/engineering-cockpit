import { describe, it, expect, vi, afterEach, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react';
import { WorkTasksPanel } from '../WorkTasksPanel';
import { workTaskApi, type WorkTask } from '../../lib/workTasks';

const STAGES = ['DITERIMA', 'SOLUSI_AWAL', 'BRANCH_SIAP', 'PLANNING', 'DIKERJAKAN', 'DITEST', 'SIAP_SUBMIT', 'DISUBMIT'];

const task = (over: Partial<WorkTask>): WorkTask => ({
  id: 't1', reference: 'TKT-42', title: 'Fix export', description: '', workspace_id: null, repo_names: [], planned_repos: [], stage: 'SOLUSI_AWAL', stage_index: 1,
  stage_count: 8, next_step: 'Siapkan branch di repo terkait.', can_advance: true, created_at: null, updated_at: null,
  submitted_at: null, history: [], ...over,
});

beforeEach(() => {
  vi.spyOn(workTaskApi, 'list').mockResolvedValue({ tasks: [task({})], stages: STAGES });
});
afterEach(() => vi.restoreAllMocks());

describe('WorkTasksPanel', () => {
  it('shows the task with its stage, next step and both stage buttons', async () => {
    render(<WorkTasksPanel />);
    const card = await screen.findByTestId('task-t1');
    expect(within(card).getByText(/TKT-42/)).toBeInTheDocument();
    expect(within(card).getByText('Tahap 2 dari 8: Solusi awal')).toBeInTheDocument();
    expect(within(card).getByText(/Siapkan branch di repo terkait/)).toBeInTheDocument();
    expect(within(card).getByRole('button', { name: 'Lanjut: Branch siap' })).toBeInTheDocument();
    expect(within(card).getByRole('button', { name: 'Kembali' })).toBeInTheDocument();
  });

  it('moves exactly one stage forward when asked', async () => {
    const change = vi.spyOn(workTaskApi, 'changeStage').mockResolvedValue(task({}));
    render(<WorkTasksPanel />);
    const card = await screen.findByTestId('task-t1');
    fireEvent.click(within(card).getByRole('button', { name: 'Lanjut: Branch siap' }));
    await waitFor(() => expect(change).toHaveBeenCalledWith('t1', 'BRANCH_SIAP'));
  });

  it('creates a task from the form with title, reference and description', async () => {
    const create = vi.spyOn(workTaskApi, 'create').mockResolvedValue(task({ id: 't2', title: 'Baru' }));
    render(<WorkTasksPanel />);
    await screen.findByTestId('task-t1');
    fireEvent.click(screen.getByRole('button', { name: 'Task baru' }));
    fireEvent.change(screen.getByLabelText('Judul task'), { target: { value: 'Baru' } });
    fireEvent.change(screen.getByLabelText('Nomor referensi'), { target: { value: 'TKT-9' } });
    fireEvent.change(screen.getByLabelText('Deskripsi task'), { target: { value: 'Deskripsi' } });
    fireEvent.click(screen.getByRole('button', { name: 'Simpan task' }));
    await waitFor(() => expect(create).toHaveBeenCalledWith(expect.objectContaining({ title: 'Baru', reference: 'TKT-9', description: 'Deskripsi' })));
  });
});
