import React, { useEffect, useState } from 'react';
import { apiGet, apiPost, describeApiError } from '../lib/api';
import { pickFolder, repoProvisionApi } from '../lib/repoProvision';

interface WorkspaceOption {
  id: string;
  name: string;
  root_paths?: string[];
}

/** Add a repo to a workspace: clone it from GitHub into a new folder, or register a folder that is already there. */
export const RepoProvisionPanel: React.FC<{
  onChanged: () => void | Promise<void>;
  defaultWorkspaceId?: string | null;
}> = ({ onChanged, defaultWorkspaceId }) => {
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

  const NEW_WS = '__new__';
  const [creatingWs, setCreatingWs] = useState(false);
  const [newWsName, setNewWsName] = useState('');
  const [newWsRoot, setNewWsRoot] = useState<string | null>(null);
  const [wsBusy, setWsBusy] = useState(false);

  const slugify = (text: string) =>
    text.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 60);

  const onWorkspaceChange = (value: string) => {
    if (value === NEW_WS) {
      setCreatingWs(true);
      return;
    }
    setCreatingWs(false);
    setWorkspaceId(value);
  };

  const chooseNewRoot = async () => {
    setError(null);
    try {
      const res = await pickFolder();
      if (res.path) setNewWsRoot(res.path);
    } catch (err) {
      setError(describeApiError(err));
    }
  };

  const createWorkspace = async () => {
    setWsBusy(true);
    setError(null);
    try {
      const created = await apiPost<{ id: string; name: string }>('/workspaces', {
        name: newWsName.trim(),
        slug: slugify(newWsName),
        description: '',
        root_paths: newWsRoot ? [newWsRoot] : [],
      });
      const list = await apiGet<WorkspaceOption[]>('/workspaces');
      setWorkspaces(list);
      setWorkspaceId(created.id);
      setCreatingWs(false);
      setNewWsName('');
      setNewWsRoot(null);
    } catch (err) {
      setError(describeApiError(err));
    } finally {
      setWsBusy(false);
    }
  };

  const selectedWs = workspaces.find((w) => w.id === workspaceId);
  const root = selectedWs?.root_paths?.[0] ?? '';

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
      setDone(`${res.canonical_name} ditambahkan`);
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

  const canSubmit =
    !busy && !creatingWs && !!workspaceId && (mode === 'clone' ? !!url.trim() && !!name.trim() : !!picked);

  return (
    <div data-testid="repo-provision">
      <button
        onClick={() => setOpen(true)}
        className="px-3 py-1.5 rounded-md text-xs font-semibold bg-blue-600 hover:bg-blue-500 text-white"
      >
        Tambah repo
      </button>

      {open && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4"
          role="dialog"
          aria-modal="true"
          aria-label="Tambah repo"
          onKeyDown={(e) => {
            if (e.key === 'Escape') setOpen(false);
          }}
        >
          <div className="w-full max-w-lg rounded-xl border border-slate-700 bg-slate-950 p-5 space-y-3 shadow-2xl">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-semibold text-slate-100">Tambah repo</h2>
              <button onClick={() => setOpen(false)} className="text-xs text-slate-400 hover:text-slate-200">
                Tutup
              </button>
            </div>

            <div className="flex gap-1.5">
              {(['clone', 'register'] as const).map((m) => (
                <button
                  key={m}
                  onClick={() => setMode(m)}
                  className={`text-[11px] px-2.5 py-1 rounded-md ${mode === m ? 'bg-blue-600 text-white' : 'bg-slate-800 text-slate-300'}`}
                >
                  {m === 'clone' ? 'Clone dari GitHub (buat baru)' : 'Daftarkan folder yang sudah ada'}
                </button>
              ))}
            </div>

            <label className="block text-[11px] text-slate-400">Workspace</label>
            <select
              aria-label="Workspace tujuan"
              value={creatingWs ? NEW_WS : workspaceId}
              onChange={(e) => onWorkspaceChange(e.target.value)}
              className="w-full bg-slate-900 border border-slate-700 rounded-md px-2.5 py-1.5 text-xs text-slate-200"
            >
              {workspaces.map((w) => (
                <option key={w.id} value={w.id}>
                  {w.name}
                </option>
              ))}
              <option value={NEW_WS}>+ Workspace baru…</option>
            </select>

            {creatingWs && (
              <div className="rounded-md border border-slate-700 bg-slate-900/60 p-3 space-y-2">
                <div className="text-[11px] text-slate-400">Workspace baru: nama, lalu folder root tempat repo-repo-nya berada.</div>
                <input
                  aria-label="Nama workspace baru"
                  placeholder="Nama workspace (misalnya: Export Team)"
                  value={newWsName}
                  onChange={(e) => setNewWsName(e.target.value)}
                  className="w-full bg-slate-950 border border-slate-700 rounded-md px-2.5 py-1.5 text-xs text-slate-200"
                />
                <button
                  onClick={() => void chooseNewRoot()}
                  className="px-2.5 py-1 rounded-md text-[11px] bg-slate-800 hover:bg-slate-700 text-slate-200"
                >
                  Pilih folder root…
                </button>
                <div className="text-[11px] text-slate-500 break-all">{newWsRoot ?? 'Belum ada folder root dipilih.'}</div>
                <div className="flex gap-2">
                  <button
                    onClick={() => void createWorkspace()}
                    disabled={wsBusy || !newWsName.trim()}
                    className="px-3 py-1.5 rounded-md text-xs font-semibold bg-emerald-700 hover:bg-emerald-600 text-white disabled:opacity-40"
                  >
                    {wsBusy ? 'Membuat…' : 'Buat workspace'}
                  </button>
                  <button onClick={() => setCreatingWs(false)} className="px-3 py-1.5 rounded-md text-xs bg-slate-800 text-slate-300">
                    Batal
                  </button>
                </div>
              </div>
            )}

            {mode === 'clone' ? (
              <>
                <p className="text-[11px] text-slate-400">
                  Mengunduh repo dari GitHub ke folder baru. Repo asli di GitHub tidak diubah.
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
                  aria-label="Nama folder baru"
                  placeholder="Nama folder baru (misalnya: backend-export)"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  className="w-full bg-slate-900 border border-slate-700 rounded-md px-2.5 py-1.5 text-xs text-slate-200"
                />
                <p className="text-[11px] text-slate-500 break-all">
                  Lokasi: {root && name.trim() ? `${root}\\${name.trim()}` : 'isi nama folder untuk melihat lokasinya'}
                </p>
              </>
            ) : (
              <>
                <p className="text-[11px] text-slate-400">
                  Folder ini sudah ada di root workspace dan sudah berupa repo git. Cockpit hanya mendaftarkannya, tidak
                  mengubah isinya.
                </p>
                <button
                  onClick={() => void choose()}
                  className="px-2.5 py-1 rounded-md text-[11px] bg-slate-800 hover:bg-slate-700 text-slate-200"
                >
                  Pilih folder dari komputer…
                </button>
                {picked ? (
                  <div className="text-[11px] text-slate-300 break-all">Dipilih: {picked}</div>
                ) : (
                  <div className="text-[11px] text-slate-500">Belum ada folder yang dipilih.</div>
                )}
              </>
            )}

            <button
              onClick={() => void submit()}
              disabled={!canSubmit}
              className="px-3 py-1.5 rounded-md text-xs font-semibold bg-blue-600 hover:bg-blue-500 text-white disabled:opacity-40"
            >
              {busy ? 'Memproses…' : mode === 'clone' ? 'Clone' : 'Daftarkan'}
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
