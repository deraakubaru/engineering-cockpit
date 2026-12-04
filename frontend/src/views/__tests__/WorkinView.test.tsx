import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, within } from '@testing-library/react';
import { WorkinView } from '../WorkinView';
import { workTaskApi } from '../../lib/workTasks';

const overview = {
  counts: { running_services: 2, total_services: 5 },
  attention_repositories: [
    { id: 'r1', canonical_name: 'backend-wms-daily', state_summary: { branch: 'feat/x', counts: { modified: 2, untracked: 1 } } },
  ],
  recent_events: [{ id: 'e1', summary: 'service stopped (port 8090)' }],
};

describe('WorkinView', () => {
  beforeEach(() => {
    vi.spyOn(workTaskApi, 'list').mockResolvedValue({ tasks: [], stages: [] });
  });

  it('shows real numbers and marks the placeholders', () => {
    render(<WorkinView overview={overview} onNavigate={vi.fn()} />);
    expect(screen.getByText('2')).toBeInTheDocument();
    expect(screen.getByText(/backend-wms-daily/)).toBeInTheDocument();
    expect(screen.getByText('service stopped (port 8090)')).toBeInTheDocument();
    expect(screen.getAllByText('belum ada data').length).toBeGreaterThan(0);
  });

  it('jumps to the right page from its shortcuts', () => {
    const onNavigate = vi.fn();
    render(<WorkinView overview={overview} onNavigate={onNavigate} />);
    fireEvent.click(within(screen.getByTestId('workin')).getByRole('button', { name: 'Buka Runtime' }));
    expect(onNavigate).toHaveBeenCalledWith('RUNTIME');
  });

  it('renders without overview data', () => {
    render(<WorkinView overview={null} onNavigate={vi.fn()} />);
    expect(screen.getByText('Semua repo bersih.')).toBeInTheDocument();
  });
});
