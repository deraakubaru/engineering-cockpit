import React from 'react';
import {
  AlertTriangle,
  ArrowRight,
  BellRing,
  CheckCircle2,
  Cpu,
  Eye,
  FolderGit2,
  HardDrive,
  Layers,
  Server,
  ShieldAlert,
  Terminal,
} from 'lucide-react';

interface OverviewTopMetricsProps {
  overview: any;
  onOpenRepositories: () => void;
  onOpenRuntime: () => void;
  onOpenAlerts: () => void;
}

function severityRank(severity?: string): number {
  if (severity === 'CRITICAL') return 0;
  if (severity === 'WARNING') return 1;
  return 2;
}

function severityBadgeClass(severity?: string): string {
  if (severity === 'CRITICAL') return 'bg-rose-500/20 text-rose-300 border-rose-500/40';
  if (severity === 'WARNING') return 'bg-amber-500/20 text-amber-300 border-amber-500/40';
  return 'bg-blue-500/15 text-blue-300 border-blue-500/30';
}

export const OverviewTopMetrics: React.FC<OverviewTopMetricsProps> = ({
  overview,
  onOpenRepositories,
  onOpenRuntime,
  onOpenAlerts,
}) => {
  const counts = overview.counts || {};
  const openAlertsList: any[] = overview.open_alerts || [];
  const criticalCount = openAlertsList.filter((a) => a.severity === 'CRITICAL').length;
  const warningCount = openAlertsList.filter((a) => a.severity === 'WARNING').length;
  const openAlertCount = counts.open_alerts ?? openAlertsList.length;

  return (
    <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
      <div
        onClick={onOpenRepositories}
        className="p-4 rounded-xl bg-slate-900/70 border border-slate-800 hover:border-blue-500/40 cursor-pointer transition"
      >
        <div className="flex items-center justify-between text-xs text-slate-400">
          <span>Git Repositories</span>
          <FolderGit2 className="w-4 h-4 text-blue-400" />
        </div>
        <div className="text-2xl font-bold mt-2 text-slate-100">
          {counts.total_repositories ?? 0}
        </div>
        <div className="text-xs mt-1 flex items-center gap-2">
          <span className="text-emerald-400">{counts.healthy_repositories ?? 0} clean</span>
          <span>·</span>
          <span className="text-amber-300">{counts.dirty_repositories ?? 0} uncommitted</span>
        </div>
      </div>

      <div
        onClick={onOpenRuntime}
        className="p-4 rounded-xl bg-slate-900/70 border border-slate-800 hover:border-emerald-500/40 cursor-pointer transition"
      >
        <div className="flex items-center justify-between text-xs text-slate-400">
          <span>Runtime & Services</span>
          <Server className="w-4 h-4 text-emerald-400" />
        </div>
        <div className="text-2xl font-bold mt-2 text-slate-100">
          {counts.running_services ?? 0}{' '}
          <span className="text-sm font-normal text-slate-400">/ {counts.total_services ?? 0} active</span>
        </div>
        <div className="text-xs text-slate-400 mt-1">
          {counts.listening_dev_ports ?? 0} dev ports · {counts.total_resources ?? 0} total resources
        </div>
      </div>

      <div
        onClick={onOpenAlerts}
        className={`p-4 rounded-xl bg-slate-900/70 border cursor-pointer transition ${
          criticalCount > 0
            ? 'border-rose-500/40 hover:border-rose-400'
            : openAlertCount > 0
            ? 'border-amber-500/40 hover:border-amber-400'
            : 'border-slate-800 hover:border-emerald-500/40'
        }`}
      >
        <div className="flex items-center justify-between text-xs text-slate-400">
          <span>Open Alerts</span>
          <BellRing
            className={`w-4 h-4 ${
              criticalCount > 0
                ? 'text-rose-400'
                : openAlertCount > 0
                ? 'text-amber-400'
                : 'text-emerald-400'
            }`}
          />
        </div>
        <div className="text-2xl font-bold mt-2 text-slate-100">{openAlertCount}</div>
        <div className="text-xs mt-1 text-slate-400 truncate">
          {openAlertCount === 0
            ? 'All monitored checks clear'
            : criticalCount > 0 || warningCount > 0
            ? `${criticalCount} critical · ${warningCount} warning · Triage inbox`
            : 'Click to inspect & triage alerts'}
        </div>
      </div>

      <div className="p-4 rounded-xl bg-slate-900/70 border border-slate-800">
        <div className="flex items-center justify-between text-xs text-slate-400">
          <span>Host CPU, RAM & Guard</span>
          <Cpu className="w-4 h-4 text-cyan-400" />
        </div>
        <div className="text-2xl font-bold mt-2 text-slate-100">
          {overview.host_resources?.memory?.percent ?? 0}% RAM
        </div>
        <div className="text-xs text-slate-400 mt-1 flex items-center justify-between gap-2 truncate">
          <span>
            CPU {overview.host_resources?.cpu?.percent ?? 0}% · {overview.host_resources?.disk?.free_gb ?? 0} GB
          </span>
          <span className="text-emerald-400 font-mono inline-flex items-center gap-1 shrink-0">
            <HardDrive className="w-3 h-3" />
            {overview.toolchains?.php?.split_detected ? 'PHP 8.3.30' : 'Default'}
          </span>
        </div>
      </div>
    </div>
  );
};

interface ActionableOverviewPanelsProps {
  overview: any;
  sessions: any[];
  onOpenDetail: (resourceId: string, initialTab?: string) => void;
  onQuickInspect: (resourceId: string) => void;
  onNavigateAlerts: () => void;
  onNavigateRuntime: () => void;
  onNavigateSessions: () => void;
}

export const ActionableOverviewPanels: React.FC<ActionableOverviewPanelsProps> = ({
  overview,
  sessions,
  onOpenDetail,
  onQuickInspect,
  onNavigateAlerts,
  onNavigateRuntime,
  onNavigateSessions,
}) => {
  const sortedAlerts = [...(overview.open_alerts || [])].sort(
    (a, b) => severityRank(a.severity) - severityRank(b.severity)
  );
  const openCount = overview.counts?.open_alerts ?? sortedAlerts.length;
  const runningServices: any[] = overview.running_services || [];
  const activeSession =
    sessions.find((s) => s.status === 'ACTIVE' || s.status === 'HANDOFF_READY') || sessions[0] || null;

  return (
    <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
      {/* Open Alerts Attention Queue (A3 / ADR-026) */}
      <div className="lg:col-span-2 rounded-xl bg-slate-900/60 border border-slate-800 p-4 space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-semibold text-slate-200 flex items-center gap-2">
            <AlertTriangle className="w-4 h-4 text-amber-400" />
            Open Alerts Attention Queue ({openCount})
          </h2>
          <button
            onClick={onNavigateAlerts}
            className="text-xs text-blue-400 hover:underline flex items-center gap-1"
          >
            Alert Inbox <ArrowRight className="w-3 h-3" />
          </button>
        </div>

        {sortedAlerts.length === 0 ? (
          <div className="p-4 rounded-lg bg-slate-950/60 border border-slate-800 text-xs text-slate-400 flex items-center gap-2">
            <CheckCircle2 className="w-4 h-4 text-emerald-400" />
            <span>No open operational or Git hygiene alerts requiring attention.</span>
          </div>
        ) : (
          <div className="divide-y divide-slate-800/80 max-h-72 overflow-y-auto pr-1">
            {sortedAlerts.map((al: any) => (
              <div key={al.id} className="py-2.5 flex items-center justify-between gap-3 text-xs">
                <div className="min-w-0 space-y-0.5">
                  <div className="flex items-center gap-2 flex-wrap">
                    <span
                      className={`px-1.5 py-0.5 rounded border text-[10px] font-bold ${severityBadgeClass(
                        al.severity
                      )}`}
                    >
                      {al.severity}
                    </span>
                    {al.resource_id ? (
                      <button
                        onClick={() => onOpenDetail(al.resource_id)}
                        className="font-semibold text-slate-100 hover:text-blue-400 transition truncate text-left"
                      >
                        {al.title}
                      </button>
                    ) : (
                      <span className="font-semibold text-slate-100 truncate">{al.title}</span>
                    )}
                    {al.occurrence_count > 1 && (
                      <span className="text-[10px] font-mono text-slate-500">×{al.occurrence_count}</span>
                    )}
                  </div>
                  <div className="text-[11px] text-slate-400 truncate">
                    <span className="font-mono text-slate-500 mr-1.5">{al.rule_code}</span>
                    {al.message}
                  </div>
                </div>

                <div className="flex items-center gap-1.5 shrink-0">
                  {al.resource_id ? (
                    <>
                      <button
                        onClick={() => onQuickInspect(al.resource_id)}
                        className="px-2 py-1 rounded bg-slate-800 hover:bg-slate-700 text-slate-200 inline-flex items-center gap-1"
                        title="Open Quick Inspection Drawer"
                      >
                        <Eye className="w-3 h-3" />
                        Drawer
                      </button>
                      <button
                        onClick={() => onOpenDetail(al.resource_id)}
                        className="px-2 py-1 rounded bg-blue-600/20 hover:bg-blue-600/30 border border-blue-500/30 text-blue-300"
                      >
                        Detail
                      </button>
                    </>
                  ) : (
                    <button
                      onClick={onNavigateAlerts}
                      className="px-2 py-1 rounded bg-slate-800 hover:bg-slate-700 text-slate-200"
                    >
                      Triage
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Right Column: Active Engineering Session + Running Services */}
      <div className="space-y-6">
        {/* Active Engineering Session Card */}
        <div className="rounded-xl bg-slate-900/60 border border-slate-800 p-4 space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-slate-200 flex items-center gap-2">
              <Layers className="w-4 h-4 text-purple-400" />
              Active Engineering Session
            </h2>
            <button
              onClick={onNavigateSessions}
              className="text-xs text-blue-400 hover:underline flex items-center gap-1"
            >
              Sessions <ArrowRight className="w-3 h-3" />
            </button>
          </div>

          {!activeSession ? (
            <div className="p-3 rounded-lg bg-slate-950/70 border border-slate-800 text-xs text-slate-400 space-y-2">
              <div>No active engineering session recorded yet.</div>
              <button
                onClick={onNavigateSessions}
                className="px-2.5 py-1 rounded bg-purple-600/20 hover:bg-purple-600/30 border border-purple-500/30 text-purple-300 text-xs"
              >
                Create Session Handoff →
              </button>
            </div>
          ) : (
            <div className="p-3 rounded-lg bg-slate-950/80 border border-slate-800 space-y-2.5 text-xs">
              <div className="flex items-center justify-between gap-2">
                <span className="font-mono font-bold text-purple-300 truncate">
                  {activeSession.session_code}
                </span>
                <span className="px-2 py-0.5 rounded bg-emerald-500/15 text-emerald-300 border border-emerald-500/30 text-[10px] font-semibold shrink-0">
                  {activeSession.status}
                </span>
              </div>
              <div className="font-medium text-slate-100">{activeSession.title}</div>

              {(activeSession.linked_resources || []).length > 0 && (
                <div className="flex flex-wrap gap-1.5 pt-1">
                  {activeSession.linked_resources.map((lr: any) => (
                    <button
                      key={lr.id}
                      onClick={() => onOpenDetail(lr.id)}
                      className="px-2 py-0.5 rounded bg-slate-900 hover:bg-slate-800 border border-slate-700 text-[11px] text-slate-200 truncate max-w-full"
                    >
                      {lr.canonical_name}
                    </button>
                  ))}
                </div>
              )}

              <button
                onClick={onNavigateSessions}
                className="w-full py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 font-medium text-xs"
              >
                Resume Context & Handoff →
              </button>
            </div>
          )}
        </div>

        {/* Running Services Summary Card */}
        <div className="rounded-xl bg-slate-900/60 border border-slate-800 p-4 space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-slate-200 flex items-center gap-2">
              <Server className="w-4 h-4 text-emerald-400" />
              Running Services ({runningServices.length})
            </h2>
            <button
              onClick={onNavigateRuntime}
              className="text-xs text-blue-400 hover:underline flex items-center gap-1"
            >
              Runtime <ArrowRight className="w-3 h-3" />
            </button>
          </div>

          {runningServices.length === 0 ? (
            <div className="p-3 rounded-lg bg-slate-950/70 border border-slate-800 text-xs text-slate-500">
              No managed or external services reported active.
            </div>
          ) : (
            <div className="space-y-2">
              {runningServices.map((svc: any) => (
                <div
                  key={svc.id}
                  className="p-2.5 rounded-lg bg-slate-950/80 border border-slate-800 space-y-1.5 text-xs"
                >
                  <div className="flex items-center justify-between gap-2">
                    <button
                      onClick={() => onOpenDetail(svc.id)}
                      className="font-semibold text-slate-100 hover:text-blue-400 truncate text-left"
                    >
                      {svc.canonical_name}
                    </button>
                    {svc.ownership_mode === 'OBSERVED_EXTERNAL' ? (
                      <span
                        title="Protected by ADR-029"
                        className="px-1.5 py-0.5 rounded bg-amber-500/15 text-amber-300 border border-amber-500/30 text-[10px] font-mono inline-flex items-center gap-1 shrink-0"
                      >
                        <ShieldAlert className="w-3 h-3" />
                        EXTERNAL
                      </span>
                    ) : (
                      <span className="px-1.5 py-0.5 rounded bg-emerald-500/15 text-emerald-300 border border-emerald-500/30 text-[10px] font-mono shrink-0">
                        {svc.ownership_mode || 'MANAGED'}
                      </span>
                    )}
                  </div>

                  <div className="flex items-center justify-between gap-2 text-[11px] font-mono text-slate-400">
                    <span>
                      {svc.active_port ? `:${svc.active_port} · ` : ''}
                      PID {svc.active_pid ?? 'N/A'}
                    </span>
                    <div className="flex items-center gap-1.5 font-sans">
                      <button
                        onClick={() => onOpenDetail(svc.id, 'Logs')}
                        className="px-2 py-0.5 rounded bg-slate-800 hover:bg-slate-700 text-cyan-300 inline-flex items-center gap-1"
                      >
                        <Terminal className="w-3 h-3" />
                        Logs
                      </button>
                      <button
                        onClick={() => onOpenDetail(svc.id)}
                        className="px-2 py-0.5 rounded bg-slate-800 hover:bg-slate-700 text-slate-200"
                      >
                        Detail
                      </button>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
};

