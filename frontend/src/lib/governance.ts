/**
 * Typed client for the Domain G harness & baseline API (ADR-059 / ADR-060).
 * Shapes mirror the dicts returned by backend/app/domains/governance/*.
 */
import { apiDelete, apiGet, apiPost } from './api';

// ---------------------------------------------------------------------------
// Harness mapping
// ---------------------------------------------------------------------------

export interface HarnessConsumer {
  id: string;
  canonical_name: string;
  resource_type: string;
  association_type: string;
  health_status: string;
  branch: string | null;
  is_dirty: boolean | null;
  harness_dependencies: { gateway?: string[]; databases?: string[]; environment?: string[]; tests?: string[] };
  total_harness_links: number;
  is_unassigned: boolean;
}

export interface HarnessComponent {
  id: string;
  canonical_name: string;
  resource_type: string;
  health_status: string;
  port?: number | null;
  physical_path?: string | null;
  dependent_consumers?: string[];
  dependent_consumer_count?: number;
}

export interface HarnessMapping {
  graph: {
    workspace_id: string;
    workspace_name: string;
    snapshot_hash: string;
    integrity_score: number;
    summary: {
      total_registered_consumers: number;
      mapped_consumers: number;
      unassigned_consumers: number;
      harness_gateways: number;
      harness_databases: number;
      harness_environments: number;
      harness_test_runners: number;
      total_scoped_edges: number;
    };
    consumers: HarnessConsumer[];
    harness_components: {
      gateways: HarnessComponent[];
      databases: HarnessComponent[];
      environments: HarnessComponent[];
      test_runners: HarnessComponent[];
      ai_agents: HarnessComponent[];
    };
    unassigned_consumers: HarnessConsumer[];
  };
}

export interface BlastRadius {
  harness_resource: { id: string; canonical_name: string; resource_type: string };
  blast_radius_score: number;
  impacted_consumers: {
    consumer_id: string;
    canonical_name: string;
    distance: number;
    path: string[];
    branch: string | null;
    is_dirty: boolean | null;
    health_status: string;
  }[];
}

// ---------------------------------------------------------------------------
// Unified drift
// ---------------------------------------------------------------------------

export type Severity = 'CRITICAL' | 'HIGH' | 'MEDIUM' | 'LOW' | 'INFO';
export const SEVERITIES: Severity[] = ['CRITICAL', 'HIGH', 'MEDIUM', 'LOW', 'INFO'];

export interface DriftFinding {
  finding_urn: string;
  resource_canonical_name: string | null;
  domain: string;
  drift_dimension: string;
  classification_code: string;
  composite_category: string | null;
  severity: Severity;
  confidence: string;
  evidence_completeness: string;
  title: string;
  message: string;
  review_recommendation: string | null;
  expected_state: Record<string, unknown> | null;
  observed_state: Record<string, unknown> | null;
  provenance: { source_file_rel?: string | null; line_start?: number | null; extractor?: string } | null;
  is_correlated: boolean;
}

export interface UnifiedDrift {
  governance_status: {
    contract_status: string;
    audit_completeness: string;
    has_unverified_findings: boolean;
    unverified_findings_count: number;
  };
  unified_evidence_digest: string;
  extractor_execution: Record<string, { execution_status: string; completeness: string; error: string | null }>;
  total_findings_count: number;
  domain_findings_breakdown: Record<string, number>;
  severity_breakdown: Record<Severity, number>;
  findings: DriftFinding[];
  audit_timestamp: string;
}

// ---------------------------------------------------------------------------
// Baseline lifecycle
// ---------------------------------------------------------------------------

export interface ActiveBaseline {
  has_active_baseline: boolean;
  active_baseline: null | {
    id: string;
    anchor_resource_id: string;
    revision_number: number;
    status: string;
    snapshot_hash: string | null;
    config_type: 'HARNESS_BASELINE' | 'LEGACY_H1' | string;
    created_at: string | null;
    change_reason: string;
  };
}

export interface BaselineRevision {
  id: string;
  revision_number: number;
  status: string;
  is_active: boolean;
  snapshot_hash: string | null;
  created_at: string | null;
  change_reason: string;
  is_legacy: boolean;
  payload_summary: Record<string, unknown>;
}

export interface BaselineHistory {
  anchor_resource_id: string;
  active_revision: number | null;
  total_revisions: number;
  revisions: BaselineRevision[];
  recent_events: { id: string; event_type: string; severity: string; summary: string; occurred_at: string }[];
}

export interface CandidateBaseline {
  candidate_id: string;
  revision_number: number;
  snapshot_hash: string;
  integrity_score: number;
  captured_at: string;
  summary: Record<string, unknown>;
  config_payload: { unified_evidence_digest?: string } & Record<string, unknown>;
}

export interface ValidationReport {
  candidate_id: string;
  revision_number: number;
  snapshot_hash: string;
  hash_verified: boolean;
  live_evidence_digest: string;
  candidate_evidence_digest: string;
  digest_matches: boolean;
  can_promote: boolean;
  gating_status: 'PASSED' | 'BLOCKED';
  gating_reasons: string[];
  active_baseline_id: string | null;
  active_baseline_revision: number | null;
  evaluated_at: string;
}

export interface PromotionResult {
  baseline_id: string;
  revision_number: number;
  status: string;
  promoted_at: string;
  superseded_revision_number: number | null;
}

export interface LegacyPreview {
  legacy_config_id: string;
  revision_number: number;
  snapshot_hash: string;
  eligible_for_decommission: boolean;
}

export interface DecommissionChallenge {
  challenge_nonce: string;
  expires_at: string;
  ttl_seconds: number;
  target_digest: string;
  required_statement: string;
}

// ---------------------------------------------------------------------------
// Drift review (acceptance records & evidence acknowledgments, built server-side)
// ---------------------------------------------------------------------------

export interface ReviewScope {
  scope_key: string;
  domain: 'HTTP' | 'DATABASE' | 'ENVIRONMENT' | 'COMPOSITE';
  classification_code: string;
  findings_count: number;
  urn_set_digest: string;
  resources: string[];
  samples: { title: string | null; resource: string | null; severity: string }[];
  allowed_limitation_categories?: string[];
}

export interface ReviewPlan {
  evidence_digest: string;
  hard_blockers: string[];
  acceptance_scopes: ReviewScope[];
  acknowledgment_scopes: ReviewScope[];
  audit_timestamp: string;
}

/** Pins a decision to the scope as reviewed; the server rejects it if the scope changed. */
type ScopePin = Pick<ReviewScope, 'domain' | 'classification_code' | 'findings_count' | 'urn_set_digest'>;

export interface AcceptanceDecision extends ScopePin {
  rationale: string;
  expires_at: string;
}

export interface AcknowledgmentDecision extends ScopePin {
  limitation_category: string;
  rationale: string;
  expires_at?: string | null;
}

export const pinScope = (s: ReviewScope): ScopePin => ({
  domain: s.domain,
  classification_code: s.classification_code,
  findings_count: s.findings_count,
  urn_set_digest: s.urn_set_digest,
});

/** Candidates must be promoted within this many seconds of capture (backend gating rule). */
export const CANDIDATE_PROMOTION_WINDOW_SEC = 3600;

const ws = (id: string) => `/workspaces/${encodeURIComponent(id)}/harness`;

/** One drift scope as a work item. Status is derived by the server from the live audit. */
export interface DriftTask {
  scope_key: string;
  kind: 'ACCEPT' | 'ACKNOWLEDGE' | 'DOC_FIX' | null;
  domain: string;
  classification_code: string;
  findings_count: number;
  resources: string[];
  samples: { title: string | null; resource: string | null; severity: string }[];
  allowed_limitation_categories: string[];
  tables: string[];
  /** Scope keys of other open tasks that name one of the same database tables. */
  related: string[];
  /** True for COMPOSITE scopes, which are consequences of the database/HTTP findings. */
  derived: boolean;
  /** Root-cause task this derived task hangs under, if one is open. */
  parent: string | null;
  children: string[];
  prompt: string | null;
  status: 'OPEN' | 'CLAIMED' | 'RESOLVED';
  claimed_by: string | null;
  claimed_at: string | null;
}

export interface DriftTaskList {
  workspace_id: string;
  evidence_digest: string;
  hard_blockers: string[];
  tasks: DriftTask[];
  counts: Record<'OPEN' | 'CLAIMED' | 'RESOLVED', number>;
}

/** One run of a local agent on a claimed task, in its own git worktree and branch. */
export interface DriftDispatch {
  id: string;
  scope_key: string;
  repo_name: string;
  actor: string;
  status: 'RUNNING' | 'SUCCEEDED' | 'FAILED';
  branch: string;
  worktree_path: string;
  error: string | null;
  exit_code: number | null;
  started_at: string | null;
  finished_at: string | null;
  log_tail?: string;
}

/** One claim in an agent doc that does not match the folder it describes. Read-only. */
export interface DocFinding {
  doc: string;
  line: number;
  kind: 'PATH_MISSING' | 'REPO_COUNT_MISMATCH';
  claim: string;
  expected: string;
  actual: string;
}

export interface DocCheckFolder {
  label: string;
  folder: string;
  docs_checked: string[];
  findings: DocFinding[];
}

export interface DocCheckResult {
  workspace_id: string;
  checks: DocCheckFolder[];
  finding_count: number;
}

export const governanceApi = {
  docCheck: (id: string) => apiGet<DocCheckResult>(`${ws(id)}/doc-check`),
  mapping: (id: string) => apiGet<HarnessMapping>(`${ws(id)}/mapping`),
  blastRadius: (id: string, resourceId: string) =>
    apiGet<BlastRadius>(`${ws(id)}/blast-radius/${encodeURIComponent(resourceId)}`),
  unifiedDrift: (id: string) => apiGet<UnifiedDrift>(`${ws(id)}/unified-drift`),

  active: (id: string) => apiGet<ActiveBaseline>(`${ws(id)}/baseline/active`),
  history: (id: string) => apiGet<BaselineHistory>(`${ws(id)}/baseline/history`),
  createCandidate: (id: string, note: string) =>
    apiPost<CandidateBaseline>(`${ws(id)}/baseline/candidate`, { note }),
  driftTasks: (id: string) => apiGet<DriftTaskList>(`${ws(id)}/drift-tasks`),
  claimDriftTask: (id: string, scopeKey: string) =>
    apiPost<{ scope_key: string; claimed_by: string; claimed_at: string }>(
      `${ws(id)}/drift-tasks/${encodeURIComponent(scopeKey)}/claim`,
    ),
  dispatchDriftTask: (id: string, scopeKey: string, repo: string) =>
    apiPost<DriftDispatch>(`${ws(id)}/drift-tasks/${encodeURIComponent(scopeKey)}/dispatch`, { repo }),
  driftDispatches: (id: string) => apiGet<{ dispatches: DriftDispatch[] }>(`${ws(id)}/drift-tasks/dispatches`),
  driftDispatch: (id: string, dispatchId: string) =>
    apiGet<DriftDispatch>(`${ws(id)}/drift-tasks/dispatches/${encodeURIComponent(dispatchId)}`),
  releaseDriftTask: (id: string, scopeKey: string) =>
    apiDelete<{ released: boolean }>(`${ws(id)}/drift-tasks/${encodeURIComponent(scopeKey)}/claim`),
  reviewPlan: (id: string) => apiGet<ReviewPlan>(`${ws(id)}/baseline/review-plan`),
  createReviewedCandidate: (
    id: string,
    body: { note: string; acceptances: AcceptanceDecision[]; acknowledgments: AcknowledgmentDecision[] },
  ) => apiPost<CandidateBaseline>(`${ws(id)}/baseline/candidate-with-review`, body),
  validate: (id: string, candidateId: string) =>
    apiPost<ValidationReport>(`${ws(id)}/baseline/validate`, { candidate_id: candidateId }),
  /** OCC fields come from the validation report the operator just reviewed. */
  promote: (id: string, report: ValidationReport, changeReason: string) =>
    apiPost<PromotionResult>(`${ws(id)}/baseline/promote`, {
      candidate_id: report.candidate_id,
      expected_evidence_digest: report.candidate_evidence_digest,
      expected_active_id: report.active_baseline_id,
      expected_active_revision: report.active_baseline_revision,
      change_reason: changeReason,
    }),
  deactivate: (id: string, reason: string) => apiPost<unknown>(`${ws(id)}/baseline/deactivate`, { reason }),

  legacyPreview: (id: string) => apiGet<LegacyPreview>(`${ws(id)}/baseline/legacy/decommission/preview`),
  legacyChallenge: (id: string) =>
    apiPost<DecommissionChallenge>(`${ws(id)}/baseline/legacy/decommission/challenge`),
  legacyConfirm: (id: string, challenge: DecommissionChallenge, statement: string) =>
    apiPost<unknown>(`${ws(id)}/baseline/legacy/decommission/confirm`, {
      challenge_nonce: challenge.challenge_nonce,
      target_digest: challenge.target_digest,
      affirmation_statement: statement,
    }),
};
