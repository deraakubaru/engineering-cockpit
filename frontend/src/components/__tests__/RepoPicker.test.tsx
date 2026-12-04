import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { RepoPicker } from '../RepoPicker';

const repos = [
  { id: '1', canonical_name: 'web-daily' },
  { id: '2', canonical_name: 'backend-finance-daily' },
  { id: '3', canonical_name: 'backend-wms-daily' },
];

describe('RepoPicker', () => {
  it('filters by typed text and adds a repo as a chip', () => {
    const onChange = vi.fn();
    render(<RepoPicker repos={repos} selected={[]} onChange={onChange} />);
    fireEvent.change(screen.getByLabelText('Search repos'), { target: { value: 'finance' } });
    expect(screen.queryByRole('button', { name: '+ web-daily' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '+ backend-finance-daily' }));
    expect(onChange).toHaveBeenCalledWith(['backend-finance-daily']);
  });

  it('removes a chip with its x button and does not offer already picked repos again', () => {
    const onChange = vi.fn();
    render(<RepoPicker repos={repos} selected={['web-daily']} onChange={onChange} />);
    expect(screen.queryByRole('button', { name: '+ web-daily' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Remove web-daily' }));
    expect(onChange).toHaveBeenCalledWith([]);
  });
});
