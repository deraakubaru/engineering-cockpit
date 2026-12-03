import React from 'react';
import { Activity, ArrowRight, GitBranch, Server, Wrench } from 'lucide-react';
import { ActionableOverviewPanels, OverviewTopMetrics } from '../components/OverviewPanels';
import { HealthBadge } from '../shell/StatusBadges';
import type { NavDomain, ResourceItem } from '../shell/types';

export interface OverviewViewProps {
  overview: any;
  sessions: any[];
  onOpenDetail: (resourceId: string) => void;
  onQuickInspect: (resourceId: string) => void;
  onNavigate: (domain: NavDomain) => void;
  onOpenRegistry: (category: string) => void;
}

/** Hybrid home experience: engineering overview (ADR-001, ADR-002, ADR-026). */
export const OverviewView: React.FC<OverviewViewProps> = ({
  overview,
  sessions,
  onOpenDetail,
  onQuickInspect,
  onNavigate,
  onOpenRegistry,
}) => (
  <div className="space-y-6">
    <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
      <div>
        <h1 className="text-xl font-bold text-slate-100 flex items-center gap-2.5">
          Engineering Ecosystem Overview
          <HealthBadge status={overview.workspace_health} />
        </h1>
        <p className="text-xs text-slate-400 mt-1">
          Global visibility across registered repositories, local host resources, active ports, and uncommitted changes
          (ADR-002 & ADR-026).
        </p>
      </div>
    </div>

    <OverviewTopMetrics
      overview={overview}
      onOpenRepositories={() => onOpenRegistry('REPOSITORY')}
      onOpenRuntime={() => onNavigate('RUNTIME')}
      onOpenAlerts={() => onNavigate('OBSERVABILITY')}
    />

    {/* Toolchain Split Alert Banner (from the firstofall.html discovery audit) */}
    {overview.toolchains?.php?.split_detected && (
      <div className="p-3.5 rounded-xl bg-blue-950/40 border border-blue-500/30 flex items-center justify-between text-xs">
        <div className="flex items-center gap-3">
          <Wrench className="w-4 h-4 text-blue-400 shrink-0" />
          <div>
            <span className="font-semibold text-blue-200">Toolchain Guard Active (ADR-049):</span>{' '}
            <span className="text-slate-300">
              Detected Windows PATH PHP split (`{overview.toolchains.php.system_path_binary}`). Cockpit automatically
              routed PHP/Laravel resources to{' '}
              <code className="px-1.5 py-0.5 rounded bg-slate-900 text-emerald-300">
                {overview.toolchains.php.preferred_binary}
              </code>{' '}
              with `pdo_sqlite` & `curl`.
            </span>
          </div>
        </div>
      </div>
    )}

    <ActionableOverviewPanels
      overview={overview}
      sessions={sessions}
      onOpenDetail={onOpenDetail}
      onQuickInspect={onQuickInspect}
      onNavigateAlerts={() => onNavigate('OBSERVABILITY')}
      onNavigateRuntime={() => onNavigate('RUNTIME')}
      onNavigateSessions={() => onNavigate('SESSIONS')}
    />

    <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
      {/* Repositories Requiring Attention (Uncommitted Changes) */}
      <div className="lg:col-span-2 rounded-xl bg-slate-900/60 border border-slate-800 p-4 space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-semibold text-slate-200 flex items-center gap-2">
            <GitBranch className="w-4 h-4 text-amber-400" />
            Repositories with Uncommitted Working Tree Changes ({overview.attention_repositories.length})
          </h2>
          <button
            onClick={() => onOpenRegistry('REPOSITORY')}
            className="text-xs text-blue-400 hover:underline flex items-center gap-1"
          >
            View all <ArrowRight className="w-3 h-3" />
          </button>
        </div>

        <div className="divide-y divide-slate-800/80">
          {overview.attention_repositories.map((repo: ResourceItem) => (
            <div key={repo.id} className="py-2.5 flex items-center justify-between gap-4 text-xs">
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <button
                    onClick={() => onOpenDetail(repo.id)}
                    className="font-semibold text-slate-100 hover:text-blue-400 transition truncate"
                  >
                    {repo.canonical_name}
                  </button>
                  <span className="px-2 py-0.5 rounded bg-slate-800 text-slate-300 font-mono text-[11px]">
                    {repo.state_summary?.branch || 'main'}
                  </span>
                  {(repo.metadata?.frameworks || []).map((fw: string) => (
                    <span key={fw} className="px-1.5 py-0.5 rounded bg-blue-500/10 text-blue-300 text-[10px]">
                      {fw}
                    </span>
                  ))}
                </div>
                <div className="text-slate-400 text-[11px] mt-0.5 truncate">
                  {repo.state_summary?.last_commit?.subject || repo.physical_path}
                </div>
              </div>

              <div className="flex items-center gap-2 shrink-0">
                <span className="px-2 py-0.5 rounded bg-amber-500/15 text-amber-300 border border-amber-500/30">
                  {repo.state_summary?.counts?.modified || 0}M · {repo.state_summary?.counts?.untracked || 0}U
                </span>
                <button
                  onClick={() => onQuickInspect(repo.id)}
                  className="px-2.5 py-1 rounded bg-slate-800 hover:bg-slate-700 text-slate-200"
                >
                  Quick Inspect
                </button>
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* Active Listening Ports & Recent Events */}
      <div className="space-y-6">
        <div className="rounded-xl bg-slate-900/60 border border-slate-800 p-4 space-y-3">
          <h2 className="text-sm font-semibold text-slate-200 flex items-center gap-2">
            <Server className="w-4 h-4 text-emerald-400" />
            Active Local Dev Ports ({overview.listening_ports.length})
          </h2>
          <div className="space-y-2">
            {overview.listening_ports.length === 0 ? (
              <div className="text-xs text-slate-500">No active dev ports detected</div>
            ) : (
              overview.listening_ports.map((p: any) => (
                <div
                  key={p.port}
                  className="p-2.5 rounded-lg bg-slate-950/80 border border-slate-800 flex items-center justify-between text-xs"
                >
                  <div>
                    <div className="font-mono font-semibold text-emerald-400">
                      :{p.port} <span className="font-sans font-normal text-slate-300">({p.process_name})</span>
                    </div>
                    <div className="text-[11px] text-slate-400">{p.known_role}</div>
                  </div>
                  <span className="text-[10px] px-2 py-0.5 rounded bg-slate-800 text-slate-400">PID {p.pid || 'N/A'}</span>
                </div>
              ))
            )}
          </div>
        </div>

        <div className="rounded-xl bg-slate-900/60 border border-slate-800 p-4 space-y-3">
          <h2 className="text-sm font-semibold text-slate-200 flex items-center gap-2">
            <Activity className="w-4 h-4 text-blue-400" />
            Recent Engineering Events
          </h2>
          <div className="space-y-2 max-h-60 overflow-y-auto pr-1">
            {overview.recent_events.map((ev: any) => (
              <div key={ev.id} className="p-2 rounded-lg bg-slate-950/60 border border-slate-800/80 text-xs">
                <div className="text-slate-200">{ev.summary}</div>
                <div className="text-[10px] text-slate-500 mt-0.5">
                  {ev.event_type} · {new Date(ev.occurred_at).toLocaleTimeString()}
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  </div>
);
