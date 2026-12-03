import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react';
import { GovernanceView } from '../GovernanceView';
import { ApiError, describeApiError } from '../../lib/api';
import {
  governanceApi,
  type ActiveBaseline,
  type BaselineHistory,
  type DriftFinding,
  type UnifiedDrift,
  type ValidationReport,
} from '../../lib/governance';
import { parseUtc, promotionSecondsLeft } from '../../components/governance/BaselineLifecyclePanel';
import { PAGE_SIZE } from '../../components/governance/DriftFindingsPanel';

const WS = 'ws-1';
const NO_ACTIVE: ActiveBaseline = { has_active_baseline: false, active_baseline: null };
const EMPTY_HISTORY: BaselineHistory = {
  anchor_resource_id: 'anchor',
  active_revision: null,
  total_revisions: 0,
  revisions: [],
  recent_events: [],
};

function report(overrides: Partial<ValidationReport> = {}): ValidationReport {
  return {
    candidate_id: 'cand-1',
    revision_number: 3,
    snapshot_hash: 'c'.repeat(64),
    hash_verified: true,
    live_evidence_digest: 'd'.repeat(64),
    candidate_evidence_digest: 'd'.repeat(64),
    digest_matches: true,
    can_promote: true,
    gating_status: 'PASSED',
    gating_reasons: [],
    active_baseline_id: null,
    active_baseline_revision: null,
    evaluated_at: '2026-12-03T00:00:00Z',
    ...overrides,
  };
}

function renderView(props: Partial<React.ComponentProps<typeof GovernanceView>> = {}) {
  const showToast = vi.fn();
  const onRequestAuth = vi.fn();
  render(
    <GovernanceView
      workspaceId={WS}
      workspaces={[{ id: WS, slug: 'ws', name: 'Workspace One', description: '', lifecycle_status: 'ACTIVE', root_paths: [] }]}
      onSelectWorkspace={vi.fn()}
      hasOperatorToken
      onRequestAuth={onRequestAuth}
      showToast={showToast}
      {...props}
    />,
  );
  return { showToast, onRequestAuth };
}

beforeEach(() => {
  vi.spyOn(governanceApi, 'active').mockResolvedValue(NO_ACTIVE);
  vi.spyOn(governanceApi, 'history').mockResolvedValue(EMPTY_HISTORY);
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe('helpers', () => {
  it('treats offset-less backend timestamps as UTC', () => {
    expect(parseUtc('2026-11-27T08:09:45.164371')).toBe(Date.parse('2026-11-27T08:09:45.164371Z'));
    expect(parseUtc('2026-11-27T08:09:45+07:00')).toBe(Date.parse('2026-11-27T01:09:45Z'));
    expect(parseUtc(null)).toBeNull();
  });

  it('computes the remaining promotion window', () => {
    const captured = '2026-12-03T00:00:00Z';
    expect(promotionSecondsLeft(captured, Date.parse('2026-12-03T00:10:00Z'))).toBe(50 * 60);
    expect(promotionSecondsLeft(captured, Date.parse('2026-12-03T01:00:01Z'))).toBeLessThan(0);
  });

  it('describes structured API errors', () => {
    expect(describeApiError(new ApiError('POST', '/x', 409, { message: 'Busy', error_code: 'E_X' }))).toBe('Busy (E_X)');
    expect(describeApiError(new ApiError('GET', '/x', 404, 'No active baseline'))).toBe('No active baseline');
    expect(describeApiError(new ApiError('GET', '/x', 500, null))).toBe('API GET /x failed: 500');
  });
});

describe('GovernanceView', () => {
  it('asks for a workspace when none is selected', () => {
    const onSelectWorkspace = vi.fn();
    renderView({ workspaceId: null, onSelectWorkspace });
    fireEvent.click(screen.getByRole('button', { name: 'Workspace One' }));
    expect(onSelectWorkspace).toHaveBeenCalledWith(WS);
  });

  it('runs capture → validate → promote with OCC fields from the validation report', async () => {
    const captured = new Date().toISOString();
    vi.spyOn(governanceApi, 'createCandidate').mockResolvedValue({
      candidate_id: 'cand-1',
      revision_number: 3,
      snapshot_hash: 'c'.repeat(64),
      integrity_score: 1,
      captured_at: captured,
      summary: {},
      config_payload: {},
    });
    const occ = report({ active_baseline_id: 'old-active', active_baseline_revision: 2 });
    vi.spyOn(governanceApi, 'validate').mockResolvedValue(occ);
    const promote = vi.spyOn(governanceApi, 'promote').mockResolvedValue({
      baseline_id: 'cand-1',
      revision_number: 3,
      status: 'VALIDATED',
      promoted_at: captured,
      superseded_revision_number: 2,
    });

    const { showToast } = renderView();
    fireEvent.click(await screen.findByRole('button', { name: 'Capture candidate' }));
    await screen.findByText('Candidate #3');

    fireEvent.click(screen.getByRole('button', { name: 'Validate' }));
    await screen.findByText('Gating PASSED');

    fireEvent.change(screen.getByPlaceholderText('Change reason'), { target: { value: 'quarterly sign-off' } });
    fireEvent.click(screen.getByRole('button', { name: /Promote/ }));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText(/Revision #2 will be superseded/)).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Promote' }));

    await waitFor(() => expect(promote).toHaveBeenCalledWith(WS, occ, 'quarterly sign-off'));
    expect(showToast).toHaveBeenCalledWith('Baseline #3 is now active.', 'info');
  });

  it('shows gating reasons and hides promote when blocked', async () => {
    vi.spyOn(governanceApi, 'history').mockResolvedValue({
      ...EMPTY_HISTORY,
      total_revisions: 1,
      revisions: [
        {
          id: 'cand-9',
          revision_number: 9,
          status: 'CANDIDATE',
          is_active: false,
          snapshot_hash: 'e'.repeat(64),
          created_at: new Date().toISOString(),
          change_reason: 'captured',
          is_legacy: false,
          payload_summary: {},
        },
      ],
    });
    vi.spyOn(governanceApi, 'validate').mockResolvedValue(
      report({ can_promote: false, gating_status: 'BLOCKED', gating_reasons: ['1 HIGH CONFIRMED finding is not accepted'] }),
    );

    renderView();
    fireEvent.click(await screen.findByRole('button', { name: '#9' }));
    fireEvent.click(screen.getByRole('button', { name: 'Validate' }));

    expect(await screen.findByText('1 HIGH CONFIRMED finding is not accepted')).toBeInTheDocument();
    expect(screen.queryByPlaceholderText('Change reason')).toBeNull();
  });

  it('shows gating reasons from a 422 promote rejection in the panel', async () => {
    vi.spyOn(governanceApi, 'createCandidate').mockResolvedValue({
      candidate_id: 'cand-1', revision_number: 3, snapshot_hash: 'c'.repeat(64), integrity_score: 1,
      captured_at: new Date().toISOString(), summary: {}, config_payload: {},
    });
    vi.spyOn(governanceApi, 'validate').mockResolvedValue(report());
    vi.spyOn(governanceApi, 'promote').mockRejectedValue(
      new ApiError('POST', '/promote', 422, {
        message: 'Promotion blocked', error_code: 'E_DIGEST_DESYNCHRONIZED',
        gating_reasons: ['Live evidence digest changed since capture'],
      }),
    );
    renderView();
    fireEvent.click(await screen.findByRole('button', { name: 'Capture candidate' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Validate' }));
    fireEvent.click(await screen.findByRole('button', { name: /Promote/ }));
    fireEvent.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Promote' }));

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Promotion blocked (E_DIGEST_DESYNCHRONIZED)');
    expect(alert).toHaveTextContent('Live evidence digest changed since capture');
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
  });

  it('surfaces a busy 409 from candidate capture', async () => {
    vi.spyOn(governanceApi, 'createCandidate').mockRejectedValue(
      new ApiError('POST', '/candidate', 409, 'Another baseline operation is currently in progress.'),
    );
    renderView();
    fireEvent.click(await screen.findByRole('button', { name: 'Capture candidate' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Another baseline operation is currently in progress.');
  });

  it('disables mutations and offers unlock without an operator token', async () => {
    const { onRequestAuth } = renderView({ hasOperatorToken: false });
    expect(await screen.findByRole('button', { name: 'Capture candidate' })).toBeDisabled();
    fireEvent.click(screen.getByRole('button', { name: /Unlock/ }));
    expect(onRequestAuth).toHaveBeenCalled();
  });

  it('routes a legacy H1 workspace through the decommission challenge', async () => {
    vi.spyOn(governanceApi, 'active').mockResolvedValue({
      has_active_baseline: true,
      active_baseline: {
        id: 'legacy-2',
        anchor_resource_id: 'anchor',
        revision_number: 2,
        status: 'CANDIDATE',
        snapshot_hash: 'a'.repeat(64),
        config_type: 'LEGACY_H1',
        created_at: null,
        change_reason: 'old',
      },
    });
    vi.spyOn(governanceApi, 'legacyPreview').mockResolvedValue({
      legacy_config_id: 'legacy-2',
      revision_number: 2,
      snapshot_hash: 'a'.repeat(64),
      eligible_for_decommission: true,
    });
    const statement = 'I CONFIRM PERMANENT DECOMMISSION OF PHASE H1 LEGACY BASELINE REVISION 2';
    const challenge = { challenge_nonce: 'n'.repeat(32), expires_at: '', ttl_seconds: 300, target_digest: 't'.repeat(64), required_statement: statement };
    vi.spyOn(governanceApi, 'legacyChallenge').mockResolvedValue(challenge);
    const confirm = vi.spyOn(governanceApi, 'legacyConfirm').mockResolvedValue({});

    renderView();
    expect(await screen.findByTestId('legacy-panel')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Capture candidate' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Deactivate' })).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: 'Review legacy retirement' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Issue decommission challenge' }));
    const go = await screen.findByRole('button', { name: 'Permanently decommission legacy baseline' });
    expect(go).toBeDisabled();

    fireEvent.change(screen.getByLabelText('Affirmation statement'), { target: { value: statement.slice(0, -1) } });
    expect(go).toBeDisabled();
    fireEvent.change(screen.getByLabelText('Affirmation statement'), { target: { value: statement } });
    fireEvent.click(go);

    await waitFor(() => expect(confirm).toHaveBeenCalledWith(WS, challenge, statement));
  });

  it('filters and pages drift findings', async () => {
    const mk = (i: number, severity: DriftFinding['severity'], domain: string): DriftFinding => ({
      finding_urn: `urn:${i}`,
      resource_canonical_name: `repo-${i % 3}`,
      domain,
      drift_dimension: 'X',
      classification_code: 'CODE',
      composite_category: null,
      severity,
      confidence: 'CONFIRMED',
      evidence_completeness: 'COMPLETE',
      title: `Finding ${i}`,
      message: 'm',
      review_recommendation: null,
      expected_state: null,
      observed_state: null,
      provenance: null,
      is_correlated: false,
    });
    const findings = [
      ...Array.from({ length: PAGE_SIZE + 10 }, (_, i) => mk(i, 'LOW', 'HTTP')),
      mk(999, 'HIGH', 'DATABASE'),
    ];
    const drift: UnifiedDrift = {
      governance_status: { contract_status: 'DRIFT_DETECTED', audit_completeness: 'PARTIAL', has_unverified_findings: false, unverified_findings_count: 0 },
      unified_evidence_digest: 'd'.repeat(64),
      extractor_execution: { HTTP: { execution_status: 'SUCCESS', completeness: 'COMPLETE', error: null } },
      total_findings_count: findings.length,
      domain_findings_breakdown: { HTTP: PAGE_SIZE + 10, DATABASE: 1 },
      severity_breakdown: { CRITICAL: 0, HIGH: 1, MEDIUM: 0, LOW: PAGE_SIZE + 10, INFO: 0 },
      findings,
      audit_timestamp: '',
    };
    vi.spyOn(governanceApi, 'unifiedDrift').mockResolvedValue(drift);

    renderView();
    fireEvent.click(await screen.findByRole('tab', { name: 'Drift Findings' }));
    expect(await screen.findByTestId('drift-count')).toHaveTextContent(`${findings.length} shown`);
    // HIGH sorts first, and only one page is rendered
    expect(screen.getAllByText(/^Finding \d+$/)[0]).toHaveTextContent('Finding 999');
    expect(screen.getAllByText(/^Finding \d+$/)).toHaveLength(PAGE_SIZE);
    expect(screen.getByText('Page 1 / 2')).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText('Domain'), { target: { value: 'DATABASE' } });
    expect(screen.getByTestId('drift-count')).toHaveTextContent('1 shown');
    expect(screen.queryByText('Page 1 / 2')).toBeNull();
  });
});
