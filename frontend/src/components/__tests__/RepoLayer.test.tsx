import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { RepoLayerPicker } from '../RepoLayer';
import { repoApi } from '../../lib/repos';

afterEach(() => vi.restoreAllMocks());

describe('RepoLayerPicker', () => {
  it('shows the suggestion and lets the operator confirm it', async () => {
    vi.spyOn(repoApi, 'layer')
      .mockResolvedValueOnce({ layer: null, suggested: 'frontend', reason: 'frontend framework: React', options: ['frontend', 'backend'] })
      .mockResolvedValueOnce({ layer: 'frontend', suggested: 'frontend', reason: 'frontend framework: React', options: ['frontend', 'backend'] });
    const setLayer = vi.spyOn(repoApi, 'setLayer').mockResolvedValue({ layer: 'frontend' });
    render(<RepoLayerPicker resourceId="r1" hasOperatorToken />);

    fireEvent.click(await screen.findByRole('button', { name: 'Use suggestion: frontend' }));
    await waitFor(() => expect(setLayer).toHaveBeenCalledWith('r1', 'frontend'));
  });

  it('does not offer a suggestion that needs a human choice (mixed)', async () => {
    vi.spyOn(repoApi, 'layer').mockResolvedValue({ layer: null, suggested: 'mixed', reason: 'both sides present', options: ['frontend', 'backend'] });
    render(<RepoLayerPicker resourceId="r1" hasOperatorToken />);
    expect(await screen.findByRole('button', { name: 'Use suggestion: mixed' })).toBeDisabled();
  });
});
