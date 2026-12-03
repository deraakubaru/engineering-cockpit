import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { DriftReviewPanel, expiryFromNow } from '../DriftReviewPanel';
import { ApiError } from '../../../lib/api';
import { governanceApi, type ReviewPlan, type ReviewScope } from '../../../lib/governance';

const scope = (over: Partial<ReviewScope>): ReviewScope => ({
  scope_key: 'HTTP:MISSING_FROM_GATEWAY',
  domain: 'HTTP',
  classification_code: 'MISSING_FROM_GATEWAY',
  findings_count: 841,
  urn_set_digest: 'a'.repeat(64),
  resources: ['repo-a', 'repo-b'],
  samples: [{ title: "POST /x missing from gateway", resource: 'repo-a', severity: 'HIGH' }],
  ...over,
});

const PLAN: ReviewPlan = {
  evidence_digest: 'd'.repeat(64),
  hard_blockers: [],
  acceptance_scopes: [
    scope({}),
    scope({ scope_key: 'DATABASE:LIVE_TABLE_MISSING', domain: 'DATABASE', classification_code: 'LIVE_TABLE_MISSING', findings_count: 36, urn_set_digest: 'b'.repeat(64) }),
  ],
  acknowledgment_scopes: [
    scope({
      scope_key: 'HTTP:UNVERIFIED_EXPRESSION',
      classification_code: 'UNVERIFIED_EXPRESSION',
      findings_count: 242,
      urn_set_digest: 'c'.repeat(64),
      allowed_limitation_categories: ['AST_GRAMMAR_COVERAGE', 'PARTIAL_DYNAMIC_AST'],
    }),
  ],
  audit_timestamp: '',
};

afterEach(() => vi.restoreAllMocks());

async function openPlan(props: Partial<React.ComponentProps<typeof DriftReviewPanel>> = {}) {
  const onCaptured = vi.fn();
  render(<DriftReviewPanel workspaceId="ws" canMutate onCaptured={onCaptured} {...props} />);
  fireEvent.click(screen.getByRole('button', { name: 'Review drift before capture' }));
  await screen.findByTestId('drift-review');
  return { onCaptured };
}

describe('DriftReviewPanel', () => {
  it('computes RFC 3339 UTC expiry timestamps', () => {
    expect(expiryFromNow(30, Date.parse('2026-12-03T00:00:00Z'))).toBe('2027-01-02T00:00:00.000Z');
  });

  it('sends pinned decisions only for selected scopes, with rationale and category', async () => {
    vi.spyOn(governanceApi, 'reviewPlan').mockResolvedValue(PLAN);
    const create = vi.spyOn(governanceApi, 'createReviewedCandidate').mockResolvedValue({
      candidate_id: 'c1', revision_number: 4, snapshot_hash: 'h', integrity_score: 1,
      captured_at: '2026-12-03T00:00:00Z', summary: {}, config_payload: {},
    });
    const { onCaptured } = await openPlan();

    expect(screen.getByText(/3 scopes left undecided/)).toBeInTheDocument();

    fireEvent.click(screen.getByLabelText('Accept HTTP:MISSING_FROM_GATEWAY'));
    const capture = screen.getByRole('button', { name: /Capture reviewed candidate \(1 accepted, 0 acknowledged\)/ });
    expect(capture).toBeDisabled(); // rationale missing

    fireEvent.change(screen.getByLabelText('Rationale for HTTP:MISSING_FROM_GATEWAY'), { target: { value: 'Gateway routes tracked in OPS-12' } });
    fireEvent.change(screen.getByLabelText('Expiry for HTTP:MISSING_FROM_GATEWAY'), { target: { value: '14' } });

    fireEvent.click(screen.getByLabelText('Acknowledge HTTP:UNVERIFIED_EXPRESSION'));
    fireEvent.change(screen.getByLabelText('Rationale for HTTP:UNVERIFIED_EXPRESSION'), { target: { value: 'Dynamic URL builders' } });
    fireEvent.change(screen.getByLabelText('Limitation category for HTTP:UNVERIFIED_EXPRESSION'), { target: { value: 'PARTIAL_DYNAMIC_AST' } });

    expect(screen.getByText(/1 scope left undecided/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /1 accepted, 1 acknowledged/ }));

    await waitFor(() => expect(create).toHaveBeenCalledTimes(1));
    const [, body] = create.mock.calls[0];
    expect(body.acceptances).toEqual([
      expect.objectContaining({
        domain: 'HTTP', classification_code: 'MISSING_FROM_GATEWAY', findings_count: 841,
        urn_set_digest: 'a'.repeat(64), rationale: 'Gateway routes tracked in OPS-12',
      }),
    ]);
    const days = (Date.parse(body.acceptances[0].expires_at) - Date.now()) / 86_400_000;
    expect(Math.round(days)).toBe(14);
    expect(body.acknowledgments).toEqual([
      expect.objectContaining({ classification_code: 'UNVERIFIED_EXPRESSION', limitation_category: 'PARTIAL_DYNAMIC_AST', findings_count: 242 }),
    ]);
    expect(onCaptured).toHaveBeenCalledWith(expect.objectContaining({ revision_number: 4 }));
  });

  it('shows stale-review errors from the server', async () => {
    vi.spyOn(governanceApi, 'reviewPlan').mockResolvedValue(PLAN);
    vi.spyOn(governanceApi, 'createReviewedCandidate').mockRejectedValue(
      new ApiError('POST', '/x', 409, {
        message: 'Scope HTTP:MISSING_FROM_GATEWAY changed since it was reviewed', error_code: 'E_REVIEW_STALE_OR_INVALID',
      }),
    );
    await openPlan();
    fireEvent.click(screen.getByLabelText('Accept HTTP:MISSING_FROM_GATEWAY'));
    fireEvent.change(screen.getByLabelText('Rationale for HTTP:MISSING_FROM_GATEWAY'), { target: { value: 'x' } });
    fireEvent.click(screen.getByRole('button', { name: /Capture reviewed candidate/ }));
    expect(await screen.findByRole('alert')).toHaveTextContent('changed since it was reviewed (E_REVIEW_STALE_OR_INVALID)');
  });

  it('lists hard blockers and blocks capture without the operator key', async () => {
    vi.spyOn(governanceApi, 'reviewPlan').mockResolvedValue({ ...PLAN, hard_blockers: ['1 confirmed CRITICAL finding(s) must be fixed'] });
    await openPlan({ canMutate: false });
    expect(screen.getByText('1 confirmed CRITICAL finding(s) must be fixed')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Capture reviewed candidate/ })).toBeDisabled();
  });
});
