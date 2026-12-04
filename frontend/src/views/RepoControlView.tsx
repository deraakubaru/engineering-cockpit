import React, { useEffect, useState } from 'react';
import { Copy, FolderGit2 } from 'lucide-react';
import { describeApiError } from '../lib/api';
import { repoApi, type RepoBranches, type RepoService } from '../lib/repos';
import type { ResourceItem } from '../shell/types';

export interface RepoControlViewProps {
  repos: ResourceItem[];
  hasOperatorToken: boolean;
  onRequestAuth: () => void;
}

interface CardState {
  branches?: RepoBranches;
  services?: RepoService[];
  selected?: string;
  busy?: string | null;
  message?: string | null;
  error?: string | null;
  copied?: boolean;
}

const RepoCard: React.FC<{ repo: ResourceItem; hasOperatorToken: boolean; onRequestAuth: () => void }> = ({
  repo,
  hasOperatorToken,
  onRequestAuth,
}) => {
  const [st, setSt] = useState<CardState>({});
  const patch = (p: Partial<CardState>) => setSt((cur) => ({ ...cur, ...p }));

  const load = async () => {
    try {
      const [branches, services] = await Promise.all([repoApi.branches(repo.id), repoApi.services(repo.id)]);
      setSt((cur) => ({
        ...cur,
        branches,
        services: services.services,
        selected: branches.current ?? cur.selected,
        error: null,
      }));
    } catch (err) {
      patch({ error: describeApiError(err) });
    }
  };

  useEffect(() => {
    void load();
    // Loaded once per card; actions reload explicitly after they change something.
  }, [repo.id]);

  const switchBranch = async () => {
    if (!st.selected || st.selected === st.branches?.current) return;
    if (!window.confirm(`Pindah ${repo.canonical_name} ke branch ${st.selected}?`)) return;
    patch({ busy: 'checkout', error: null, message: null });
    try {
      const res = await repoApi.checkout(repo.id, st.selected);
      patch({ message: res.switched ? `Sekarang di ${res.current}` : `Sudah di ${res.current}` });
      await load();
    } catch (err) {
      patch({ error: describeApiError(err) });
    } finally {
      patch({ busy: null });
    }
  };

  const serviceAction = async (svc: RepoService, action: 'start' | 'stop' | 'restart') => {
    if (action !== 'start' && !window.confirm(`${action === 'stop' ? 'Stop' : 'Restart'} ${svc.canonical_name}?`)) return;
    patch({ busy: `${action}-${svc.id}`, error: null, message: null });
    try {
      const fn = action === 'start' ? repoApi.startService : action === 'stop' ? repoApi.stopService : repoApi.restartService;
      const out = await fn(svc.id);
      patch({ message: out.message ?? `${action} ${svc.canonical_name}: selesai` });
    } catch (err) {
      patch({ error: describeApiError(err) });
    } finally {
      patch({ busy: null });
    }
  };

  const copyPath = async () => {
    if (!repo.physical_path) return;
    await navigator.clipboard.writeText(repo.physical_path);
    patch({ copied: true });
    setTimeout(() => patch({ copied: false }), 1500);
  };

  const isBusy = !!st.busy;
  const dirty = !!st.branches?.dirty;
  const canSwitch = hasOperatorToken && !isBusy && !dirty && !!st.selected && st.selected !== st.branches?.current;
  const service = st.services?.[0];

  return (
    <div
      className="rounded-xl border border-slate-800 bg-slate-900/50 p-4 flex flex-col gap-3 min-w-0"
      data-testid={`repo-${repo.canonical_name}`}
    >
      <div className="flex items-start justify-between gap-2">
        <div className="flex items-center gap-2 min-w-0">
          <FolderGit2 className="w-4 h-4 text-slate-400 shrink-0" />
          <span className="text-sm font-semibold text-slate-100 truncate">{repo.canonical_name}</span>
        </div>
        {st.branches && (
          <span
            className={`text-[10px] px-1.5 py-0.5 rounded shrink-0 ${dirty ? 'bg-amber-500/20 text-amber-300' : 'bg-slate-800 text-slate-300'}`}
            title={dirty ? `${st.branches.changed_files} file belum di-commit` : 'Bersih'}
          >
            {st.branches.current ?? 'detached'}
            {dirty ? ` · ${st.branches.changed_files}` : ''}
          </span>
        )}
      </div>

      <div className="flex items-center gap-2 min-w-0">
        <span className="text-[11px] text-slate-500 truncate font-mono" title={repo.physical_path ?? ''}>
          {repo.physical_path ?? 'path belum diketahui'}
        </span>
        {repo.physical_path && (
          <button onClick={() => void copyPath()} className="text-slate-400 hover:text-slate-200 shrink-0" aria-label="Copy path">
            <Copy className="w-3 h-3" />
          </button>
        )}
        {st.copied && <span className="text-[10px] text-emerald-300 shrink-0">Copied</span>}
      </div>

      {st.error && (
        <div className="text-[11px] text-rose-300" role="alert">
          {st.error}
        </div>
      )}
      {st.message && (
        <div className="text-[11px] text-emerald-300" role="status">
          {st.message}
        </div>
      )}
      {dirty && <div className="text-[11px] text-amber-300">Ada perubahan belum di-commit. Ganti branch dinonaktifkan.</div>}

      <div className="mt-auto pt-2 border-t border-slate-800 space-y-2">
        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label={`Branch untuk ${repo.canonical_name}`}
            value={st.selected ?? ''}
            onChange={(e) => patch({ selected: e.target.value })}
            disabled={isBusy || !st.branches}
            className="bg-slate-900 border border-slate-700 rounded-md px-2 py-1 text-xs text-slate-200 min-w-0 flex-1"
          >
            {(st.branches?.branches ?? []).map((b) => (
              <option key={b} value={b}>
                {b}
              </option>
            ))}
          </select>
          <button
            onClick={() => void switchBranch()}
            disabled={!canSwitch}
            className="px-2.5 py-1 rounded-md text-[11px] font-semibold bg-blue-600 hover:bg-blue-500 text-white disabled:opacity-40"
          >
            {st.busy === 'checkout' ? 'Memindah…' : 'Ganti'}
          </button>
        </div>

        {service ? (
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-[11px] text-slate-400 font-mono truncate min-w-0 flex-1">{service.canonical_name}</span>
            {(['start', 'stop', 'restart'] as const).map((action) => (
              <button
                key={action}
                onClick={() => void serviceAction(service, action)}
                disabled={!hasOperatorToken || isBusy}
                className="px-2 py-1 rounded-md text-[11px] bg-slate-800 hover:bg-slate-700 text-slate-200 disabled:opacity-40"
              >
                {action === 'start' ? 'Start' : action === 'stop' ? 'Stop' : 'Restart'}
              </button>
            ))}
          </div>
        ) : (
          st.services && <div className="text-[11px] text-slate-500">Tidak ada service terhubung.</div>
        )}

        {!hasOperatorToken && (
          <button onClick={onRequestAuth} className="text-[11px] text-amber-300 underline">
            Masukkan operator key untuk ganti branch atau kontrol service
          </button>
        )}
      </div>
    </div>
  );
};

/** One card per repository: path, branch, and quick actions on the card itself. */
export const RepoControlView: React.FC<RepoControlViewProps> = ({ repos, hasOperatorToken, onRequestAuth }) => (
  <div className="space-y-4" data-testid="repo-control">
    <div>
      <h1 className="text-xl font-bold text-slate-100">Repositories</h1>
      <p className="text-xs text-slate-400 mt-1">
        Perubahan di repo nggak pernah otomatis. Ganti branch hanya jalan kalau kamu menekan tombolnya.
      </p>
    </div>
    {repos.length === 0 && <div className="text-xs text-slate-500">Belum ada repository yang terdaftar.</div>}
    <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
      {repos.map((r) => (
        <RepoCard key={r.id} repo={r} hasOperatorToken={hasOperatorToken} onRequestAuth={onRequestAuth} />
      ))}
    </div>
  </div>
);
