import React, { useState } from 'react';
import { AlertOctagon, ChevronDown, ChevronRight } from 'lucide-react';
import { describeApiError } from '../../lib/api';
import {
  governanceApi,
  pinScope,
  type AcceptanceDecision,
  type AcknowledgmentDecision,
  type CandidateBaseline,
  type ReviewPlan,
  type ReviewScope,
} from '../../lib/governance';

export const EXPIRY_OPTIONS_DAYS = [14, 30, 60, 90];

/** RFC 3339 UTC timestamp `days` from `now`. */
export function expiryFromNow(days: number, now: number = Date.now()): string {
  return new Date(now + days * 86_400_000).toISOString();
}

interface Draft {
  selected: boolean;
  rationale: string;
  days: number;
  category: string;
}

const emptyDraft = (scope: ReviewScope): Draft => ({
  selected: false,
  rationale: '',
  days: 30,
  category: scope.allowed_limitation_categories?.[0] ?? '',
});

const ScopeCard: React.FC<{
  scope: ReviewScope;
  kind: 'accept' | 'ack';
  draft: Draft;
  onChange: (d: Draft) => void;
  disabled: boolean;
}> = ({ scope, kind, draft, onChange, disabled }) => {
  const [open, setOpen] = useState(false);
  const label = kind === 'accept' ? 'Accept' : 'Acknowledge';
  const missingRationale = draft.selected && !draft.rationale.trim();
  return (
    <div
      className={`rounded-lg border p-3 space-y-2 ${draft.selected ? 'border-blue-500/40 bg-blue-950/20' : 'border-slate-800 bg-slate-900/40'}`}
      data-testid={`scope-${scope.scope_key}`}
    >
      <div className="flex items-start justify-between gap-3">
        <label className="flex items-start gap-2 text-xs text-slate-200 cursor-pointer">
          <input
            type="checkbox"
            aria-label={`${label} ${scope.scope_key}`}
            checked={draft.selected}
            disabled={disabled}
            onChange={(e) => onChange({ ...draft, selected: e.target.checked })}
            className="mt-0.5"
          />
          <span>
            <span className="font-mono font-semibold">{scope.classification_code}</span>
            <span className="text-slate-400"> · {scope.domain}</span>
            <span className="block text-[11px] text-slate-400">
              {scope.findings_count} finding{scope.findings_count === 1 ? '' : 's'} across {scope.resources.length} resource
              {scope.resources.length === 1 ? '' : 's'}
            </span>
          </span>
        </label>
        <button onClick={() => setOpen(!open)} className="text-[11px] text-slate-400 hover:text-slate-200 inline-flex items-center gap-1">
          {open ? <ChevronDown className="w-3 h-3" /> : <ChevronRight className="w-3 h-3" />} examples
        </button>
      </div>

      {open && (
        <ul className="pl-6 space-y-0.5 text-[11px] text-slate-400">
          {scope.samples.map((s, i) => (
            <li key={i}>
              {s.title} <span className="text-slate-600">({s.resource ?? '—'})</span>
            </li>
          ))}
          {scope.findings_count > scope.samples.length && (
            <li className="text-slate-600">…and {scope.findings_count - scope.samples.length} more (see Drift Findings tab)</li>
          )}
        </ul>
      )}

      {draft.selected && (
        <div className="pl-6 space-y-2">
          <textarea
            aria-label={`Rationale for ${scope.scope_key}`}
            value={draft.rationale}
            onChange={(e) => onChange({ ...draft, rationale: e.target.value })}
            rows={2}
            disabled={disabled}
            placeholder={kind === 'accept' ? 'Why is this drift acceptable for now? (ticket, owner, plan)' : 'Which limitation causes this, and how is the risk mitigated?'}
            className={`w-full bg-slate-900 border rounded-md px-2.5 py-1.5 text-xs text-slate-200 ${missingRationale ? 'border-rose-500/60' : 'border-slate-700'}`}
          />
          <div className="flex flex-wrap items-center gap-3 text-[11px] text-slate-400">
            {kind === 'ack' && (
              <label className="flex items-center gap-1.5">
                Limitation
                <select
                  aria-label={`Limitation category for ${scope.scope_key}`}
                  value={draft.category}
                  disabled={disabled}
                  onChange={(e) => onChange({ ...draft, category: e.target.value })}
                  className="bg-slate-900 border border-slate-700 rounded-md px-2 py-1 text-xs text-slate-200"
                >
                  {(scope.allowed_limitation_categories ?? []).map((c) => (
                    <option key={c} value={c}>
                      {c}
                    </option>
                  ))}
                </select>
              </label>
            )}
            <label className="flex items-center gap-1.5">
              Expires in
              <select
                aria-label={`Expiry for ${scope.scope_key}`}
                value={draft.days}
                disabled={disabled}
                onChange={(e) => onChange({ ...draft, days: Number(e.target.value) })}
                className="bg-slate-900 border border-slate-700 rounded-md px-2 py-1 text-xs text-slate-200"
              >
                {EXPIRY_OPTIONS_DAYS.map((d) => (
                  <option key={d} value={d}>
                    {d} days
                  </option>
                ))}
              </select>
            </label>
          </div>
        </div>
      )}
    </div>
  );
};

export interface DriftReviewPanelProps {
  workspaceId: string;
  canMutate: boolean;
  onCaptured: (candidate: CandidateBaseline) => Promise<void> | void;
}

/**
 * Review the drift scopes that block promotion and capture a candidate whose acceptance
 * records / acknowledgments are built by the server from the operator's decisions.
 */
export const DriftReviewPanel: React.FC<DriftReviewPanelProps> = ({ workspaceId, canMutate, onCaptured }) => {
  const [plan, setPlan] = useState<ReviewPlan | null>(null);
  const [drafts, setDrafts] = useState<Record<string, Draft>>({});
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState<'load' | 'capture' | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = async () => {
    setBusy('load');
    setError(null);
    try {
      const p = await governanceApi.reviewPlan(workspaceId);
      setPlan(p);
      const d: Record<string, Draft> = {};
      for (const s of p.acceptance_scopes) d[`acc:${s.scope_key}`] = emptyDraft(s);
      for (const s of p.acknowledgment_scopes) d[`ack:${s.scope_key}`] = emptyDraft(s);
      setDrafts(d);
    } catch (err) {
      setError(describeApiError(err));
    } finally {
      setBusy(null);
    }
  };

  if (!plan) {
    return (
      <div className="space-y-2">
        <button
          onClick={load}
          disabled={!!busy}
          className="px-3 py-1.5 rounded-lg text-xs font-semibold bg-slate-700 hover:bg-slate-600 text-slate-100 disabled:opacity-40"
        >
          {busy === 'load' ? 'Auditing live drift…' : 'Review drift before capture'}
        </button>
        {error && <div className="text-[11px] text-rose-300">{error}</div>}
      </div>
    );
  }

  const accScopes = plan.acceptance_scopes;
  const ackScopes = plan.acknowledgment_scopes;
  const draftOf = (prefix: string, s: ReviewScope) => drafts[`${prefix}:${s.scope_key}`];
  const setDraft = (prefix: string, s: ReviewScope) => (d: Draft) => setDrafts((cur) => ({ ...cur, [`${prefix}:${s.scope_key}`]: d }));
  const selectedAcc = accScopes.filter((s) => draftOf('acc', s)?.selected);
  const selectedAck = ackScopes.filter((s) => draftOf('ack', s)?.selected);
  const missingRationale = [...selectedAcc.map((s) => draftOf('acc', s)), ...selectedAck.map((s) => draftOf('ack', s))].some(
    (d) => !d.rationale.trim(),
  );
  const unreviewed = accScopes.length - selectedAcc.length + (ackScopes.length - selectedAck.length);

  const capture = async () => {
    setBusy('capture');
    setError(null);
    try {
      const acceptances: AcceptanceDecision[] = selectedAcc.map((s) => {
        const d = draftOf('acc', s);
        return { ...pinScope(s), rationale: d.rationale.trim(), expires_at: expiryFromNow(d.days) };
      });
      const acknowledgments: AcknowledgmentDecision[] = selectedAck.map((s) => {
        const d = draftOf('ack', s);
        return {
          ...pinScope(s),
          limitation_category: d.category,
          rationale: d.rationale.trim(),
          expires_at: expiryFromNow(d.days),
        };
      });
      const cand = await governanceApi.createReviewedCandidate(workspaceId, { note: note.trim(), acceptances, acknowledgments });
      setPlan(null);
      setNote('');
      await onCaptured(cand);
    } catch (err) {
      setError(describeApiError(err));
    } finally {
      setBusy(null);
    }
  };

  const disabled = !!busy;

  return (
    <div className="space-y-4" data-testid="drift-review">
      {plan.hard_blockers.length > 0 && (
        <div className="p-3 rounded-lg border border-rose-500/40 bg-rose-500/10 text-xs text-rose-200 space-y-1">
          <div className="font-semibold flex items-center gap-1.5">
            <AlertOctagon className="w-4 h-4" /> These cannot be accepted; promotion stays blocked until they are fixed
          </div>
          <ul className="list-disc pl-5">
            {plan.hard_blockers.map((b) => (
              <li key={b}>{b}</li>
            ))}
          </ul>
        </div>
      )}

      {accScopes.length === 0 && ackScopes.length === 0 && (
        <div className="text-[11px] text-emerald-300">No drift needs a decision. A plain candidate can pass gating.</div>
      )}

      {accScopes.length > 0 && (
        <div className="space-y-2">
          <div className="text-[11px] font-semibold text-slate-300">
            Confirmed HIGH drift: accept each scope you are knowingly leaving unfixed
          </div>
          {accScopes.map((s) => (
            <ScopeCard key={s.scope_key} scope={s} kind="accept" draft={draftOf('acc', s)} onChange={setDraft('acc', s)} disabled={disabled} />
          ))}
        </div>
      )}

      {ackScopes.length > 0 && (
        <div className="space-y-2">
          <div className="text-[11px] font-semibold text-slate-300">
            Unverified findings: acknowledge the analyzer limitation behind each scope
          </div>
          {ackScopes.map((s) => (
            <ScopeCard key={s.scope_key} scope={s} kind="ack" draft={draftOf('ack', s)} onChange={setDraft('ack', s)} disabled={disabled} />
          ))}
        </div>
      )}

      {unreviewed > 0 && (
        <div className="text-[11px] text-amber-300">
          {unreviewed} scope{unreviewed === 1 ? '' : 's'} left undecided; the candidate will not pass gating until every scope is covered.
        </div>
      )}
      {error && (
        <div className="text-[11px] text-rose-300" role="alert">
          {error}
        </div>
      )}

      <div className="flex gap-2">
        <input
          value={note}
          onChange={(e) => setNote(e.target.value)}
          placeholder="Candidate note (optional)"
          className="flex-1 bg-slate-900 border border-slate-700 rounded-md px-2.5 py-1.5 text-xs text-slate-200"
        />
        <button
          onClick={capture}
          disabled={!canMutate || disabled || missingRationale}
          className="px-3 py-1.5 rounded-lg text-xs font-semibold bg-blue-600 hover:bg-blue-500 text-white disabled:opacity-40 disabled:cursor-not-allowed"
        >
          {busy === 'capture'
            ? 'Capturing…'
            : `Capture reviewed candidate (${selectedAcc.length} accepted, ${selectedAck.length} acknowledged)`}
        </button>
        <button onClick={() => setPlan(null)} disabled={disabled} className="px-3 py-1.5 rounded-lg text-xs bg-slate-800 text-slate-300">
          Cancel
        </button>
      </div>
    </div>
  );
};
