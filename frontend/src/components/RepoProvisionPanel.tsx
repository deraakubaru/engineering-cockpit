import React, { useEffect, useState } from 'react';
import { apiGet, describeApiError } from '../lib/api';
import { repoProvisionApi } from '../lib/repoProvision';

interface WorkspaceOption {
  id: string;
  name: string;
}

/** Add a repo to a workspace: clone it from GitHub, or register a folder that is already there. */
export const RepoProvisionPanel: React.FC<{ onChanged: () => void | Promise<void> }> = ({ onChanged }) => {
  const [open, setOpen] = useState(false);
  const [mode, setMode] = useState<'clone' | 'register'>('clone');
  const [workspaces, setWorkspaces] = useState<WorkspaceOption[]>([]);
  const [workspaceId, setWorkspaceId] = useState('');
  const [url, setUrl] = useState('');
  const [name, setName] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    apiGet<WorkspaceOption[]>('/workspaces')
      .then((list) => {
        setWorkspaces(list);
        setWorkspaceId((cur) => cur || list[0]?.id || '');
      })
      .catch((err) => setError(describeApiError(err)));
  }, [open]);

  const submit = async () => {
    setBusy(true);
    setError(null);
    setDone(null);
    try {
      const res =
        mode === 'clone'
          ? await repoProvisionApi.clone(workspaceId, { url: url.trim(), name: name.trim() })
          : await repoProvisionApi.register(workspaceId, { name: name.trim() });
      setDone(`${res.canonical_name} ditambahkan`);
      setUrl('');
      setName('');
      await onChanged();
    } catch (err) {
      setError(describeApiError(err));
    } finally {
      setBusy(false);
    }
  };

  const canSubmit = !busy && !!workspaceId && !!name.trim() && (mode === 'register' || !!url.trim());

  return (
    <div className="space-y-2" data-testid="repo-provision">
      <button
        onClick={() => setOpen((v) => !v)}
        className="text-[11px] px-2.5 py-1 rounded-md bg-slate-800 hover:bg-slate-700 text-slate-200"
      >
        {open ? 'Tutup' : 'Tambah repo'}
      </button>

      {open && (
        <div className="rounded-lg border border-slate-700 bg-slate-950/60 p-3 space-y-2 max-w-xl">
          <div className="flex gap-1.5">
            {(['clone', 'register'] as const).map((m) => (
              <button
                key={m}
                onClick={() => setMode(m)}
                className={`text-[11px] px-2.5 py-1 rounded-md ${mode === m ? 'bg-blue-600 text-white' : 'bg-slate-800 text-slate-300'}`}
              >
                {m === 'clone' ? 'Clone dari GitHub' : 'Daftarkan folder yang ada'}
              </button>
            ))}
          </div>

          <select
            aria-label="Workspace tujuan"
            value={workspaceId}
            onChange={(e) => setWorkspaceId(e.target.value)}
            className="w-full bg-slate-900 border border-slate-700 rounded-md px-2.5 py-1.5 text-xs text-slate-200"
          >
            {workspaces.map((w) => (
              <option key={w.id} value={w.id}>
                {w.name}
              </option>
            ))}
          </select>

          {mode === 'clone' && (
            <input
              aria-label="URL GitHub"
              placeholder="https://github.com/owner/repo"
              value={url}
              onChange={(e) => setUrl(e.target.value)}
              className="w-full bg-slate-900 border border-slate-700 rounded-md px-2.5 py-1.5 text-xs text-slate-200"
            />
          )}
          <input
            aria-label="Nama folder"
            placeholder="Nama folder (misalnya: backend-export)"
            value={name}
            onChange={(e) => setName(e.target.value)}
            className="w-full bg-slate-900 border border-slate-700 rounded-md px-2.5 py-1.5 text-xs text-slate-200"
          />
          <p className="text-[11px] text-slate-500">Folder dibuat langsung di dalam root workspace.</p>

          <button
            onClick={() => void submit()}
            disabled={!canSubmit}
            className="px-3 py-1.5 rounded-md text-xs font-semibold bg-blue-600 hover:bg-blue-500 text-white disabled:opacity-40"
          >
            {busy ? 'Memproses…' : mode === 'clone' ? 'Clone' : 'Daftarkan'}
          </button>

          {error && <div className="text-[11px] text-rose-300 whitespace-pre-wrap" role="alert">{error}</div>}
          {done && <div className="text-[11px] text-emerald-300" role="status">{done}</div>}
        </div>
      )}
    </div>
  );
};
