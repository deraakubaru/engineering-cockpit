import React, { useState } from 'react';
import { ChevronDown, ChevronRight, FolderGit2 } from 'lucide-react';
import { describeApiError } from '../lib/api';
import { repoApi, type RepoBranches, type RepoService } from '../lib/repos';
import type { ResourceItem } from '../shell/types';

export interface RepoControlViewProps {
  repos: ResourceItem[];
  hasOperatorToken: boolean;
  onRequestAuth: () => void;
}

interface RepoState {
  branches?: RepoBranches;
  services?: RepoService[];
  selected?: string;
  busy?: string | null;
  message?: string | null;
  error?: string | null;
}

const RepoCard: React.FC<{ repo: ResourceItem; hasOperatorToken: boolean; onRequestAuth: () => void }> = ({
  repo,
  hasOperatorToken,
  onRequestAuth,
}) => {
  const [open, setOpen] = useState(false);
  const [st, setSt] = useState<RepoState>({});
  const patch = (p: Partial<RepoState>) => setSt((cur) => ({ ...cur, ...p }));

  const load = async () => {
    try {
      const [branches, services] = await Promise.all([repoApi.branches(repo.id), repoApi.services(repo.id)]);
      setSt((cur) => ({ ...cur, branches, services: services.services, selected: branches.current ?? undefined, error: null }));
    } catch (err) {
      patch({ error: describeApiError(err) });
    }
  };

  const toggle = () => {
    const next = !open;
    setOpen(next);
    if (next && !st.branches) void load();
  };

  const switchBranch = async () => {
    if (!st.selected || st.selected === st.branches?.current) return;
    if (!window.confirm(`Pindah repo ${repo.canonical_name} ke branch ${st.selected}?`)) return;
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

  const isBusy = !!st.busy;
  const dirty = !!st.branches?.dirty;
  const canSwitch = hasOperatorToken && !isBusy && !dirty && !!st.selected && st.selected !== st.branches?.current;

  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900/50" data-testid={`repo-${repo.canonical_name}`}>
      <button onClick={toggle} className="w-full flex items-center justify-between gap-3 p-4 text-left">
        <span className="flex items-center gap-2 text-sm font-semibold text-slate-100">
          {open ? <ChevronDown className="w-4 h-4" /> : <ChevronRight className="w-4 h-4" />}
          <FolderGit2 className="w-4 h-4 text-slate-400" /> {repo.canonical_name}
        </span>
        {st.branches && (
          <span className="text-[11px] text-slate-400">
            {st.branches.current ?? 'detached'}
            {st.branches.dirty ? ` · ${st.branches.changed_files} file belum di-commit` : ''}
          </span>
        )}
      </button>

      {open && (
        <div className="px-4 pb-4 space-y-4">
          {st.error && (
            <div className="text-[11px] text-rose-300" role="alert">
              {st.error}
            </div>
          )}
          {st.message && <div className="text-[11px] text-emerald-300" role="status">{st.message}</div>}
          {!hasOperatorToken && (
            <div className="text-[11px] text-amber-300">
              Ganti branch dan kontrol service butuh operator key.{' '}
              <button onClick={onRequestAuth} className="underline">Masukkan key</button>
            </div>
          )}

          <section className="space-y-2">
            <div className="text-[11px] font-semibold text-slate-300">Branch</div>
            {!st.branches ? (
              <div className="text-[11px] text-slate-500">Memuat…</div>
            ) : (
              <div className="flex flex-wrap items-center gap-2">
                <select
                  aria-label={`Branch untuk ${repo.canonical_name}`}
                  value={st.selected ?? ''}
                  onChange={(e) => patch({ selected: e.target.value })}
                  disabled={isBusy}
                  className="bg-slate-900 border border-slate-700 rounded-md px-2 py-1 text-xs text-slate-200"
                >
                  {st.branches.branches.map((b) => (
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
                  {st.busy === 'checkout' ? 'Memindah…' : 'Ganti branch'}
                </button>
                {dirty && (
                  <span className="text-[11px] text-amber-300">
                    Commit atau stash perubahan dulu. Cockpit nggak akan membuang perubahan kamu.
                  </span>
                )}
              </div>
            )}
          </section>

          <section className="space-y-2">
            <div className="text-[11px] font-semibold text-slate-300">Service</div>
            {!st.services ? (
              <div className="text-[11px] text-slate-500">Memuat…</div>
            ) : st.services.length === 0 ? (
              <div className="text-[11px] text-slate-500">Repo ini belum punya service yang terhubung.</div>
            ) : (
              st.services.map((svc) => (
                <div key={svc.id} className="flex flex-wrap items-center gap-2">
                  <span className="text-xs text-slate-200 font-mono">{svc.canonical_name}</span>
                  {(['start', 'stop', 'restart'] as const).map((action) => (
                    <button
                      key={action}
                      onClick={() => void serviceAction(svc, action)}
                      disabled={!hasOperatorToken || isBusy}
                      className="px-2 py-1 rounded-md text-[11px] bg-slate-800 hover:bg-slate-700 text-slate-200 disabled:opacity-40"
                    >
                      {action === 'start' ? 'Start' : action === 'stop' ? 'Stop' : 'Restart'}
                    </button>
                  ))}
                </div>
              ))
            )}
          </section>
        </div>
      )}
    </div>
  );
};

/** One card per repository: branch switch and start/stop for the services it produces. */
export const RepoControlView: React.FC<RepoControlViewProps> = ({ repos, hasOperatorToken, onRequestAuth }) => (
  <div className="space-y-4" data-testid="repo-control">
    <div>
      <h1 className="text-xl font-bold text-slate-100">Repositories</h1>
      <p className="text-xs text-slate-400 mt-1">
        Lihat dan ganti branch tiap repo, serta start atau stop service-nya. Perubahan di repo nggak pernah dilakukan
        otomatis: ganti branch hanya jalan kalau kamu menekan tombolnya.
      </p>
    </div>
    {repos.length === 0 && <div className="text-xs text-slate-500">Belum ada repository yang terdaftar.</div>}
    {repos.map((r) => (
      <RepoCard key={r.id} repo={r} hasOperatorToken={hasOperatorToken} onRequestAuth={onRequestAuth} />
    ))}
  </div>
);
