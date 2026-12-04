import React, { useEffect, useState } from 'react';
import { apiGet, describeApiError } from '../lib/api';
import type { PlannedRepo, TaskLinks } from '../lib/workTasks';
import type { ResourceItem } from '../shell/types';
import { RepoPicker } from './RepoPicker';

interface WorkspaceOption {
  id: string;
  name: string;
}

/** Where the task lives: workspace, the repos it touches, and repos that do not exist yet. All optional. */
export const TaskLinksFields: React.FC<{ value: TaskLinks; onChange: (next: TaskLinks) => void }> = ({ value, onChange }) => {
  const [workspaces, setWorkspaces] = useState<WorkspaceOption[]>([]);
  const [repos, setRepos] = useState<ResourceItem[]>([]);
  const [planName, setPlanName] = useState('');
  const [planPurpose, setPlanPurpose] = useState('');
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    apiGet<WorkspaceOption[]>('/workspaces').then(setWorkspaces).catch((err) => setError(describeApiError(err)));
    apiGet<ResourceItem[]>('/registry/resources?category=REPOSITORY').then(setRepos).catch(() => setRepos([]));
  }, []);

  const addPlanned = () => {
    const name = planName.trim();
    if (!name) return;
    const next: PlannedRepo[] = [...value.planned_repos, { name, purpose: planPurpose.trim() }];
    onChange({ ...value, planned_repos: next });
    setPlanName('');
    setPlanPurpose('');
  };

  return (
    <div className="space-y-4" data-testid="task-links">
      <label className="block space-y-1">
        <span className="text-[11px] font-semibold text-slate-300">Workspace</span>
        <select
          aria-label="Workspace"
          value={value.workspace_id ?? ''}
          onChange={(e) => onChange({ ...value, workspace_id: e.target.value || null })}
          className="w-full bg-slate-900 border border-slate-700 rounded-md px-2.5 py-1.5 text-xs text-slate-200"
        >
          <option value="">Not selected</option>
          {workspaces.map((w) => (
            <option key={w.id} value={w.id}>
              {w.name}
            </option>
          ))}
        </select>
      </label>

      <div className="space-y-1.5">
        <span className="text-[11px] font-semibold text-slate-300">Repos touched (can be left empty for now)</span>
        <RepoPicker
          repos={repos.map((r) => ({ id: r.id, canonical_name: r.canonical_name }))}
          selected={value.repo_names}
          onChange={(names) => onChange({ ...value, repo_names: names })}
        />
      </div>

      <div className="space-y-2">
        <span className="text-[11px] font-semibold text-slate-300">New repos (not created yet)</span>
        {value.planned_repos.length > 0 && (
          <ul className="space-y-1">
            {value.planned_repos.map((p, i) => (
              <li key={`${p.name}-${i}`} className="flex items-center justify-between gap-2 text-xs text-slate-300">
                <span>
                  <span className="font-mono text-slate-200">{p.name}</span>
                  {p.purpose && <span className="text-slate-500"> · {p.purpose}</span>}
                </span>
                <button
                  onClick={() => onChange({ ...value, planned_repos: value.planned_repos.filter((_, j) => j !== i) })}
                  className="text-[11px] text-slate-400 hover:text-rose-300"
                >
                  Remove
                </button>
              </li>
            ))}
          </ul>
        )}
        <div className="flex flex-wrap gap-2">
          <input
            aria-label="New repo name"
            placeholder="Repo name (for example: export-service)"
            value={planName}
            onChange={(e) => setPlanName(e.target.value)}
            className="flex-1 min-w-[12rem] bg-slate-900 border border-slate-700 rounded-md px-2.5 py-1.5 text-xs text-slate-200"
          />
          <input
            aria-label="New repo purpose"
            placeholder="For what (optional)"
            value={planPurpose}
            onChange={(e) => setPlanPurpose(e.target.value)}
            className="flex-1 min-w-[12rem] bg-slate-900 border border-slate-700 rounded-md px-2.5 py-1.5 text-xs text-slate-200"
          />
          <button onClick={addPlanned} disabled={!planName.trim()} className="px-2.5 py-1 rounded-md text-[11px] bg-slate-800 hover:bg-slate-700 text-slate-200 disabled:opacity-40">
            Add
          </button>
        </div>
      </div>

      {error && (
        <div className="text-[11px] text-rose-300" role="alert">
          {error}
        </div>
      )}
    </div>
  );
};
