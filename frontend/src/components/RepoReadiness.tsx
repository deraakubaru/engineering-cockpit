import React, { useEffect, useState } from 'react';
import { RefreshCw } from 'lucide-react';
import { describeApiError } from '../lib/api';
import { repoApi, type RepoReadiness as Readiness } from '../lib/repos';

/** Is the base branch behind its remote, and do the harness docs look out of date? Read-only. */
export const RepoReadinessPanel: React.FC<{
  resourceId: string;
  branches: string[];
  compact?: boolean;
  hasOperatorToken?: boolean;
}> = ({ resourceId, branches, compact = false, hasOperatorToken = false }) => {
  const [data, setData] = useState<Readiness | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = async (fetch: boolean) => {
    setBusy(true);
    setError(null);
    try {
      setData(await repoApi.readiness(resourceId, fetch));
    } catch (err) {
      setError(describeApiError(err));
    } finally {
      setBusy(false);
    }
  };

  // Cards load without contacting the remote; the detail page fetches when it opens.
  useEffect(() => {
    void load(!compact);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [resourceId]);

  const setBase = async (branch: string) => {
    setError(null);
    try {
      await repoApi.setBaseBranch(resourceId, branch);
      await load(!compact);
    } catch (err) {
      setError(describeApiError(err));
    }
  };

  if (error && !data) return <div className="text-[11px] text-rose-300">{error}</div>;
  if (!data || !data.base_vs_remote || !data.docs) return <div className="text-[11px] text-slate-500">Checking readiness…</div>;

  const behind = data.base_vs_remote.behind ?? null;
  const syncLabel =
    data.base_branch === null
      ? 'no base branch found'
      : behind === null
        ? `${data.base_branch}: no remote branch to compare`
        : behind > 0
          ? `${data.base_branch} is ${behind} commit${behind === 1 ? '' : 's'} behind`
          : `${data.base_branch} is up to date`;
  const syncTone = behind && behind > 0 ? 'text-amber-300' : 'text-emerald-300';
  const docsLabel = data.docs.possibly_stale
    ? 'Docs may be out of date (code changed after them)'
    : data.docs.findings > 0
      ? `${data.docs.findings} doc mismatch${data.docs.findings === 1 ? '' : 'es'}`
      : 'Docs look current';
  const docsTone = data.docs.possibly_stale || data.docs.findings > 0 ? 'text-amber-300' : 'text-emerald-300';

  if (compact) {
    return (
      <div className="flex flex-wrap gap-x-3 gap-y-1 text-[11px]" data-testid="readiness-compact">
        <span className={syncTone}>{syncLabel}</span>
        <span className={docsTone}>{docsLabel}</span>
      </div>
    );
  }

  return (
    <section className="rounded-xl border border-slate-800 bg-slate-900/50 p-5 space-y-4" data-testid="readiness">
      <div className="flex items-center justify-between gap-3">
        <h2 className="text-sm font-semibold text-slate-200">Readiness</h2>
        <button
          onClick={() => void load(true)}
          disabled={busy}
          className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md text-[11px] bg-slate-800 hover:bg-slate-700 text-slate-200 disabled:opacity-40"
        >
          <RefreshCw className={`w-3 h-3 ${busy ? 'animate-spin' : ''}`} /> Refresh from remote
        </button>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
        <div className="rounded-lg border border-slate-800 p-3 space-y-2">
          <div className="text-[11px] text-slate-400">Base branch</div>
          <select
            aria-label="Base branch"
            value={data.base_branch ?? ''}
            onChange={(e) => void setBase(e.target.value)}
            disabled={!hasOperatorToken}
            className="w-full bg-slate-900 border border-slate-700 rounded-md px-2 py-1 text-xs text-slate-200 disabled:opacity-50"
          >
            {data.base_branch === null && <option value="">Not set</option>}
            {branches.map((b) => (
              <option key={b} value={b}>
                {b}
              </option>
            ))}
          </select>
          <div className={syncTone}>{syncLabel}</div>
          {data.fetch.ok === false && <div className="text-[11px] text-rose-300">Could not reach remote: {data.fetch.error}</div>}
          {data.fetch.skipped && <div className="text-[11px] text-slate-500">Not checked against remote yet. Press Refresh.</div>}
        </div>

        <div className="rounded-lg border border-slate-800 p-3 space-y-2">
          <div className="text-[11px] text-slate-400">Harness docs</div>
          <div className={docsTone}>{docsLabel}</div>
          <div className="text-[11px] text-slate-500">Checked: {data.docs.docs_checked.join(', ') || 'no agent docs found'}</div>
          <div className="text-[11px] text-slate-500">
            Docs changed: {data.docs.docs_last_changed ? new Date(data.docs.docs_last_changed).toLocaleDateString() : 'never'} ·
            Code changed: {data.docs.code_last_changed ? new Date(data.docs.code_last_changed).toLocaleDateString() : 'never'}
          </div>
        </div>
      </div>

      {error && <div className="text-[11px] text-rose-300">{error}</div>}
    </section>
  );
};
