import React, { useCallback, useEffect, useState } from 'react';
import { RefreshCw, ShieldCheck } from 'lucide-react';
import { describeApiError } from '../lib/api';
import {
  governanceApi,
  type ActiveBaseline,
  type BaselineHistory,
  type HarnessMapping,
  type DriftDispatch,
  type DocCheckResult,
  type DriftTaskList,
  type UnifiedDrift,
} from '../lib/governance';
import { BaselineLifecyclePanel } from '../components/governance/BaselineLifecyclePanel';
import { DriftFindingsPanel } from '../components/governance/DriftFindingsPanel';
import { DriftTaskPanel } from '../components/governance/DriftTaskPanel';
import { DocCheckPanel } from '../components/governance/DocCheckPanel';
import { HarnessMappingPanel } from '../components/governance/HarnessMappingPanel';
import type { ShowToast, WorkspaceItem } from '../shell/types';

type Tab = 'BASELINE' | 'MAPPING' | 'DRIFT' | 'TASKS' | 'DOCS';

const TABS: { id: Tab; label: string }[] = [
  { id: 'BASELINE', label: 'Baseline Lifecycle' },
  { id: 'MAPPING', label: 'Harness Mapping' },
  { id: 'DRIFT', label: 'Drift Findings' },
  { id: 'TASKS', label: 'Drift Tasks' },
  { id: 'DOCS', label: 'Doc Check' },
];

/** Loads one resource on demand; `reload` re-fetches, a workspace change resets it. */
function useLoader<T>(workspaceId: string | null, enabled: boolean, fetcher: (id: string) => Promise<T>) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const reload = useCallback(async () => {
    if (!workspaceId) return;
    setLoading(true);
    setError(null);
    try {
      setData(await fetcher(workspaceId));
    } catch (err) {
      setError(describeApiError(err));
    } finally {
      setLoading(false);
    }
  }, [workspaceId, fetcher]);

  useEffect(() => {
    setData(null);
    setError(null);
  }, [workspaceId]);

  useEffect(() => {
    if (enabled && data === null && error === null && !loading) void reload();
  }, [enabled, data, error, loading, reload]);

  return { data, error, loading, reload };
}

const fetchBaseline = async (id: string): Promise<{ active: ActiveBaseline; history: BaselineHistory }> => {
  const [active, history] = await Promise.all([governanceApi.active(id), governanceApi.history(id)]);
  return { active, history };
};

const fetchTasks = async (id: string): Promise<{ tasks: DriftTaskList; dispatches: DriftDispatch[] }> => {
  const [tasks, runs] = await Promise.all([governanceApi.driftTasks(id), governanceApi.driftDispatches(id)]);
  return { tasks, dispatches: runs.dispatches };
};

export interface GovernanceViewProps {
  workspaceId: string | null;
  workspaces: WorkspaceItem[];
  onSelectWorkspace: (id: string) => void;
  hasOperatorToken: boolean;
  onRequestAuth: () => void;
  showToast: ShowToast;
}

/** Domain G: harness mapping, unified drift and the baseline lifecycle (ADR-059 / ADR-060). */
export const GovernanceView: React.FC<GovernanceViewProps> = ({
  workspaceId,
  workspaces,
  onSelectWorkspace,
  hasOperatorToken,
  onRequestAuth,
  showToast,
}) => {
  const [tab, setTab] = useState<Tab>('BASELINE');
  const baseline = useLoader(workspaceId, tab === 'BASELINE', fetchBaseline);
  const mapping = useLoader<HarnessMapping>(workspaceId, tab === 'MAPPING', governanceApi.mapping);
  const drift = useLoader<UnifiedDrift>(workspaceId, tab === 'DRIFT', governanceApi.unifiedDrift);
  const tasks = useLoader<{ tasks: DriftTaskList; dispatches: DriftDispatch[] }>(workspaceId, tab === 'TASKS', fetchTasks);
  const docs = useLoader<DocCheckResult>(workspaceId, tab === 'DOCS', governanceApi.docCheck);
  const current =
    tab === 'BASELINE' ? baseline : tab === 'MAPPING' ? mapping : tab === 'DRIFT' ? drift : tab === 'TASKS' ? tasks : docs;

  if (!workspaceId) {
    return (
      <div className="space-y-4">
        <h1 className="text-xl font-bold text-slate-100">Harness &amp; Baseline Governance</h1>
        <div className="p-5 rounded-xl border border-slate-800 bg-slate-900/60 text-sm text-slate-300 space-y-3">
          <div>Baselines are kept per workspace. Pick one to continue:</div>
          <div className="flex flex-wrap gap-2">
            {workspaces.map((w) => (
              <button
                key={w.id}
                onClick={() => onSelectWorkspace(w.id)}
                className="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs text-slate-200"
              >
                {w.name}
              </button>
            ))}
            {!workspaces.length && <span className="text-xs text-slate-500">No workspaces yet.</span>}
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-slate-100 flex items-center gap-2">
            <ShieldCheck className="w-5 h-5 text-emerald-400" /> Harness &amp; Baseline Governance
          </h1>
          <p className="text-xs text-slate-400 mt-1">
            Approved harness baselines, live consumer mapping and cross-domain drift (ADR-059, ADR-060).
          </p>
        </div>
        <button
          onClick={() => void current.reload()}
          disabled={current.loading}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs text-slate-200 disabled:opacity-50"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${current.loading ? 'animate-spin' : ''}`} /> Refresh
        </button>
      </div>

      <div className="flex gap-1.5 border-b border-slate-800 pb-3" role="tablist">
        {TABS.map((t) => (
          <button
            key={t.id}
            role="tab"
            aria-selected={tab === t.id}
            onClick={() => setTab(t.id)}
            className={`px-3 py-1.5 rounded-lg text-xs font-medium transition ${
              tab === t.id ? 'bg-blue-600 text-white' : 'bg-slate-900 text-slate-400 hover:text-slate-200 border border-slate-800'
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {current.error && (
        <div className="p-3 rounded-xl border border-rose-500/30 bg-rose-500/10 text-xs text-rose-200" role="alert">
          {current.error}
        </div>
      )}
      {current.loading && !current.data && (
        <div className="text-xs text-slate-400">
          {tab === 'DRIFT' ? 'Running the unified drift audit (this can take a while)…' : 'Loading…'}
        </div>
      )}

      {tab === 'BASELINE' && baseline.data && (
        <BaselineLifecyclePanel
          workspaceId={workspaceId}
          active={baseline.data.active}
          history={baseline.data.history}
          hasOperatorToken={hasOperatorToken}
          onRequestAuth={onRequestAuth}
          onChanged={baseline.reload}
          showToast={showToast}
        />
      )}
      {tab === 'MAPPING' && mapping.data && <HarnessMappingPanel workspaceId={workspaceId} mapping={mapping.data} />}
      {tab === 'DRIFT' && drift.data && <DriftFindingsPanel drift={drift.data} />}
      {tab === 'DOCS' && docs.data && <DocCheckPanel result={docs.data} />}
      {tab === 'TASKS' && tasks.data && (
        <DriftTaskPanel
          workspaceId={workspaceId}
          tasks={tasks.data.tasks}
          dispatches={tasks.data.dispatches}
          canMutate={hasOperatorToken}
          onRequestAuth={onRequestAuth}
          onChanged={tasks.reload}
        />
      )}
    </div>
  );
};
