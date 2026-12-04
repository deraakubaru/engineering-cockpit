import React, { useEffect, useMemo, useState } from 'react';

export type RepoSort = 'name' | 'recent' | 'frequent';
const USAGE_KEY = 'cockpit.repoUsage';
type Usage = Record<string, { count: number; last: number }>;

/** Which repos were opened, how often, and when. Kept in this browser only. */
export function loadRepoUsage(): Usage {
  try {
    return JSON.parse(localStorage.getItem(USAGE_KEY) ?? '{}') as Usage;
  } catch {
    return {};
  }
}

export function recordRepoOpened(usage: Usage, id: string, now: number = Date.now()): Usage {
  const prev = usage[id] ?? { count: 0, last: 0 };
  const next = { ...usage, [id]: { count: prev.count + 1, last: now } };
  try {
    localStorage.setItem(USAGE_KEY, JSON.stringify(next));
  } catch {
    // Storage full or blocked: sorting falls back to name, nothing else breaks.
  }
  return next;
}

export function sortRepos(repos: ResourceItem[], sort: RepoSort, usage: Usage): ResourceItem[] {
  const byName = (a: ResourceItem, b: ResourceItem) => a.canonical_name.localeCompare(b.canonical_name);
  const copy = [...repos];
  if (sort === 'recent') return copy.sort((a, b) => (usage[b.id]?.last ?? 0) - (usage[a.id]?.last ?? 0) || byName(a, b));
  if (sort === 'frequent') return copy.sort((a, b) => (usage[b.id]?.count ?? 0) - (usage[a.id]?.count ?? 0) || byName(a, b));
  return copy.sort(byName);
}
import { ArrowLeft, Copy, FolderGit2, Search } from 'lucide-react';
import { describeApiError } from '../lib/api';
import { repoApi, type RepoBranches, type RepoService } from '../lib/repos';
import type { ResourceItem } from '../shell/types';
import { RepoProvisionPanel } from '../components/RepoProvisionPanel';
import { RepoReadinessPanel } from '../components/RepoReadiness';
import { RepoLayerPicker } from '../components/RepoLayer';
import { useConfirm } from '../components/ConfirmDialog';

export interface RepoControlViewProps {
  repos: ResourceItem[];
  hasOperatorToken: boolean;
  onRequestAuth: () => void;
  onReposChanged?: () => void | Promise<void>;
  onCreateWorkspace?: () => void;
}

interface RepoState {
  branches?: RepoBranches;
  services?: RepoService[];
  selected?: string;
  busy?: string | null;
  message?: string | null;
  error?: string | null;
  copied?: boolean;
}

/** Data and actions for one repository. Shared by the card and the detail page. */
function useRepoState(repo: ResourceItem, hasOperatorToken: boolean) {
  const [st, setSt] = useState<RepoState>({});
  const { confirm: confirmDialog, dialog: confirmModal } = useConfirm();
  const patch = (p: Partial<RepoState>) => setSt((cur) => ({ ...cur, ...p }));

  const load = async () => {
    try {
      const [branches, services] = await Promise.all([repoApi.branches(repo.id), repoApi.services(repo.id)]);
      // Keep the operator's own pick while they are choosing; only default to the current branch.
      setSt((cur) => ({ ...cur, branches, services: services.services, selected: cur.selected ?? branches.current ?? undefined, error: null }));
    } catch (err) {
      patch({ error: describeApiError(err) });
    }
  };

  useEffect(() => {
    void load();
    // Loaded once per repo; actions reload explicitly after they change something.
  }, [repo.id]);

  const switchBranch = async () => {
    if (!st.selected || st.selected === st.branches?.current) return;
    const ok = await confirmDialog({
      title: 'Switch branch',
      message: `Switch ${repo.canonical_name} to branch ${st.selected}?`,
      confirmLabel: 'Switch',
    });
    if (!ok) return;
    patch({ busy: 'checkout', error: null, message: null });
    try {
      const res = await repoApi.checkout(repo.id, st.selected);
      patch({ message: res.switched ? `Now on ${res.current}` : `Already on ${res.current}`, selected: res.current });
      await load();
    } catch (err) {
      patch({ error: describeApiError(err) });
    } finally {
      patch({ busy: null });
    }
  };

  const serviceAction = async (svc: RepoService, action: 'start' | 'stop' | 'restart') => {
    if (action !== 'start') {
      const ok = await confirmDialog({
        title: action === 'stop' ? 'Stop service' : 'Restart service',
        message: `${action === 'stop' ? 'Stop' : 'Restart'} ${svc.canonical_name}?`,
        confirmLabel: action === 'stop' ? 'Stop' : 'Restart',
        danger: true,
      });
      if (!ok) return;
    }
    patch({ busy: `${action}-${svc.id}`, error: null, message: null });
    try {
      const fn = action === 'start' ? repoApi.startService : action === 'stop' ? repoApi.stopService : repoApi.restartService;
      const out = await fn(svc.id);
      patch({ message: out.message ?? `${action} ${svc.canonical_name}: done` });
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
  return { st, patch, switchBranch, serviceAction, copyPath, isBusy, dirty, canSwitch, service: st.services?.[0], confirmModal };
}

type RepoModel = ReturnType<typeof useRepoState>;

const BranchBadge: React.FC<{ branches?: RepoBranches }> = ({ branches }) => {
  if (!branches) return null;
  const dirty = branches.dirty;
  return (
    <span
      className={`text-[10px] px-1.5 py-0.5 rounded shrink-0 ${dirty ? 'bg-amber-500/20 text-amber-300' : 'bg-slate-800 text-slate-300'}`}
      title={dirty ? `${branches.changed_files} file(s) with uncommitted changes` : 'Clean'}
    >
      {branches.current ?? 'detached'}
      {dirty ? ` · ${branches.changed_files}` : ''}
    </span>
  );
};

const RepoCard: React.FC<{
  repo: ResourceItem;
  hasOperatorToken: boolean;
  onRequestAuth: () => void;
  onOpen: () => void;
}> = ({ repo, hasOperatorToken, onRequestAuth, onOpen }) => {
  const m = useRepoState(repo, hasOperatorToken);
  const confirmModal = m.confirmModal;
  const { st, isBusy, dirty, canSwitch, service } = m;

  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-4 flex flex-col gap-3 min-w-0" data-testid={`repo-${repo.canonical_name}`}>
      {confirmModal}
      <div className="flex items-start justify-between gap-2">
        <div className="flex items-center gap-2 min-w-0">
          <FolderGit2 className="w-4 h-4 text-slate-400 shrink-0" />
          <span className="text-sm font-semibold text-slate-100 truncate">{repo.canonical_name}</span>
        </div>
        <div className="flex items-center gap-2 shrink-0">
          <BranchBadge branches={st.branches} />
          <button onClick={onOpen} className="text-[11px] px-2 py-0.5 rounded bg-slate-800 hover:bg-slate-700 text-slate-200">
            Open
          </button>
        </div>
      </div>

      <div className="flex items-center gap-2 min-w-0">
        <span className="text-[11px] text-slate-500 truncate font-mono" title={repo.physical_path ?? ''}>
          {repo.physical_path ?? 'path unknown'}
        </span>
        {repo.physical_path && (
          <button onClick={() => void m.copyPath()} className="text-slate-400 hover:text-slate-200 shrink-0" aria-label="Copy path">
            <Copy className="w-3 h-3" />
          </button>
        )}
        {st.copied && <span className="text-[10px] text-emerald-300 shrink-0">Copied</span>}
      </div>

      <RepoReadinessPanel resourceId={repo.id} branches={st.branches?.branches ?? []} compact />
      {st.error && <div className="text-[11px] text-rose-300" role="alert">{st.error}</div>}
      {st.message && <div className="text-[11px] text-emerald-300" role="status">{st.message}</div>}
      {dirty && <div className="text-[11px] text-amber-300">Uncommitted changes. Branch switching is disabled.</div>}

      <div className="mt-auto pt-2 border-t border-slate-800 space-y-2">
        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label={`Branch for ${repo.canonical_name}`}
            value={st.selected ?? ''}
            onChange={(e) => m.patch({ selected: e.target.value })}
            disabled={isBusy || !st.branches}
            className="bg-slate-900 border border-slate-700 rounded-md px-2 py-1 text-xs text-slate-200 min-w-0 flex-1"
          >
            {(st.branches?.branches ?? []).map((b) => (
              <option key={b} value={b}>{b}</option>
            ))}
          </select>
          <button
            onClick={() => void m.switchBranch()}
            disabled={!canSwitch}
            className="px-2.5 py-1 rounded-md text-[11px] font-semibold bg-blue-600 hover:bg-blue-500 text-white disabled:opacity-40"
          >
            {st.busy === 'checkout' ? 'Switching…' : 'Switch'}
          </button>
        </div>

        {service ? (
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-[11px] text-slate-400 font-mono truncate min-w-0 flex-1">{service.canonical_name}</span>
            {(['start', 'stop', 'restart'] as const).map((action) => (
              <button
                key={action}
                onClick={() => void m.serviceAction(service, action)}
                disabled={!hasOperatorToken || isBusy}
                className="px-2 py-1 rounded-md text-[11px] bg-slate-800 hover:bg-slate-700 text-slate-200 disabled:opacity-40"
              >
                {action === 'start' ? 'Start' : action === 'stop' ? 'Stop' : 'Restart'}
              </button>
            ))}
          </div>
        ) : (
          st.services && <div className="text-[11px] text-slate-500">No service linked.</div>
        )}

        {!hasOperatorToken && (
          <button onClick={onRequestAuth} className="text-[11px] text-amber-300 underline">
            Enter the operator key to switch branches or control services
          </button>
        )}
      </div>
    </div>
  );
};

/** One page per repository: full branch and service controls, with the path and state at the top. */
const RepoDetail: React.FC<{
  repo: ResourceItem;
  hasOperatorToken: boolean;
  onRequestAuth: () => void;
  onBack: () => void;
}> = ({ repo, hasOperatorToken, onRequestAuth, onBack }) => {
  const m = useRepoState(repo, hasOperatorToken);
  const confirmModal = m.confirmModal;
  const { st, isBusy, dirty, canSwitch, service } = m;

  return (
    <div className="space-y-6" data-testid={`repo-detail-${repo.canonical_name}`}>
      {confirmModal}
      <button onClick={onBack} className="inline-flex items-center gap-1.5 text-xs text-slate-400 hover:text-slate-200">
        <ArrowLeft className="w-3.5 h-3.5" /> Back to all repositories
      </button>

      <div className="flex flex-wrap items-center gap-3">
        <FolderGit2 className="w-5 h-5 text-slate-400" />
        <h1 className="text-xl font-bold text-slate-100">{repo.canonical_name}</h1>
        <BranchBadge branches={st.branches} />
      </div>

      <div className="flex items-center gap-2 min-w-0">
        <span className="text-xs text-slate-400 font-mono break-all">{repo.physical_path ?? 'path unknown'}</span>
        {repo.physical_path && (
          <button onClick={() => void m.copyPath()} className="text-slate-400 hover:text-slate-200" aria-label="Copy path">
            <Copy className="w-3.5 h-3.5" />
          </button>
        )}
        {st.copied && <span className="text-[11px] text-emerald-300">Copied</span>}
      </div>

      {!hasOperatorToken && (
        <div className="p-3 rounded-lg border border-amber-500/30 bg-amber-500/10 text-xs text-amber-200 flex items-center justify-between gap-3">
          <span>Switching branches and controlling services needs the operator key.</span>
          <button onClick={onRequestAuth} className="px-2.5 py-1 rounded-md bg-slate-800 text-slate-200">Masukkan key</button>
        </div>
      )}
      <RepoReadinessPanel resourceId={repo.id} branches={st.branches?.branches ?? []} hasOperatorToken={hasOperatorToken} />
      {st.error && <div className="text-xs text-rose-300" role="alert">{st.error}</div>}
      {st.message && <div className="text-xs text-emerald-300" role="status">{st.message}</div>}

      <section className="rounded-xl border border-slate-800 bg-slate-900/50 p-5 space-y-3">
        <h2 className="text-sm font-semibold text-slate-200">Layer</h2>
        <RepoLayerPicker resourceId={repo.id} hasOperatorToken={hasOperatorToken} />
      </section>

      <section className="rounded-xl border border-slate-800 bg-slate-900/50 p-5 space-y-3">
        <h2 className="text-sm font-semibold text-slate-200">Branch</h2>
        <div className="text-xs text-slate-400">
          Now on <span className="font-mono text-slate-200">{st.branches?.current ?? 'detached'}</span>
          {dirty && <span className="text-amber-300"> · {st.branches?.changed_files} file(s) with uncommitted changes</span>}
        </div>
        {dirty && (
          <div className="text-xs text-amber-300">
            Commit or stash your changes first. Cockpit will never discard them.
          </div>
        )}
        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label={`Branch for ${repo.canonical_name}`}
            value={st.selected ?? ''}
            onChange={(e) => m.patch({ selected: e.target.value })}
            disabled={isBusy || !st.branches}
            className="bg-slate-900 border border-slate-700 rounded-md px-2.5 py-1.5 text-xs text-slate-200 min-w-[16rem]"
          >
            {(st.branches?.branches ?? []).map((b) => (
              <option key={b} value={b}>{b}</option>
            ))}
          </select>
          <button
            onClick={() => void m.switchBranch()}
            disabled={!canSwitch}
            className="px-3 py-1.5 rounded-md text-xs font-semibold bg-blue-600 hover:bg-blue-500 text-white disabled:opacity-40"
          >
            {st.busy === 'checkout' ? 'Switching…' : 'Switch branch'}
          </button>
        </div>
      </section>

      <section className="rounded-xl border border-slate-800 bg-slate-900/50 p-5 space-y-3">
        <h2 className="text-sm font-semibold text-slate-200">Service</h2>
        {!st.services ? (
          <div className="text-xs text-slate-500">Loading…</div>
        ) : !service ? (
          <div className="text-xs text-slate-500">This repo has no linked service yet.</div>
        ) : (
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-xs text-slate-300 font-mono">{service.canonical_name}</span>
            {(['start', 'stop', 'restart'] as const).map((action) => (
              <button
                key={action}
                onClick={() => void m.serviceAction(service, action)}
                disabled={!hasOperatorToken || isBusy}
                className="px-3 py-1.5 rounded-md text-xs bg-slate-800 hover:bg-slate-700 text-slate-200 disabled:opacity-40"
              >
                {action === 'start' ? 'Start' : action === 'stop' ? 'Stop' : 'Restart'}
              </button>
            ))}
          </div>
        )}
      </section>
    </div>
  );
};

/** Case-insensitive: every word in the query must appear in the name or the path. */
export function matchesRepoQuery(repo: ResourceItem, query: string): boolean {
  const haystack = `${repo.canonical_name} ${repo.physical_path ?? ''}`.toLowerCase();
  return query
    .trim()
    .toLowerCase()
    .split(/\s+/)
    .filter(Boolean)
    .every((word) => haystack.includes(word));
}

/** Repositories: a grid of cards with quick actions; "Open" opens one repo's page. */
export const RepoControlView: React.FC<RepoControlViewProps> = ({
  repos,
  hasOperatorToken,
  onRequestAuth,
  onReposChanged,
  onCreateWorkspace,
}) => {
  const [openId, setOpenId] = useState<string | null>(null);
  const [query, setQuery] = useState('');
  const [sort, setSort] = useState<RepoSort>('name');
  const [usage, setUsage] = useState<Usage>(() => loadRepoUsage());
  // undefined = still checking; folders that are not Git checkouts are not shown at all.
  const [gitIds, setGitIds] = useState<Set<string> | undefined>(undefined);
  const opened = repos.find((r) => r.id === openId);

  useEffect(() => {
    let cancelled = false;
    repoApi
      .gitCheckoutIds()
      .then((res) => {
        if (!cancelled) setGitIds(new Set(Array.isArray(res?.ids) ? res.ids : repos.map((r) => r.id)));
      })
      .catch(() => !cancelled && setGitIds(new Set(repos.map((r) => r.id))));
    return () => {
      cancelled = true;
    };
    // The checkout set changes only when repositories are registered, not on every render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [repos.length]);

  const visible = useMemo(
    () => (gitIds ? sortRepos(repos.filter((r) => gitIds.has(r.id) && matchesRepoQuery(r, query)), sort, usage) : []),
    [repos, gitIds, query, sort, usage],
  );

  const open = (id: string) => {
    setUsage((cur) => recordRepoOpened(cur, id));
    setOpenId(id);
  };

  if (opened) {
    return (
      <RepoDetail repo={opened} hasOperatorToken={hasOperatorToken} onRequestAuth={onRequestAuth} onBack={() => setOpenId(null)} />
    );
  }

  return (
    // Fixed-height page: the title, sort and search stay put; only the card grid scrolls.
    <div className="h-full min-h-0 flex flex-col gap-4" data-testid="repo-control">
      <div className="shrink-0 flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-slate-100">Repositories</h1>
          <p className="text-xs text-slate-400 mt-1">
            Changes to repos are never automatic. A branch switch only runs when you press its button.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
        <select
          aria-label="Sort repositories"
          value={sort}
          onChange={(e) => setSort(e.target.value as RepoSort)}
          className="bg-slate-900 border border-slate-700 rounded-md px-2 py-1.5 text-xs text-slate-200"
        >
          <option value="name">Nama (A–Z)</option>
          <option value="recent">Terakhir dibuka</option>
          <option value="frequent">Paling sering dibuka</option>
        </select>
        <RepoProvisionPanel onChanged={() => onReposChanged?.()} onCreateWorkspace={() => onCreateWorkspace?.()} />
        <label className="relative w-72 max-w-full">
          <Search className="w-3.5 h-3.5 text-slate-500 absolute left-2.5 top-1/2 -translate-y-1/2" />
          <input
            type="search"
            aria-label="Search repositories"
            placeholder="Search name or path…"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            className="w-full bg-slate-900 border border-slate-700 rounded-md pl-8 pr-2.5 py-1.5 text-xs text-slate-200"
          />
        </label>
        </div>
      </div>
      {gitIds === undefined && <div className="text-xs text-slate-500">Memeriksa repository…</div>}
      {gitIds !== undefined && visible.length === 0 && (
        <div className="text-xs text-slate-500">
          {query ? `No repos match “${query}”.` : 'No git repositories registered yet.'}
        </div>
      )}
      <div className="flex-1 min-h-0 overflow-y-auto pr-1">
      <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4 pb-6">
        {visible.map((r) => (
          <RepoCard
            key={r.id}
            repo={r}
            hasOperatorToken={hasOperatorToken}
            onRequestAuth={onRequestAuth}
            onOpen={() => open(r.id)}
          />
        ))}
      </div>
      </div>
    </div>
  );
};
