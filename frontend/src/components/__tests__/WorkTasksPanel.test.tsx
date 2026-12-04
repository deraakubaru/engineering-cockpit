import { describe, it, expect, vi, afterEach, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react';
import { WorkTasksPanel } from '../WorkTasksPanel';
import { workTaskApi, type WorkTask } from '../../lib/workTasks';

const STAGES = ['RECEIVED', 'INITIAL_SOLUTION', 'BRANCH_READY', 'PLANNING', 'IN_PROGRESS', 'TESTING', 'READY_TO_SUBMIT', 'SUBMITTED'];

const task = (over: Partial<WorkTask>): WorkTask => ({
  id: 't1', reference: 'TKT-42', title: 'Fix export', description: '', workspace_id: null, repo_names: [], planned_repos: [], stage: 'INITIAL_SOLUTION', stage_index: 1,
  stage_count: 8, next_step: 'Prepare a branch in the related repos.', can_advance: true, created_at: null, updated_at: null,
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
    expect(within(card).getByText('Stage 2 of 8: Initial solution')).toBeInTheDocument();
    expect(within(card).getByText(/Prepare a branch in the related repos/)).toBeInTheDocument();
    expect(within(card).getByRole('button', { name: 'Next: Branch ready' })).toBeInTheDocument();
    expect(within(card).getByRole('button', { name: 'Back' })).toBeInTheDocument();
  });

  it('moves exactly one stage forward when asked', async () => {
    const change = vi.spyOn(workTaskApi, 'changeStage').mockResolvedValue(task({}));
    render(<WorkTasksPanel />);
    const card = await screen.findByTestId('task-t1');
    fireEvent.click(within(card).getByRole('button', { name: 'Next: Branch ready' }));
    await waitFor(() => expect(change).toHaveBeenCalledWith('t1', 'BRANCH_READY'));
  });

  it('creates a task from the form with title, reference and description', async () => {
    const create = vi.spyOn(workTaskApi, 'create').mockResolvedValue(task({ id: 't2', title: 'Baru' }));
    render(<WorkTasksPanel />);
    await screen.findByTestId('task-t1');
    fireEvent.click(screen.getByRole('button', { name: 'New task' }));
    fireEvent.change(screen.getByLabelText('Task title'), { target: { value: 'Baru' } });
    fireEvent.change(screen.getByLabelText('Reference number'), { target: { value: 'TKT-9' } });
    fireEvent.change(screen.getByLabelText('Task description'), { target: { value: 'Deskripsi' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save task' }));
    await waitFor(() => expect(create).toHaveBeenCalledWith(expect.objectContaining({ title: 'Baru', reference: 'TKT-9', description: 'Deskripsi' })));
  });
});
