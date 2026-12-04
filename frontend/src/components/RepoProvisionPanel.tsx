import React, { useEffect, useState } from 'react';
import { apiGet, describeApiError } from '../lib/api';
import { pickFolder, repoProvisionApi } from '../lib/repoProvision';

interface WorkspaceOption {
  id: string;
  name: string;
  root_paths?: string[];
}

const NEW_WORKSPACE = '__new__';

/**
 * Add a repo to a workspace: clone it from GitHub into a new folder, or register a folder that is already there.
 * Creating a workspace is not done here; the dropdown sends the operator to Projects & Workspaces instead.
 */
export const RepoProvisionPanel: React.FC<{
  onChanged: () => void | Promise<void>;
  defaultWorkspaceId?: string | null;
  onCreateWorkspace: () => void;
}> = ({ onChanged, defaultWorkspaceId, onCreateWorkspace }) => {
  const [open, setOpen] = useState(false);
  const [mode, setMode] = useState<'clone' | 'register'>('clone');
  const [workspaces, setWorkspaces] = useState<WorkspaceOption[]>([]);
  const [workspaceId, setWorkspaceId] = useState('');
  const [url, setUrl] = useState('');
  const [name, setName] = useState('');
  const [picked, setPicked] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    apiGet<WorkspaceOption[]>('/workspaces')
      .then((list) => {
        setWorkspaces(list);
        setWorkspaceId((cur) => cur || defaultWorkspaceId || list[0]?.id || '');
      })
      .catch((err) => setError(describeApiError(err)));
  }, [open]);

  const selectedWs = workspaces.find((w) => w.id === workspaceId);
  const root = selectedWs?.root_paths?.[0] ?? '';

  const onWorkspaceChange = (value: string) => {
    if (value === NEW_WORKSPACE) {
      setOpen(false);
      onCreateWorkspace();
      return;
    }
    setWorkspaceId(value);
  };

  const choose = async () => {
    setError(null);
    setDone(null);
    try {
      const res = await pickFolder();
      if (res.path) setPicked(res.path);
    } catch (err) {
      setError(describeApiError(err));
    }
  };

  const submit = async () => {
    setBusy(true);
    setError(null);
    setDone(null);
    try {
      const res =
        mode === 'clone'
          ? await repoProvisionApi.clone(workspaceId, { url: url.trim(), name: name.trim() })
          : await repoProvisionApi.register(workspaceId, { path: picked ?? '' });
      setDone(`${res.canonical_name} added`);
      setUrl('');
      setName('');
      setPicked(null);
      await onChanged();
    } catch (err) {
      setError(describeApiError(err));
    } finally {
      setBusy(false);
    }
  };

  const canSubmit = !busy && !!workspaceId && (mode === 'clone' ? !!url.trim() && !!name.trim() : !!picked);

  return (
    <div data-testid="repo-provision">
      <button
        onClick={() => setOpen(true)}
        className="px-3 py-1.5 rounded-md text-xs font-semibold bg-blue-600 hover:bg-blue-500 text-white"
      >
        + New Repository
      </button>

      {open && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4"
          role="dialog"
          aria-modal="true"
          aria-label="+ New Repository"
          onKeyDown={(e) => {
            if (e.key === 'Escape') setOpen(false);
          }}
        >
          <div className="w-full max-w-lg rounded-xl border border-slate-700 bg-slate-950 p-5 space-y-3 shadow-2xl">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-semibold text-slate-100">+ New Repository</h2>
              <button onClick={() => setOpen(false)} className="text-xs text-slate-400 hover:text-slate-200">
                Close
              </button>
            </div>

            <div className="flex gap-1.5">
              {(['clone', 'register'] as const).map((m) => (
                <button
                  key={m}
                  onClick={() => setMode(m)}
                  className={`text-[11px] px-2.5 py-1 rounded-md ${mode === m ? 'bg-blue-600 text-white' : 'bg-slate-800 text-slate-300'}`}
                >
                  {m === 'clone' ? 'Clone from GitHub (new folder)' : 'Register existing folder'}
                </button>
              ))}
            </div>

            <label className="block text-[11px] text-slate-400">Workspace</label>
            <select
              aria-label="Target workspace"
              value={workspaceId}
              onChange={(e) => onWorkspaceChange(e.target.value)}
              className="w-full bg-slate-900 border border-slate-700 rounded-md px-2.5 py-1.5 text-xs text-slate-200"
            >
              {workspaces.map((w) => (
                <option key={w.id} value={w.id}>
                  {w.name}
                </option>
              ))}
              <option value={NEW_WORKSPACE}>+ New workspace… (opens Projects &amp; Workspaces)</option>
            </select>

            {mode === 'clone' ? (
              <>
                <p className="text-[11px] text-slate-400">
                  Downloads the repo from GitHub into a new folder. The GitHub repo itself is not changed.
                </p>
                <input
                  aria-label="URL GitHub"
                  placeholder="https://github.com/owner/repo"
                  value={url}
                  onChange={(e) => setUrl(e.target.value)}
                  className="w-full bg-slate-900 border border-slate-700 rounded-md px-2.5 py-1.5 text-xs text-slate-200"
                />
                <p className="text-[11px] text-slate-500">Format: https://github.com/owner/repo atau git@github.com:owner/repo</p>
                <input
                  aria-label="New folder name"
                  placeholder="New folder name (for example: backend-export)"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  className="w-full bg-slate-900 border border-slate-700 rounded-md px-2.5 py-1.5 text-xs text-slate-200"
                />
                <p className="text-[11px] text-slate-500 break-all">
                  Location: {root && name.trim() ? `${root}\\${name.trim()}` : 'enter a folder name to see the location'}
                </p>
              </>
            ) : (
              <>
                <p className="text-[11px] text-slate-400">
                  This folder already exists under the workspace root and is a git repo. Cockpit only registers it and
                  does not change its contents.
                </p>
                <button
                  onClick={() => void choose()}
                  className="px-2.5 py-1 rounded-md text-[11px] bg-slate-800 hover:bg-slate-700 text-slate-200"
                >
                  Pick folder from this computer…
                </button>
                {picked ? (
                  <div className="text-[11px] text-slate-300 break-all">Picked: {picked}</div>
                ) : (
                  <div className="text-[11px] text-slate-500">No folder picked yet.</div>
                )}
              </>
            )}

            <button
              onClick={() => void submit()}
              disabled={!canSubmit}
              className="px-3 py-1.5 rounded-md text-xs font-semibold bg-blue-600 hover:bg-blue-500 text-white disabled:opacity-40"
            >
              {busy ? 'Working…' : mode === 'clone' ? 'Clone' : 'Register'}
            </button>

            {error && (
              <div className="text-[11px] text-rose-300 whitespace-pre-wrap" role="alert">
                {error}
              </div>
            )}
            {done && (
              <div className="text-[11px] text-emerald-300" role="status">
                {done}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
};
