import React, { useEffect, useState } from 'react';
import { AlertTriangle, CheckCircle2, KeyRound, ShieldCheck, XCircle } from 'lucide-react';
import { ApiError, describeApiError } from '../../lib/api';
import {
  CANDIDATE_PROMOTION_WINDOW_SEC,
  governanceApi,
  type ActiveBaseline,
  type BaselineHistory,
  type DecommissionChallenge,
  type LegacyPreview,
  type ValidationReport,
} from '../../lib/governance';
import { RiskConfirmationModal, type RiskConfirmRequest } from '../RiskConfirmationModal';
import { DriftReviewPanel } from './DriftReviewPanel';
import type { ShowToast } from '../../shell/types';

/** Backend timestamps are UTC; some are serialized without an offset. */
export function parseUtc(ts: string | null | undefined): number | null {
  if (!ts) return null;
  const hasZone = /[zZ]|[+-]\d{2}:?\d{2}$/.test(ts);
  const ms = Date.parse(hasZone ? ts : `${ts}Z`);
  return Number.isNaN(ms) ? null : ms;
}

/** Seconds left in the candidate promotion window (negative once expired). */
export function promotionSecondsLeft(capturedAt: string | null | undefined, now: number): number | null {
  const t = parseUtc(capturedAt);
  return t === null ? null : Math.floor((t + CANDIDATE_PROMOTION_WINDOW_SEC * 1000 - now) / 1000);
}

const short = (h: string | null | undefined) => (h ? `${h.slice(0, 12)}…` : '—');

interface SelectedCandidate {
  id: string;
  revision: number;
  capturedAt: string | null;
}

interface ErrorState {
  text: string;
  reasons: string[];
}

function toErrorState(err: unknown): ErrorState {
  const reasons =
    err instanceof ApiError && err.detail && typeof err.detail === 'object' && !Array.isArray(err.detail)
      ? ((err.detail as { gating_reasons?: string[] }).gating_reasons ?? [])
      : [];
  return { text: describeApiError(err), reasons };
}

const btn = 'px-3 py-1.5 rounded-lg text-xs font-semibold transition disabled:opacity-40 disabled:cursor-not-allowed';

export interface BaselineLifecyclePanelProps {
  workspaceId: string;
  active: ActiveBaseline;
  history: BaselineHistory;
  hasOperatorToken: boolean;
  onRequestAuth: () => void;
  onChanged: () => Promise<void> | void;
  showToast: ShowToast;
}

/** Candidate → validate → promote → deactivate lifecycle, plus legacy H1 retirement (H2.5). */
export const BaselineLifecyclePanel: React.FC<BaselineLifecyclePanelProps> = ({
  workspaceId,
  active,
  history,
  hasOperatorToken,
  onRequestAuth,
  onChanged,
  showToast,
}) => {
  const [note, setNote] = useState('');
  const [candidate, setCandidate] = useState<SelectedCandidate | null>(null);
  const [report, setReport] = useState<ValidationReport | null>(null);
  const [changeReason, setChangeReason] = useState('');
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<ErrorState | null>(null);
  const [confirm, setConfirm] = useState<RiskConfirmRequest | null>(null);
  const [now, setNow] = useState(() => Date.now());

  const [legacyPreview, setLegacyPreview] = useState<LegacyPreview | null>(null);
  const [challenge, setChallenge] = useState<DecommissionChallenge | null>(null);
  const [statement, setStatement] = useState('');

  useEffect(() => {
    const t = window.setInterval(() => setNow(Date.now()), 15000);
    return () => window.clearInterval(t);
  }, []);

  // Workspace switch resets any in-flight flow.
  useEffect(() => {
    setCandidate(null);
    setReport(null);
    setError(null);
    setLegacyPreview(null);
    setChallenge(null);
    setStatement('');
  }, [workspaceId]);

  const ab = active.active_baseline;
  const isLegacy = ab?.config_type === 'LEGACY_H1';
  const openCandidates = history.revisions.filter((r) => r.status === 'CANDIDATE' && !r.is_active && !r.is_legacy);
  const secondsLeft = candidate ? promotionSecondsLeft(candidate.capturedAt, now) : null;
  const windowExpired = secondsLeft !== null && secondsLeft <= 0;

  const run = async (step: string, fn: () => Promise<void>) => {
    setBusy(step);
    setError(null);
    try {
      await fn();
    } catch (err) {
      setError(toErrorState(err));
    } finally {
      setBusy(null);
    }
  };

  const selectCandidate = (c: SelectedCandidate) => {
    setCandidate(c);
    setReport(null);
    setError(null);
  };

  const createCandidate = () =>
    run('create', async () => {
      const c = await governanceApi.createCandidate(workspaceId, note.trim());
      selectCandidate({ id: c.candidate_id, revision: c.revision_number, capturedAt: c.captured_at });
      setNote('');
      showToast(`Candidate baseline #${c.revision_number} captured.`, 'info');
      await onChanged();
    });

  const validate = () =>
    candidate &&
    run('validate', async () => {
      setReport(await governanceApi.validate(workspaceId, candidate.id));
    });

  const askPromote = () => {
    if (!report) return;
    setConfirm({
      title: `Promote baseline #${report.revision_number}`,
      actionName: 'baseline.promote',
      riskLevel: 'CONFIRMED',
      targetLabel: `snapshot ${short(report.snapshot_hash)}`,
      description: report.active_baseline_revision
        ? `Revision #${report.active_baseline_revision} will be superseded and #${report.revision_number} becomes the active baseline.`
        : `#${report.revision_number} becomes the first active baseline for this workspace.`,
      confirmLabel: 'Promote',
      onConfirm: async () => {
        // Errors go to the panel (not the modal) so 422 gating reasons stay readable.
        setError(null);
        let res;
        try {
          res = await governanceApi.promote(workspaceId, report, changeReason.trim());
        } catch (err) {
          setError(toErrorState(err));
          return;
        }
        showToast(`Baseline #${res.revision_number} is now active.`, 'info');
        setCandidate(null);
        setReport(null);
        setChangeReason('');
        await onChanged();
      },
    });
  };

  const askDeactivate = () => {
    if (!ab) return;
    setConfirm({
      title: `Deactivate baseline #${ab.revision_number}`,
      actionName: 'baseline.deactivate',
      riskLevel: 'CONFIRMED',
      description: 'The workspace will have no active baseline until another candidate is promoted.',
      confirmLabel: 'Deactivate',
      onConfirm: async () => {
        setError(null);
        try {
          await governanceApi.deactivate(workspaceId, 'Manual deactivation by operator (UI)');
        } catch (err) {
          setError(toErrorState(err));
          return;
        }
        showToast(`Baseline #${ab.revision_number} deactivated.`, 'warn');
        await onChanged();
      },
    });
  };

  const startLegacyRetirement = () =>
    run('legacy-preview', async () => {
      setChallenge(null);
      setStatement('');
      setLegacyPreview(await governanceApi.legacyPreview(workspaceId));
    });

  const issueChallenge = () =>
    run('legacy-challenge', async () => {
      setStatement('');
      setChallenge(await governanceApi.legacyChallenge(workspaceId));
    });

  const confirmDecommission = () =>
    challenge &&
    run('legacy-confirm', async () => {
      await governanceApi.legacyConfirm(workspaceId, challenge, statement);
      showToast('Legacy baseline decommissioned.', 'warn');
      setLegacyPreview(null);
      setChallenge(null);
      setStatement('');
      await onChanged();
    });

  const needsToken = !hasOperatorToken;

  return (
    <div className="space-y-5">
      {needsToken && (
        <div className="flex items-center justify-between gap-3 p-3 rounded-xl border border-amber-500/30 bg-amber-500/10 text-xs text-amber-200">
          <span>Read-only view. Creating, promoting and retiring baselines needs the operator key.</span>
          <button onClick={onRequestAuth} className={`${btn} bg-amber-500/20 hover:bg-amber-500/30 inline-flex items-center gap-1.5`}>
            <KeyRound className="w-3.5 h-3.5" /> Unlock
          </button>
        </div>
      )}

      {/* Active baseline */}
      <div className="p-4 rounded-xl border border-slate-800 bg-slate-900/60" data-testid="active-baseline">
        <div className="flex items-start justify-between gap-3">
          <div>
            <div className="text-[11px] text-slate-400">Active baseline</div>
            {ab ? (
              <div className="mt-1 space-y-0.5">
                <div className="text-sm font-bold text-slate-100 flex items-center gap-2">
                  Revision #{ab.revision_number}
                  <span
                    className={`text-[10px] px-1.5 py-0.5 rounded border ${
                      isLegacy
                        ? 'bg-amber-500/15 text-amber-300 border-amber-500/30'
                        : 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30'
                    }`}
                  >
                    {isLegacy ? 'LEGACY H1' : ab.status}
                  </span>
                </div>
                <div className="text-[11px] text-slate-400">{ab.change_reason}</div>
                <div className="text-[10px] font-mono text-slate-500">snapshot {short(ab.snapshot_hash)}</div>
              </div>
            ) : (
              <div className="mt-1 text-sm text-slate-300">None. Drift is not being compared against an approved baseline.</div>
            )}
          </div>
          {ab && !isLegacy && (
            <button
              onClick={askDeactivate}
              disabled={needsToken || !!busy}
              className={`${btn} bg-rose-500/15 hover:bg-rose-500/25 text-rose-300 border border-rose-500/30`}
            >
              Deactivate
            </button>
          )}
        </div>
      </div>

      {error && (
        <div className="p-3 rounded-xl border border-rose-500/30 bg-rose-500/10 text-xs text-rose-200 space-y-1" role="alert">
          <div className="font-semibold">{error.text}</div>
          {error.reasons.length > 0 && (
            <ul className="list-disc pl-5 space-y-0.5">
              {error.reasons.map((r) => (
                <li key={r}>{r}</li>
              ))}
            </ul>
          )}
        </div>
      )}

      {isLegacy ? (
        /* Legacy H1 retirement (decommission path) */
        <div className="p-4 rounded-xl border border-amber-500/30 bg-amber-500/5 space-y-3" data-testid="legacy-panel">
          <div className="flex items-center gap-2 text-sm font-semibold text-amber-200">
            <AlertTriangle className="w-4 h-4" /> This workspace still runs on a Phase H1 legacy baseline
          </div>
          <p className="text-xs text-slate-300">
            Modern candidates cannot be validated or promoted while the legacy baseline is active. Retire it first;
            afterwards the workspace has no active baseline until a new candidate passes gating and is promoted.
          </p>
          {!legacyPreview && (
            <button
              onClick={startLegacyRetirement}
              disabled={!!busy}
              className={`${btn} bg-amber-500/20 hover:bg-amber-500/30 text-amber-200`}
            >
              {busy === 'legacy-preview' ? 'Checking…' : 'Review legacy retirement'}
            </button>
          )}
          {legacyPreview && (
            <div className="space-y-3 text-xs">
              <div className="text-slate-300">
                Target: legacy revision #{legacyPreview.revision_number} · snapshot{' '}
                <span className="font-mono">{short(legacyPreview.snapshot_hash)}</span> ·{' '}
                {legacyPreview.eligible_for_decommission ? 'eligible' : 'not eligible'}
              </div>
              {!challenge ? (
                <button
                  onClick={issueChallenge}
                  disabled={needsToken || !!busy || !legacyPreview.eligible_for_decommission}
                  className={`${btn} bg-amber-500/20 hover:bg-amber-500/30 text-amber-200`}
                >
                  {busy === 'legacy-challenge' ? 'Issuing…' : 'Issue decommission challenge'}
                </button>
              ) : (
                <div className="space-y-2">
                  <div className="text-slate-400">
                    Type the statement below exactly to confirm (challenge valid for {Math.round(challenge.ttl_seconds / 60)}{' '}
                    minutes, single use):
                  </div>
                  <div className="p-2 rounded bg-slate-950 border border-slate-800 font-mono text-[11px] text-amber-200 select-all">
                    {challenge.required_statement}
                  </div>
                  <input
                    aria-label="Affirmation statement"
                    value={statement}
                    onChange={(e) => setStatement(e.target.value)}
                    className="w-full bg-slate-900 border border-slate-700 rounded-md px-2.5 py-1.5 font-mono text-[11px] text-slate-200"
                  />
                  <button
                    onClick={confirmDecommission}
                    disabled={needsToken || !!busy || statement.trim() !== challenge.required_statement}
                    className={`${btn} bg-rose-600 hover:bg-rose-500 text-white`}
                  >
                    {busy === 'legacy-confirm' ? 'Decommissioning…' : 'Permanently decommission legacy baseline'}
                  </button>
                </div>
              )}
            </div>
          )}
        </div>
      ) : (
        /* Modern lifecycle */
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-5 items-start">
          <div className="p-4 rounded-xl border border-slate-800 bg-slate-900/60 space-y-3">
            <div className="text-xs font-semibold text-slate-200">1. Capture a candidate</div>
            <p className="text-[11px] text-slate-400">
              Snapshots the current harness graph and drift evidence. Candidates must be promoted within{' '}
              {CANDIDATE_PROMOTION_WINDOW_SEC / 60} minutes of capture.
            </p>
            <div className="flex gap-2">
              <input
                value={note}
                onChange={(e) => setNote(e.target.value)}
                placeholder="Note (optional)"
                className="flex-1 bg-slate-900 border border-slate-700 rounded-md px-2.5 py-1.5 text-xs text-slate-200"
              />
              <button
                onClick={createCandidate}
                disabled={needsToken || !!busy}
                className={`${btn} bg-blue-600 hover:bg-blue-500 text-white`}
              >
                {busy === 'create' ? 'Capturing…' : 'Capture candidate'}
              </button>
            </div>
            <div className="pt-2 border-t border-slate-800 space-y-2">
              <p className="text-[11px] text-slate-400">
                Drift with confirmed HIGH or unverified findings blocks promotion until each scope is accepted or
                acknowledged. Review it here to capture a candidate that carries those decisions.
              </p>
              <DriftReviewPanel
                workspaceId={workspaceId}
                canMutate={!needsToken}
                onCaptured={async (c) => {
                  selectCandidate({ id: c.candidate_id, revision: c.revision_number, capturedAt: c.captured_at });
                  showToast(`Reviewed candidate #${c.revision_number} captured.`, 'info');
                  await onChanged();
                }}
              />
            </div>
            {openCandidates.length > 0 && (
              <div className="space-y-1">
                <div className="text-[11px] text-slate-500">Or pick an existing candidate:</div>
                <div className="flex flex-wrap gap-1.5">
                  {openCandidates.map((r) => (
                    <button
                      key={r.id}
                      onClick={() => selectCandidate({ id: r.id, revision: r.revision_number, capturedAt: r.created_at })}
                      className={`px-2 py-1 rounded-md text-[11px] border ${
                        candidate?.id === r.id
                          ? 'bg-blue-600/25 border-blue-500/50 text-blue-200'
                          : 'bg-slate-800/70 border-slate-700 text-slate-300'
                      }`}
                    >
                      #{r.revision_number}
                    </button>
                  ))}
                </div>
              </div>
            )}
          </div>

          <div className="p-4 rounded-xl border border-slate-800 bg-slate-900/60 space-y-3" data-testid="candidate-panel">
            <div className="text-xs font-semibold text-slate-200">2. Validate &amp; promote</div>
            {!candidate ? (
              <div className="text-[11px] text-slate-500">Capture or pick a candidate first.</div>
            ) : (
              <>
                <div className="text-[11px] text-slate-300 flex items-center justify-between">
                  <span>Candidate #{candidate.revision}</span>
                  {secondsLeft !== null && (
                    <span className={windowExpired ? 'text-rose-300' : 'text-slate-400'}>
                      {windowExpired
                        ? 'promotion window expired: capture a new candidate'
                        : `promotion window: ${Math.ceil(secondsLeft / 60)} min left`}
                    </span>
                  )}
                </div>
                <button
                  onClick={validate}
                  disabled={!!busy}
                  className={`${btn} bg-slate-700 hover:bg-slate-600 text-slate-100`}
                >
                  {busy === 'validate' ? 'Validating against live evidence…' : 'Validate'}
                </button>

                {report && (
                  <div className="space-y-2 text-[11px]" data-testid="validation-report">
                    <div
                      className={`flex items-center gap-1.5 font-semibold ${
                        report.can_promote ? 'text-emerald-300' : 'text-rose-300'
                      }`}
                    >
                      {report.can_promote ? <CheckCircle2 className="w-4 h-4" /> : <XCircle className="w-4 h-4" />}
                      Gating {report.gating_status}
                    </div>
                    <div className="text-slate-400">
                      Hash {report.hash_verified ? 'verified' : 'MISMATCH'} · evidence{' '}
                      {report.digest_matches ? 'unchanged since capture' : 'changed since capture'}
                    </div>
                    {report.gating_reasons.length > 0 && (
                      <ul className="list-disc pl-5 space-y-0.5 text-rose-200 max-h-48 overflow-auto">
                        {report.gating_reasons.map((r) => (
                          <li key={r}>{r}</li>
                        ))}
                      </ul>
                    )}
                    {report.can_promote && (
                      <div className="flex gap-2 pt-1">
                        <input
                          value={changeReason}
                          onChange={(e) => setChangeReason(e.target.value)}
                          placeholder="Change reason"
                          className="flex-1 bg-slate-900 border border-slate-700 rounded-md px-2.5 py-1.5 text-xs text-slate-200"
                        />
                        <button
                          onClick={askPromote}
                          disabled={needsToken || !!busy || windowExpired}
                          className={`${btn} bg-emerald-600 hover:bg-emerald-500 text-white inline-flex items-center gap-1.5`}
                        >
                          <ShieldCheck className="w-3.5 h-3.5" /> Promote
                        </button>
                      </div>
                    )}
                  </div>
                )}
              </>
            )}
          </div>
        </div>
      )}

      {/* History */}
      <div className="grid grid-cols-1 lg:grid-cols-5 gap-5">
        <div className="lg:col-span-3 rounded-xl border border-slate-800 bg-slate-900/50 overflow-hidden">
          <div className="px-4 py-2.5 border-b border-slate-800 text-xs font-semibold text-slate-200">
            Revisions ({history.total_revisions})
          </div>
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="text-[11px] uppercase text-slate-400 bg-slate-900/90 border-b border-slate-800">
                <th className="py-2 px-4">Rev</th>
                <th className="py-2 px-4">Status</th>
                <th className="py-2 px-4">Snapshot</th>
                <th className="py-2 px-4">Reason</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {history.revisions.map((r) => (
                <tr key={r.id}>
                  <td className="py-2 px-4 text-slate-100 font-semibold">#{r.revision_number}</td>
                  <td className="py-2 px-4 text-[11px]">
                    <span className="text-slate-300">{r.status}</span>
                    {r.is_active && <span className="ml-1.5 text-emerald-300">active</span>}
                    {r.is_legacy && <span className="ml-1.5 text-amber-300">legacy</span>}
                  </td>
                  <td className="py-2 px-4 font-mono text-[10px] text-slate-500">{short(r.snapshot_hash)}</td>
                  <td className="py-2 px-4 text-slate-400 text-[11px]">{r.change_reason}</td>
                </tr>
              ))}
              {!history.revisions.length && (
                <tr>
                  <td colSpan={4} className="py-6 text-center text-slate-500">
                    No baseline revisions yet.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
        <div className="lg:col-span-2 rounded-xl border border-slate-800 bg-slate-900/50 p-4 space-y-2">
          <div className="text-xs font-semibold text-slate-200">Recent lifecycle events</div>
          {history.recent_events.length === 0 && <div className="text-[11px] text-slate-500">No events yet.</div>}
          {history.recent_events.map((e) => (
            <div key={e.id} className="text-[11px]">
              <div className="text-slate-300">{e.summary}</div>
              <div className="text-slate-500">
                {e.event_type} · {e.occurred_at}
              </div>
            </div>
          ))}
        </div>
      </div>

      <RiskConfirmationModal request={confirm} onCancel={() => setConfirm(null)} />
    </div>
  );
};
