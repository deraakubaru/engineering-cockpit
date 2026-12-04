import React, { useState } from 'react';
import { AlertOctagon, Check, Copy } from 'lucide-react';
import { describeApiError } from '../../lib/api';
import { governanceApi, type DriftTask, type DriftTaskList } from '../../lib/governance';

const KIND_LABEL: Record<NonNullable<DriftTask['kind']>, string> = {
  ACCEPT: 'Confirmed HIGH',
  ACKNOWLEDGE: 'Unverified',
};

const STATUS_STYLE: Record<DriftTask['status'], string> = {
  OPEN: 'border-slate-700 bg-slate-900/40',
  CLAIMED: 'border-blue-500/40 bg-blue-950/20',
  RESOLVED: 'border-emerald-500/40 bg-emerald-950/20',
};

export interface DriftTaskPanelProps {
  workspaceId: string;
  tasks: DriftTaskList;
  canMutate: boolean;
  onRequestAuth: () => void;
  onChanged: () => Promise<void> | void;
}

const TaskCard: React.FC<{
  task: DriftTask;
  canMutate: boolean;
  busy: boolean;
  onClaim: () => void;
  onRelease: () => void;
  onCopy: () => void;
  copied: boolean;
}> = ({ task, canMutate, busy, onClaim, onRelease, onCopy, copied }) => {
  const [open, setOpen] = useState(false);
  return (
    <div className={`rounded-lg border p-3 space-y-2 ${STATUS_STYLE[task.status]}`} data-testid={`task-${task.scope_key}`}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="text-xs text-slate-200 space-y-0.5">
          <div className="font-mono font-semibold">{task.scope_key}</div>
          <div className="text-[11px] text-slate-400">
            {task.kind ? KIND_LABEL[task.kind] : 'No longer in the audit'} · {task.findings_count} finding
            {task.findings_count === 1 ? '' : 's'} · {task.resources.length} resource{task.resources.length === 1 ? '' : 's'}
          </div>
          {task.status === 'CLAIMED' && (
            <div className="text-[11px] text-blue-300">Claimed by {task.claimed_by}</div>
          )}
          {task.status === 'RESOLVED' && (
            <div className="text-[11px] text-emerald-300">
              Gone from the latest audit (claimed by {task.claimed_by}). Release to clear it.
            </div>
          )}
        </div>
        <div className="flex gap-2">
          {task.prompt && (
            <button
              onClick={onCopy}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md text-[11px] bg-slate-800 hover:bg-slate-700 text-slate-200"
            >
              {copied ? <Check className="w-3 h-3" /> : <Copy className="w-3 h-3" />} {copied ? 'Copied' : 'Copy prompt'}
            </button>
          )}
          {task.status === 'OPEN' && (
            <button
              onClick={onClaim}
              disabled={!canMutate || busy}
              className="px-2.5 py-1 rounded-md text-[11px] font-semibold bg-blue-600 hover:bg-blue-500 text-white disabled:opacity-40"
            >
              Claim
            </button>
          )}
          {(task.status === 'CLAIMED' || task.status === 'RESOLVED') && (
            <button
              onClick={onRelease}
              disabled={!canMutate || busy}
              className="px-2.5 py-1 rounded-md text-[11px] bg-slate-800 hover:bg-slate-700 text-slate-300 disabled:opacity-40"
            >
              Release
            </button>
          )}
        </div>
      </div>

      <button onClick={() => setOpen(!open)} className="text-[11px] text-slate-400 hover:text-slate-200">
        {open ? 'Hide details' : 'Show details'}
      </button>
      {open && (
        <div className="space-y-2">
          {task.resources.length > 0 && (
            <div className="text-[11px] text-slate-400">Resources: {task.resources.join(', ')}</div>
          )}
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

/** Work list for drift scopes: claim one, copy its agent prompt, release it when you stop. */
export const DriftTaskPanel: React.FC<DriftTaskPanelProps> = ({ workspaceId, tasks, canMutate, onRequestAuth, onChanged }) => {
  const [busyKey, setBusyKey] = useState<string | null>(null);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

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
          <span>Claiming needs the operator key. Copying prompts works without it.</span>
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

      {tasks.tasks.length === 0 && (
        <div className="text-[11px] text-emerald-300">No drift to work on in this workspace.</div>
      )}

      {error && (
        <div className="text-[11px] text-rose-300" role="alert">
          {error}
        </div>
      )}

      {groups.map(({ status, title }) => {
        const items = tasks.tasks.filter((t) => t.status === status);
        if (items.length === 0) return null;
        return (
          <section key={status} className="space-y-2">
            <h3 className="text-[11px] font-semibold text-slate-300">
              {title} ({items.length})
            </h3>
            {items.map((t) => (
              <TaskCard
                key={t.scope_key}
                task={t}
                canMutate={canMutate}
                busy={busyKey === t.scope_key}
                copied={copiedKey === t.scope_key}
                onCopy={() => void copy(t)}
                onClaim={() => void act(t.scope_key, () => governanceApi.claimDriftTask(workspaceId, t.scope_key))}
                onRelease={() => void act(t.scope_key, () => governanceApi.releaseDriftTask(workspaceId, t.scope_key))}
              />
            ))}
          </section>
        );
      })}
    </div>
  );
};
