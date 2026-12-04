import React, { useEffect, useState } from 'react';
import { AlertOctagon, Check, Copy } from 'lucide-react';
import { describeApiError } from '../../lib/api';
import {
  governanceApi,
  type DriftDispatch,
  type DriftTask,
  type DriftTaskList,
} from '../../lib/governance';

const KIND_LABEL: Record<NonNullable<DriftTask['kind']>, string> = {
  ACCEPT: 'Confirmed HIGH',
  ACKNOWLEDGE: 'Unverified',
  DOC_FIX: 'Doc fix (agent docs)',
};

const STATUS_STYLE: Record<DriftTask['status'], string> = {
  OPEN: 'border-slate-700 bg-slate-900/40',
  CLAIMED: 'border-blue-500/40 bg-blue-950/20',
  RESOLVED: 'border-emerald-500/40 bg-emerald-950/20',
};

const POLL_MS = 3000;

export interface DriftTaskPanelProps {
  workspaceId: string;
  tasks: DriftTaskList;
  dispatches: DriftDispatch[];
  canMutate: boolean;
  onRequestAuth: () => void;
  onChanged: () => Promise<void> | void;
}

const RunStatus: React.FC<{ run: DriftDispatch; workspaceId: string }> = ({ run, workspaceId }) => {
  const [log, setLog] = useState<string | null>(null);
  const showLog = async () => {
    const full = await governanceApi.driftDispatch(workspaceId, run.id);
    setLog(full.log_tail ?? '');
  };
  const text =
    run.status === 'RUNNING'
      ? `Agent is running on branch ${run.branch}…`
      : run.status === 'SUCCEEDED'
        ? `Finished. Review the changes on branch ${run.branch} in ${run.worktree_path}. Nothing was pushed.`
        : `Failed: ${run.error ?? 'unknown error'}`;
  const tone = run.status === 'FAILED' ? 'text-rose-300' : run.status === 'SUCCEEDED' ? 'text-emerald-300' : 'text-blue-300';
  return (
    <div className="space-y-1" data-testid={`run-${run.id}`}>
      <div className={`text-[11px] ${tone}`} role="status">
        {text}
      </div>
      <button onClick={() => void showLog()} className="text-[11px] text-slate-400 hover:text-slate-200">
        Show agent log
      </button>
      {log !== null && (
        <pre className="whitespace-pre-wrap text-[11px] text-slate-300 bg-slate-950/70 border border-slate-800 rounded-md p-2.5 max-h-60 overflow-auto">
          {log || '(no output yet)'}
        </pre>
      )}
    </div>
  );
};

const SendToAgent: React.FC<{
  task: DriftTask;
  workspaceId: string;
  onStarted: (run: DriftDispatch) => void;
  onCancel: () => void;
}> = ({ task, workspaceId, onStarted, onCancel }) => {
  const [repo, setRepo] = useState(task.resources[0] ?? '');
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const start = async () => {
    setBusy(true);
    setError(null);
    try {
      onStarted(await governanceApi.dispatchDriftTask(workspaceId, task.scope_key, repo));
    } catch (err) {
      setError(describeApiError(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="p-3 rounded-md border border-slate-700 bg-slate-950/60 space-y-2">
      <label className="flex items-center gap-2 text-[11px] text-slate-300">
        Repo
        <select
          aria-label="Repo for agent run"
          value={repo}
          onChange={(e) => setRepo(e.target.value)}
          disabled={busy}
          className="bg-slate-900 border border-slate-700 rounded-md px-2 py-1 text-xs text-slate-200"
        >
          {task.resources.map((r) => (
            <option key={r} value={r}>
              {r}
            </option>
          ))}
        </select>
      </label>
      <label className="flex items-start gap-2 text-[11px] text-slate-400">
        <input type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} className="mt-0.5" />
        <span>
          The agent edits files on a new branch in a separate worktree of {repo}. Nothing is committed, pushed, or merged,
          and your checkout is not touched. You review the changes yourself.
        </span>
      </label>
      {error && (
        <div className="text-[11px] text-rose-300" role="alert">
          {error}
        </div>
      )}
      <div className="flex gap-2">
        <button
          onClick={() => void start()}
          disabled={!confirmed || busy || !repo}
          className="px-2.5 py-1 rounded-md text-[11px] font-semibold bg-blue-600 hover:bg-blue-500 text-white disabled:opacity-40"
        >
          {busy ? 'Starting…' : 'Start agent run'}
        </button>
        <button onClick={onCancel} disabled={busy} className="px-2.5 py-1 rounded-md text-[11px] bg-slate-800 text-slate-300">
          Cancel
        </button>
      </div>
    </div>
  );
};

const TaskCard: React.FC<{
  task: DriftTask;
  workspaceId: string;
  latestRun: DriftDispatch | undefined;
  canMutate: boolean;
  busy: boolean;
  copied: boolean;
  onClaim: () => void;
  onRelease: () => void;
  onCopy: () => void;
  onRunStarted: (run: DriftDispatch) => void;
  /** Nested under a root cause: fixed by fixing that root, so no claim or agent run here. */
  nested?: boolean;
}> = ({ task, workspaceId, latestRun, canMutate, busy, copied, onClaim, onRelease, onCopy, onRunStarted, nested = false }) => {
  const [open, setOpen] = useState(false);
  const [sending, setSending] = useState(false);
  const running = latestRun?.status === 'RUNNING';
  return (
    <div className={`rounded-lg border p-3 space-y-2 ${STATUS_STYLE[task.status]}`} data-testid={`task-${task.scope_key}`}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="text-xs text-slate-200 space-y-0.5">
          <div className="font-mono font-semibold">{task.scope_key}</div>
          <div className="text-[11px] text-slate-400">
            {task.kind ? KIND_LABEL[task.kind] : 'No longer in the audit'} · {task.findings_count} finding
            {task.findings_count === 1 ? '' : 's'} · {task.resources.length} resource{task.resources.length === 1 ? '' : 's'}
          </div>
          {task.derived && (
            <div className="text-[11px] text-amber-300">Derived: likely resolves when the database problems it depends on are fixed</div>
          )}
          {task.related.length > 0 && (
            <div className="text-[11px] text-slate-400">Related: {task.related.join(', ')}</div>
          )}
          {task.status === 'CLAIMED' && <div className="text-[11px] text-blue-300">Claimed by {task.claimed_by}</div>}
          {task.status === 'RESOLVED' && (
            <div className="text-[11px] text-emerald-300">
              Gone from the latest audit (claimed by {task.claimed_by}). Release to clear it.
            </div>
          )}
        </div>
        <div className="flex flex-wrap gap-2">
          {task.prompt && (
            <button
              onClick={onCopy}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md text-[11px] bg-slate-800 hover:bg-slate-700 text-slate-200"
            >
              {copied ? <Check className="w-3 h-3" /> : <Copy className="w-3 h-3" />} {copied ? 'Copied' : 'Copy prompt'}
            </button>
          )}
          {task.status === 'CLAIMED' && !nested && (
            <button
              onClick={() => setSending(true)}
              disabled={!canMutate || busy || running || sending}
              className="px-2.5 py-1 rounded-md text-[11px] font-semibold bg-emerald-700 hover:bg-emerald-600 text-white disabled:opacity-40"
            >
              {running ? 'Agent running…' : 'Send to agent'}
            </button>
          )}
          {task.status === 'OPEN' && !nested && (
            <button
              onClick={onClaim}
              disabled={!canMutate || busy}
              className="px-2.5 py-1 rounded-md text-[11px] font-semibold bg-blue-600 hover:bg-blue-500 text-white disabled:opacity-40"
            >
              Claim
            </button>
          )}
          {(task.status === 'CLAIMED' || task.status === 'RESOLVED') && !nested && (
            <button
              onClick={onRelease}
              disabled={!canMutate || busy || running}
              className="px-2.5 py-1 rounded-md text-[11px] bg-slate-800 hover:bg-slate-700 text-slate-300 disabled:opacity-40"
            >
              Release
            </button>
          )}
        </div>
      </div>

      {sending && (
        <SendToAgent
          task={task}
          workspaceId={workspaceId}
          onStarted={(run) => {
            setSending(false);
            onRunStarted(run);
          }}
          onCancel={() => setSending(false)}
        />
      )}
      {latestRun && <RunStatus run={latestRun} workspaceId={workspaceId} />}

      <button onClick={() => setOpen(!open)} className="text-[11px] text-slate-400 hover:text-slate-200">
        {open ? 'Hide details' : 'Show details'}
      </button>
      {open && (
        <div className="space-y-2">
          {task.resources.length > 0 && <div className="text-[11px] text-slate-400">Resources: {task.resources.join(', ')}</div>}
          <ul className="pl-4 list-disc space-y-0.5 text-[11px] text-slate-400">
            {task.samples.map((s, i) => (
              <li key={i}>
                {s.title} <span className="text-slate-600">({s.resource ?? '—'})</span>
              </li>
            ))}
          </ul>
          {task.prompt && (
            <pre className="whitespace-pre-wrap text-[11px] text-slate-300 bg-slate-950/70 border border-slate-800 rounded-md p-2.5 max-h-72 overflow-auto">
              {task.prompt}
            </pre>
          )}
        </div>
      )}
    </div>
  );
};

/** Work list for drift scopes: claim one, copy its prompt, or send it to a local agent. */
export const DriftTaskPanel: React.FC<DriftTaskPanelProps> = ({
  workspaceId,
  tasks,
  dispatches,
  canMutate,
  onRequestAuth,
  onChanged,
}) => {
  const [runs, setRuns] = useState<DriftDispatch[]>(dispatches);
  const [busyKey, setBusyKey] = useState<string | null>(null);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => setRuns(dispatches), [dispatches]);

  // While an agent is running, poll only the run list (a full audit is too slow for this).
  const anyRunning = runs.some((r) => r.status === 'RUNNING');
  useEffect(() => {
    if (!anyRunning) return undefined;
    const timer = setInterval(() => {
      governanceApi
        .driftDispatches(workspaceId)
        .then((res) => setRuns(res.dispatches))
        .catch(() => undefined);
    }, POLL_MS);
    return () => clearInterval(timer);
  }, [anyRunning, workspaceId]);

  const act = async (scopeKey: string, fn: () => Promise<unknown>) => {
    setBusyKey(scopeKey);
    setError(null);
    try {
      await fn();
      await onChanged();
    } catch (err) {
      setError(describeApiError(err));
    } finally {
      setBusyKey(null);
    }
  };

  const copy = async (task: DriftTask) => {
    if (!task.prompt) return;
    await navigator.clipboard.writeText(task.prompt);
    setCopiedKey(task.scope_key);
    setTimeout(() => setCopiedKey((k) => (k === task.scope_key ? null : k)), 2000);
  };

  const groups: { status: DriftTask['status']; title: string }[] = [
    { status: 'CLAIMED', title: 'In progress' },
    { status: 'OPEN', title: 'Open' },
    { status: 'RESOLVED', title: 'Resolved in the latest audit' },
  ];

  return (
    <div className="space-y-4" data-testid="drift-tasks">
      {!canMutate && (
        <div className="p-3 rounded-lg border border-amber-500/30 bg-amber-500/10 text-[11px] text-amber-200 flex items-center justify-between gap-3">
          <span>Claiming and sending to an agent need the operator key. Copying prompts works without it.</span>
          <button onClick={onRequestAuth} className="px-2.5 py-1 rounded-md bg-slate-800 text-slate-200 text-[11px]">
            Enter key
          </button>
        </div>
      )}

      {tasks.hard_blockers.length > 0 && (
        <div className="p-3 rounded-lg border border-rose-500/40 bg-rose-500/10 text-xs text-rose-200 space-y-1">
          <div className="font-semibold flex items-center gap-1.5">
            <AlertOctagon className="w-4 h-4" /> These must be fixed before any baseline can pass
          </div>
          <ul className="list-disc pl-5">
            {tasks.hard_blockers.map((b) => (
              <li key={b}>{b}</li>
            ))}
          </ul>
        </div>
      )}

      {tasks.tasks.length === 0 && <div className="text-[11px] text-emerald-300">No drift to work on in this workspace.</div>}

      {error && (
        <div className="text-[11px] text-rose-300" role="alert">
          {error}
        </div>
      )}

      {groups.map(({ status, title }) => {
        // A derived task that sits under a parent in this list is rendered inside the parent's card.
        const liveKeys = new Set(tasks.tasks.map((t) => t.scope_key));
        const items = tasks.tasks.filter((t) => t.status === status && !(t.parent && liveKeys.has(t.parent)));
        if (items.length === 0) return null;
        return (
          <section key={status} className="space-y-2">
            <h3 className="text-[11px] font-semibold text-slate-300">
              {title} ({items.length})
            </h3>
            {items.map((t) => {
              const children = tasks.tasks.filter((c) => c.parent === t.scope_key);
              const card = (task: DriftTask, nested = false) => (
                <TaskCard
                  key={task.scope_key}
                  task={task}
                  workspaceId={workspaceId}
                  latestRun={runs.find((r) => r.scope_key === task.scope_key)}
                  canMutate={canMutate}
                  busy={busyKey === task.scope_key}
                  copied={copiedKey === task.scope_key}
                  onCopy={() => void copy(task)}
                  onClaim={() => void act(task.scope_key, () => governanceApi.claimDriftTask(workspaceId, task.scope_key))}
                  onRelease={() => void act(task.scope_key, () => governanceApi.releaseDriftTask(workspaceId, task.scope_key))}
                  onRunStarted={(run) => setRuns((cur) => [run, ...cur])}
                  nested={nested}
                />
              );
              return (
                <div key={t.scope_key} className="space-y-2">
                  {card(t)}
                  {children.length > 0 && (
                    <div className="pl-6 space-y-2 border-l border-slate-800 ml-3" data-testid={`children-of-${t.scope_key}`}>
                      <div className="text-[11px] text-slate-500">
                        Caused by the problem above. Fix that first; if this still shows up in the next audit, it becomes a normal task.
                      </div>
                      {children.map((c) => card(c, true))}
                    </div>
                  )}
                </div>
              );
            })}
          </section>
        );
      })}
    </div>
  );
};
