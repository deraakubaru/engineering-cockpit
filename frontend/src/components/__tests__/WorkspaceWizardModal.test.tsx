import '@testing-library/jest-dom/vitest';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { WorkspaceWizardModal } from '../WorkspaceWizardModal';
import * as api from '../../lib/api';

describe('WorkspaceWizardModal (ADR-005 Guided Setup Wizard)', () => {
  const mockExistingWorkspaces = [
    { id: 'ws-1', name: 'Existing Workspace', slug: 'existing-workspace' },
  ];

  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('renders Step 1, auto-generates slug, and validates duplicates', () => {
    const showToast = vi.fn();
    render(
      <WorkspaceWizardModal
        isOpen={true}
        onClose={vi.fn()}
        existingWorkspaces={mockExistingWorkspaces}
        onSuccess={vi.fn()}
        showToast={showToast}
      />
    );

    expect(screen.getByText('Register New Engineering Workspace')).toBeInTheDocument();
    expect(screen.getByText('Identity')).toBeInTheDocument();

    const nameInput = screen.getByPlaceholderText('e.g. WMS Logistics & Inbound Slice');
    fireEvent.change(nameInput, { target: { value: 'Existing Workspace' } });

    // Should indicate duplicate slug
    expect(screen.getByText('Slug already in use')).toBeInTheDocument();
  });

  it('navigates through preview scan, membership matrix, and commits atomically', async () => {
    const showToast = vi.fn();
    const onSuccess = vi.fn();
    const onClose = vi.fn();

    vi.spyOn(api, 'apiGet').mockResolvedValue([
      { id: 'res-external-1', canonical_name: 'external-billing', resource_type: 'REPOSITORY' },
    ]);

    vi.spyOn(api, 'apiPost').mockImplementation(async (path: string, body?: any) => {
      if (path === '/workspaces/preview-scan') {
        return {
          valid_paths: ['C:\\laragon\\www'],
          invalid_paths: [],
          discovered_items: [
            {
              fingerprint: 'fp-wms-core',
              canonical_name: 'wms-core',
              resource_type: 'REPOSITORY',
              physical_path: 'C:\\laragon\\www\\wms-core',
              is_existing: false,
              recommended_association: 'PRIMARY',
            },
          ],
        };
      }
      if (path === '/workspaces') {
        return {
          workspace: { id: 'ws-new-99', name: 'Logistics Alpha', slug: 'logistics-alpha' },
          initial_members_assigned: 1,
        };
      }
      return {};
    });

    render(
      <WorkspaceWizardModal
        isOpen={true}
        onClose={onClose}
        existingWorkspaces={mockExistingWorkspaces}
        onSuccess={onSuccess}
        showToast={showToast}
      />
    );

    // Step 1: Input valid name
    const nameInput = screen.getByPlaceholderText('e.g. WMS Logistics & Inbound Slice');
    fireEvent.change(nameInput, { target: { value: 'Logistics Alpha' } });

    // Click Next to Step 2
    fireEvent.click(screen.getByRole('button', { name: /Next/i }));

    // Step 2: Root paths
    await waitFor(() => {
      expect(screen.getByText('Multi-Root Directory Scanning (ADR-003 & ADR-006)')).toBeInTheDocument();
    });

    // Click Next to trigger preview scan and move to Step 3
    fireEvent.click(screen.getByRole('button', { name: /Next/i }));

    // Step 3: Discovery Matrix
    await waitFor(() => {
      expect(screen.getByText('Smart Resource Membership Matrix')).toBeInTheDocument();
      expect(screen.getByText('wms-core')).toBeInTheDocument();
    });

    // Step 3 -> Step 4
    fireEvent.click(screen.getByRole('button', { name: /Next/i }));

    // Step 4: Safety & Policy
    await waitFor(() => {
      expect(screen.getByText('Environment & Safety Policy (ADR-021 & ADR-023)')).toBeInTheDocument();
    });

    // Step 4 -> Step 5
    fireEvent.click(screen.getByRole('button', { name: /Next/i }));

    // Step 5: Summary & Confirm
    await waitFor(() => {
      expect(screen.getByText('Ready to Initialize Workspace')).toBeInTheDocument();
      expect(screen.getByRole('button', { name: /Create & Initialize Workspace/i })).toBeInTheDocument();
    });

    // Click Finish
    fireEvent.click(screen.getByRole('button', { name: /Create & Initialize Workspace/i }));

    await waitFor(() => {
      expect(onSuccess).toHaveBeenCalledWith('ws-new-99', 'Logistics Alpha');
      expect(onClose).toHaveBeenCalled();
    });
  });
  it('shows preview-scan failures inline instead of behind the modal', async () => {
    const showToast = vi.fn();
    vi.spyOn(api, 'apiGet').mockResolvedValue([]);
    const post = vi
      .spyOn(api, 'apiPost')
      .mockRejectedValueOnce(new api.ApiError('POST', '/workspaces/preview-scan', 401, 'Authentication required'))
      .mockRejectedValueOnce(new api.ApiError('POST', '/workspaces/preview-scan', 500, 'disk unavailable'));

    render(
      <WorkspaceWizardModal
        isOpen={true}
        onClose={vi.fn()}
        existingWorkspaces={mockExistingWorkspaces}
        onSuccess={vi.fn()}
        showToast={showToast}
      />
    );
    fireEvent.change(screen.getByPlaceholderText('e.g. WMS Logistics & Inbound Slice'), { target: { value: 'Scan Test' } });
    fireEvent.click(screen.getByRole('button', { name: /Next/ }));

    fireEvent.click(await screen.findByRole('button', { name: /Test & Preview Scan/ }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Scanning needs the operator key');

    fireEvent.click(screen.getByRole('button', { name: /Test & Preview Scan/ }));
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('Preview scan failed: disk unavailable'));
    expect(post).toHaveBeenCalledTimes(2);
    expect(showToast).not.toHaveBeenCalled();
  });
});
