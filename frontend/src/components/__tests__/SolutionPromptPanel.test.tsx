import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { SolutionPromptPanel } from '../SolutionPromptPanel';
import * as api from '../../lib/api';
import { workTaskApi } from '../../lib/workTasks';

afterEach(() => vi.restoreAllMocks());

describe('SolutionPromptPanel', () => {
  it('builds the prompt from picked repos, module, constraints and evidence, and lets the operator edit it', async () => {
    vi.spyOn(api, 'apiGet').mockResolvedValue([
      { id: 'r1', canonical_name: 'web-daily', resource_type: 'REPOSITORY' },
      { id: 'r2', canonical_name: 'backend-finance-daily', resource_type: 'REPOSITORY' },
    ]);
    const build = vi.spyOn(workTaskApi, 'solutionPrompt').mockResolvedValue({ prompt: '# Tugas\nisi', repos: ['web-daily'] });
    render(<SolutionPromptPanel taskId="t1" />);

    fireEvent.change(await screen.findByLabelText('Search repos'), { target: { value: 'web' } });
    fireEvent.click(screen.getByRole('button', { name: '+ web-daily' }));
    fireEvent.change(screen.getByLabelText('Module'), { target: { value: 'Export' } });
    fireEvent.change(screen.getByLabelText('Constraints'), { target: { value: 'jangan ubah skema' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add evidence' }));
    fireEvent.change(screen.getByLabelText('Evidence title 1'), { target: { value: 'Response API' } });
    fireEvent.change(screen.getByLabelText('Evidence body 1'), { target: { value: '500 Internal' } });
    fireEvent.click(screen.getByRole('button', { name: 'Build prompt' }));

    await waitFor(() =>
      expect(build).toHaveBeenCalledWith('t1', {
        repo_names: ['web-daily'], module: 'Export', feature: '', constraints: 'jangan ubah skema',
        evidence: [{ label: 'Response API', text: '500 Internal' }],
      }),
    );
    const box = await screen.findByLabelText('Solution prompt');
    expect(box).toHaveValue('# Tugas\nisi');
    fireEvent.change(box, { target: { value: '# Tugas\nisi yang sudah diedit' } });
    expect(box).toHaveValue('# Tugas\nisi yang sudah diedit');
  });

  it('accepts the solution from the agent, which moves the task out of Received', async () => {
    vi.spyOn(api, 'apiGet').mockResolvedValue([]);
    const accept = vi.spyOn(workTaskApi, 'acceptSolution').mockResolvedValue({} as any);
    const onAccepted = vi.fn();
    render(<SolutionPromptPanel taskId="t1" stage="RECEIVED" onAccepted={onAccepted} />);
    fireEvent.click(screen.getByRole('button', { name: 'Accept solution' }));
    await waitFor(() => expect(accept).toHaveBeenCalledWith('t1'));
    await waitFor(() => expect(onAccepted).toHaveBeenCalled());
  });

  it('hides the accept action once the task is past Received', async () => {
    vi.spyOn(api, 'apiGet').mockResolvedValue([]);
    render(<SolutionPromptPanel taskId="t1" stage="INITIAL_SOLUTION" />);
    expect(screen.queryByRole('button', { name: 'Accept solution' })).toBeNull();
  });
});
