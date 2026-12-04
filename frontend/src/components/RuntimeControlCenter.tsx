import React, { useEffect, useMemo, useState, useCallback } from 'react';
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  Cpu,
  Database,
  Play,
  RefreshCw,
  RotateCcw,
  Server,
  ShieldAlert,
  ShieldCheck,
  Square,
  Stethoscope,
  Terminal,
  Wrench,
  X,
} from 'lucide-react';
import { apiGet, apiPost } from '../lib/api';

interface RuntimeControlCenterProps {
  onSelectResource: (resourceId: string) => void;
  onOpenLogsForResource?: (canonicalName: string) => void;
  showToast: (text: string, kind?: 'info' | 'warn' | 'error') => void;
}

/** Every word of the query must appear somewhere in the row (name, type, port, PID, status, ownership). */
export function matchesLedgerQuery(svc: any, query: string): boolean {
  const haystack = [
    svc.canonical_name,
    svc.resource_type,
    svc.health_status,
    svc.ownership_mode,
    svc.active_port,
    svc.active_pid,
    svc.metadata?.default_port,
  ]
    .filter((v) => v !== null && v !== undefined)
    .join(' ')
    .toLowerCase();
  return query.trim().toLowerCase().split(/\s+/).filter(Boolean).every((w) => haystack.includes(w));
}

export const RuntimeControlCenter: React.FC<RuntimeControlCenterProps> = ({
  onSelectResource,
  onOpenLogsForResource,
  showToast,
}) => {
  const [profiles, setProfiles] = useState<any[]>([]);
  const [healthcheck, setHealthcheck] = useState<any | null>(null);
  const [services, setServices] = useState<any[]>([]);
  const [ledgerQuery, setLedgerQuery] = useState('');
  const visibleLedger = useMemo(() => services.filter((svc) => matchesLedgerQuery(svc, ledgerQuery)), [services, ledgerQuery]);
  const [loading, setLoading] = useState<boolean>(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [triageData, setTriageData] = useState<any | null>(null);
  const [confirmStopModal, setConfirmStopModal] = useState<{
    resource: any;
    action: 'stop' | 'restart';
    allowExternalOverride: boolean;
  } | null>(null);

  const loadRuntimeData = useCallback(async () => {
    setLoading(true);
    try {
      const [profs, hc, allRes] = await Promise.all([
        apiGet<any[]>('/runtime/profiles'),
        apiGet<any>('/runtime/healthcheck'),
        apiGet<any[]>('/registry/resources'),
      ]);
      setProfiles(profs || []);
      setHealthcheck(hc);
      const svcAndDb = (allRes || []).filter(
        (r) => r.resource_type === 'SERVICE' || r.resource_type === 'DATABASE'
      );
      setServices(svcAndDb);
    } catch (err: any) {
      showToast(`Failed to load runtime state: ${err.message}`, 'error');
    } finally {
      setLoading(false);
    }
  }, [showToast]);

  useEffect(() => {
    loadRuntimeData();
  }, [loadRuntimeData]);

  const handleStartProfile = async (profileId: string) => {
    setBusyId(`prof-start-${profileId}`);
    try {
      const res = await apiPost<any>(`/runtime/profiles/${profileId}/start`, {});
      const startedCount = (res.results || []).filter(
        (r: any) => r.status === 'STARTED' || r.status === 'ALREADY_RUNNING'
      ).length;
      showToast(
        `Profile '${res.profile_name}' launched (${startedCount}/${(res.results || []).length} services ready)`,
        'info'
      );
      await loadRuntimeData();
    } catch (err: any) {
      showToast(`Profile start failed: ${err.message}`, 'error');
    } finally {
      setBusyId(null);
    }
  };

  const handleStopProfile = async (profileId: string) => {
    setBusyId(`prof-stop-${profileId}`);
    try {
      const res = await apiPost<any>(`/runtime/profiles/${profileId}/stop?confirmed=true`, {});
      showToast(`Stopped managed services in profile '${res.profile_name}'`, 'warn');
      await loadRuntimeData();
    } catch (err: any) {
      showToast(`Profile stop failed: ${err.message}`, 'error');
    } finally {
      setBusyId(null);
    }
  };

  const handleStartService = async (res: any) => {
    setBusyId(`svc-start-${res.id}`);
    try {
      const out = await apiPost<any>(`/runtime/services/${res.id}/start`, {});
      showToast(out.message || `Started ${res.canonical_name}`, 'info');
      await loadRuntimeData();
    } catch (err: any) {
      showToast(`Start failed for ${res.canonical_name}: ${err.message}`, 'error');
    } finally {
      setBusyId(null);
    }
  };

  const handleExecuteStopOrRestart = async () => {
    if (!confirmStopModal) return;
    const { resource, action, allowExternalOverride } = confirmStopModal;
    setBusyId(`svc-${action}-${resource.id}`);
    try {
      const url = `/runtime/services/${resource.id}/${action}?confirmed=true&allow_external_override=${allowExternalOverride}`;
      const out = await apiPost<any>(url, {});
      if (out.status === 'BLOCKED') {
        showToast(out.message || 'Blocked by ADR-029 Process Ownership Protection', 'error');
      } else {
        showToast(out.message || `${action.toUpperCase()} completed for ${resource.canonical_name}`, 'info');
      }
      setConfirmStopModal(null);
      await loadRuntimeData();
    } catch (err: any) {
      showToast(`${action} failed: ${err.message}`, 'error');
    } finally {
      setBusyId(null);
    }
  };

  const handleOpenTriage = async (resourceId: string) => {
    setBusyId(`triage-${resourceId}`);
    try {
      const data = await apiGet<any>(`/runtime/triage/${resourceId}`);
      setTriageData(data);
    } catch (err: any) {
      showToast(`Failed to run crash triage: ${err.message}`, 'error');
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div className="space-y-6">
      {/* Header Banner */}
      <div className="bg-slate-900/90 border border-slate-800 rounded-xl p-5 flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2.5">
            <Server className="w-5 h-5 text-cyan-400" />
            <h2 className="text-lg font-bold text-white">
              Runtime & Sandbox Control Center
            </h2>
            <span className="px-2 py-0.5 text-[11px] font-mono rounded bg-cyan-500/10 text-cyan-300 border border-cyan-500/30">
              ADR-021 · ADR-029 · ADR-049 · ADR-052
            </span>
          </div>
          <p className="text-xs text-slate-400 mt-1">
            Selective Sandbox Profiles for Core i3-1115G4 / 12 GB RAM budget · Laragon PHP 8.3.30 explicit binary resolution · Managed vs. Observed External Process ownership safety gate.
          </p>
        </div>
        <div className="flex items-center gap-2.5">
          <button
            onClick={loadRuntimeData}
            disabled={loading}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs font-medium text-slate-200 border border-slate-700 transition"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin text-cyan-400' : ''}`} />
            Refresh & Probe Health
          </button>
        </div>
      </div>

      {/* Section 1: Selective Runtime Profiles (ADR-029) */}
      <div>
        <div className="flex items-center justify-between mb-3">
          <h3 className="text-xs font-bold uppercase tracking-wider text-slate-400 flex items-center gap-2">
            <Cpu className="w-4 h-4 text-emerald-400" />
            Selective Runtime Profiles (Hardware-Safe Orchestration)
          </h3>
          <span className="text-[11px] text-slate-400">
            Replaces booting all 13 services at once (~1.2 GB RAM) with targeted ~195 MB domain stacks
          </span>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
          {profiles.map((prof) => {
            const isStarting = busyId === `prof-start-${prof.id}`;
            const isStopping = busyId === `prof-stop-${prof.id}`;
            return (
              <div
                key={prof.id}
                className="bg-slate-900/80 border border-slate-800 rounded-xl p-4 flex flex-col justify-between hover:border-slate-700 transition"
              >
                <div>
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <h4 className="text-sm font-semibold text-white">{prof.name}</h4>
                      <span className="text-[11px] font-mono text-slate-400">{prof.id}</span>
                    </div>
                    <div className="flex items-center gap-1.5">
                      <span className="px-2 py-0.5 text-[10px] font-mono rounded bg-slate-800 text-slate-300 border border-slate-700">
                        ~{prof.estimated_ram_mb} MB
                      </span>
                      <span
                        className={`px-2 py-0.5 text-[10px] font-bold rounded border ${
                          prof.status === 'ACTIVE'
                            ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30'
                            : prof.status === 'PARTIAL'
                            ? 'bg-amber-500/15 text-amber-300 border-amber-500/30'
                            : 'bg-slate-800 text-slate-400 border-slate-700'
                        }`}
                      >
                        {prof.status} ({prof.running_ports_count}/{prof.total_ports_count})
                      </span>
                    </div>
                  </div>
                  <p className="text-xs text-slate-400 mt-2 leading-relaxed">{prof.description}</p>

                  {/* Port pills */}
                  <div className="flex flex-wrap gap-1.5 mt-3">
                    {(prof.port_details || []).map((pd: any) => (
                      <span
                        key={pd.port}
                        className={`px-2 py-0.5 text-[11px] font-mono rounded flex items-center gap-1 border ${
                          pd.running
                            ? 'bg-emerald-500/10 text-emerald-300 border-emerald-500/30'
                            : 'bg-slate-800/80 text-slate-400 border-slate-700/70'
                        }`}
                      >
                        <span
                          className={`w-1.5 h-1.5 rounded-full ${
                            pd.running ? 'bg-emerald-400' : 'bg-slate-500'
                          }`}
                        />
                        :{pd.port}
                        {pd.running && pd.ownership_mode === 'MANAGED' && (
                          <span className="text-[9px] text-cyan-300 ml-0.5">[M]</span>
                        )}
                      </span>
                    ))}
                  </div>
                </div>

                <div className="flex items-center gap-2 mt-4 pt-3 border-t border-slate-800/80">
                  <button
                    onClick={() => handleStartProfile(prof.id)}
                    disabled={isStarting || isStopping}
                    className="flex-1 flex items-center justify-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-600/20 hover:bg-emerald-600/30 text-emerald-300 border border-emerald-500/30 text-xs font-medium transition disabled:opacity-50"
                  >
                    <Play className="w-3.5 h-3.5" />
                    {isStarting ? 'Starting...' : 'Start Profile'}
                  </button>
                  <button
                    onClick={() => handleStopProfile(prof.id)}
                    disabled={isStarting || isStopping || prof.running_ports_count === 0}
                    className="flex items-center justify-center gap-1.5 px-3 py-1.5 rounded-lg bg-rose-500/10 hover:bg-rose-500/20 text-rose-300 border border-rose-500/30 text-xs font-medium transition disabled:opacity-40"
                  >
                    <Square className="w-3.5 h-3.5" />
                    {isStopping ? 'Stopping...' : 'Stop'}
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      </div>

      {/* Section 2: Live Sandbox Healthcheck Matrix (Native replacement for healthcheck-sandbox.ps1) */}
      {healthcheck && (
        <div className="bg-slate-900/85 border border-slate-800 rounded-xl p-4">
          <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
            <div className="flex items-center gap-2">
              <Activity className="w-4 h-4 text-cyan-400" />
              <h3 className="text-xs font-bold uppercase tracking-wider text-slate-300">
                Sandbox Infrastructure & HTTP Probe Matrix
              </h3>
            </div>
            <span
              className={`px-2.5 py-0.5 text-xs font-semibold rounded-full border ${
                healthcheck.sandbox_ready
                  ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30'
                  : 'bg-amber-500/15 text-amber-300 border-amber-500/30'
              }`}
            >
              {healthcheck.sandbox_ready
                ? 'SANDBOX CORE READY (:3306 + :8090 Healthy)'
                : 'SANDBOX CORE STANDBY / PARTIAL'}
            </span>
          </div>

          {/* Core Infra Row */}
          <div className="grid grid-cols-1 md:grid-cols-3 gap-3 mb-4">
            {[
              {
                label: 'Laragon MySQL 8.4 (:3306)',
                info: healthcheck.infrastructure?.mysql_3306,
                sub: '7 sandbox_* schemas',
              },
              {
                label: 'Laragon Redis 5.0 (:6379)',
                info: healthcheck.infrastructure?.redis_6379,
                sub: 'Cache & Queue Broker',
              },
              {
                label: 'Mock API Gateway (:8090/health)',
                info: healthcheck.infrastructure?.mock_gateway_8090,
                sub: healthcheck.infrastructure?.mock_gateway_8090?.http_probe?.ok
                  ? `HTTP 200 (${healthcheck.infrastructure.mock_gateway_8090.http_probe.latency_ms}ms)`
                  : 'Fallback Mock Router',
              },
            ].map((item, idx) => (
              <div
                key={idx}
                className="p-3 rounded-lg bg-slate-950/70 border border-slate-800 flex items-center justify-between"
              >
                <div>
                  <div className="text-xs font-semibold text-slate-200">{item.label}</div>
                  <div className="text-[11px] text-slate-400 mt-0.5">{item.sub}</div>
                </div>
                <div className="text-right">
                  <span
                    className={`px-2 py-0.5 text-[10px] font-bold rounded border ${
                      item.info?.running
                        ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30'
                        : 'bg-slate-800 text-slate-400 border-slate-700'
                    }`}
                  >
                    {item.info?.running ? `ONLINE (PID ${item.info.pid})` : 'OFFLINE'}
                  </span>
                  {item.info?.ownership_mode && item.info?.running && (
                    <div className="text-[10px] font-mono text-cyan-300 mt-1">
                      {item.info.ownership_mode}
                    </div>
                  )}
                </div>
              </div>
            ))}
          </div>

          {/* Application Backends HTTP /up Probe Grid */}
          <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-2.5">
            {(healthcheck.services || []).map((svc: any) => (
              <div
                key={svc.port}
                className="p-2.5 rounded-lg bg-slate-950/50 border border-slate-800/90 flex flex-col justify-between"
              >
                <div className="flex items-center justify-between">
                  <span className="text-[11px] font-mono font-bold text-cyan-300">:{svc.port}</span>
                  <span
                    className={`w-2 h-2 rounded-full ${
                      svc.running && svc.http_ok
                        ? 'bg-emerald-400'
                        : svc.running
                        ? 'bg-amber-400'
                        : 'bg-slate-600'
                    }`}
                  />
                </div>
                <div className="text-xs font-medium text-slate-200 truncate mt-1" title={svc.name}>
                  {svc.name}
                </div>
                <div className="text-[10px] text-slate-400 mt-1 truncate" title={svc.detail}>
                  {svc.running
                    ? `${svc.ownership_mode} · ${svc.latency_ms ?? 0}ms`
                    : 'Idle (Mock :8090)'}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Section 3: Managed vs Observed External Process Ownership Table */}
      <div className="bg-slate-900/85 border border-slate-800 rounded-xl overflow-hidden">
        <div className="px-4 py-3 border-b border-slate-800 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <ShieldCheck className="w-4 h-4 text-emerald-400" />
            <h3 className="text-xs font-bold uppercase tracking-wider text-slate-200">
              Service & Daemon Process Ownership Ledger (ADR-029)
            </h3>
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <input
              type="search"
              aria-label="Search services or daemons"
              placeholder="Search name, port, PID, status…"
              value={ledgerQuery}
              onChange={(e) => setLedgerQuery(e.target.value)}
              className="bg-slate-950 border border-slate-700 rounded-md px-2.5 py-1 text-xs text-slate-200 w-64 max-w-full"
            />
            <span className="text-[11px] text-slate-400">
              Cockpit-spawned processes are tagged <code className="text-cyan-300">MANAGED</code> · External processes are protected by <code className="text-amber-300">OBSERVED_EXTERNAL</code> safety gate
            </span>
          </div>
        </div>

        <div className="overflow-auto max-h-[28rem]">
          <table className="w-full text-left border-collapse">
            <thead className="sticky top-0 z-10">
              <tr className="border-b border-slate-800 text-[11px] font-semibold uppercase text-slate-400 bg-slate-950">
                <th className="py-2.5 px-4">Service / Daemon</th>
                <th className="py-2.5 px-3">Type</th>
                <th className="py-2.5 px-3">Port / PID</th>
                <th className="py-2.5 px-3">Health</th>
                <th className="py-2.5 px-3">Ownership Mode (ADR-029)</th>
                <th className="py-2.5 px-4 text-right">Runtime Actions & Triage</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/60 text-xs">
              {visibleLedger.map((svc) => {
                const port =
                  svc.active_port || svc.metadata?.default_port || svc.metadata?.port || null;
                const isRunning = svc.health_status === 'HEALTHY' || Boolean(svc.active_pid);
                const isBusy =
                  busyId === `svc-start-${svc.id}` ||
                  busyId === `svc-stop-${svc.id}` ||
                  busyId === `svc-restart-${svc.id}`;

                return (
                  <tr key={svc.id} className="hover:bg-slate-800/30 transition">
                    <td className="py-2.5 px-4">
                      <button
                        onClick={() => onSelectResource(svc.id)}
                        className="font-semibold text-slate-100 hover:text-cyan-300 text-left transition"
                      >
                        {svc.canonical_name}
                      </button>
                      {svc.physical_path && (
                        <div className="text-[10px] font-mono text-slate-500 truncate max-w-xs">
                          {svc.physical_path}
                        </div>
                      )}
                    </td>
                    <td className="py-2.5 px-3">
                      <span className="px-2 py-0.5 text-[10px] font-mono rounded bg-slate-800 text-slate-300">
                        {svc.resource_type}
                      </span>
                    </td>
                    <td className="py-2.5 px-3 font-mono text-xs">
                      {port ? <span className="text-cyan-300">:{port}</span> : '—'}
                      {svc.active_pid && (
                        <span className="text-slate-400 ml-1.5">(PID {svc.active_pid})</span>
                      )}
                    </td>
                    <td className="py-2.5 px-3">
                      <span
                        className={`px-2 py-0.5 text-[10px] font-bold rounded border ${
                          svc.health_status === 'HEALTHY'
                            ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30'
                            : svc.health_status === 'WARNING'
                            ? 'bg-amber-500/15 text-amber-300 border-amber-500/30'
                            : 'bg-slate-800 text-slate-400 border-slate-700'
                        }`}
                      >
                        {svc.health_status}
                      </span>
                    </td>
                    <td className="py-2.5 px-3">
                      <span
                        className={`px-2 py-0.5 text-[10px] font-mono font-semibold rounded border ${
                          svc.ownership_mode === 'MANAGED'
                            ? 'bg-cyan-500/15 text-cyan-300 border-cyan-500/30'
                            : svc.ownership_mode === 'OBSERVED_EXTERNAL'
                            ? 'bg-amber-500/15 text-amber-300 border-amber-500/30'
                            : 'bg-slate-800/80 text-slate-400 border-slate-700'
                        }`}
                      >
                        {svc.ownership_mode}
                      </span>
                    </td>
                    <td className="py-2.5 px-4 text-right">
                      <div className="flex items-center justify-end gap-1.5">
                        {!isRunning ? (
                          <button
                            onClick={() => handleStartService(svc)}
                            disabled={isBusy}
                            className="flex items-center gap-1 px-2.5 py-1 rounded bg-emerald-600/20 hover:bg-emerald-600/30 text-emerald-300 border border-emerald-500/30 text-[11px] font-medium transition disabled:opacity-40"
                          >
                            <Play className="w-3 h-3" />
                            Start
                          </button>
                        ) : (
                          <>
                            <button
                              onClick={() =>
                                setConfirmStopModal({
                                  resource: svc,
                                  action: 'restart',
                                  allowExternalOverride: false,
                                })
                              }
                              disabled={isBusy}
                              className="flex items-center gap-1 px-2 py-1 rounded bg-amber-500/15 hover:bg-amber-500/25 text-amber-300 border border-amber-500/30 text-[11px] font-medium transition"
                            >
                              <RotateCcw className="w-3 h-3" />
                              Restart
                            </button>
                            <button
                              onClick={() =>
                                setConfirmStopModal({
                                  resource: svc,
                                  action: 'stop',
                                  allowExternalOverride: false,
                                })
                              }
                              disabled={isBusy}
                              className="flex items-center gap-1 px-2 py-1 rounded bg-rose-500/15 hover:bg-rose-500/25 text-rose-300 border border-rose-500/30 text-[11px] font-medium transition"
                            >
                              <Square className="w-3 h-3" />
                              Stop
                            </button>
                          </>
                        )}

                        <button
                          onClick={() => handleOpenTriage(svc.id)}
                          className="flex items-center gap-1 px-2 py-1 rounded bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 text-[11px] transition"
                          title="Run 5-Step Local Crash Triage & Recovery Checklist (ADR-052)"
                        >
                          <Stethoscope className="w-3 h-3 text-cyan-400" />
                          Triage
                        </button>

                        {onOpenLogsForResource && (
                          <button
                            onClick={() => onOpenLogsForResource(svc.canonical_name)}
                            className="flex items-center gap-1 px-2 py-1 rounded bg-slate-800 hover:bg-slate-700 text-slate-300 border border-slate-700 text-[11px] transition"
                            title="Open Live Log Stream"
                          >
                            <Terminal className="w-3 h-3 text-emerald-400" />
                            Logs
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>

      {/* Modal 1: ADR-021 CONFIRMED & ADR-029 Ownership Stop/Restart Confirmation */}
      {confirmStopModal && (
        <div className="fixed inset-0 z-50 bg-black/70 flex items-center justify-center p-4">
          <div className="bg-slate-900 border border-slate-700 rounded-xl max-w-md w-full p-5 space-y-4 shadow-2xl">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <ShieldAlert className="w-5 h-5 text-amber-400" />
                <h4 className="text-sm font-bold text-white uppercase">
                  Confirm Service {confirmStopModal.action} (ADR-021 Gate)
                </h4>
              </div>
              <button
                onClick={() => setConfirmStopModal(null)}
                className="text-slate-400 hover:text-white"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="text-xs text-slate-300 space-y-2">
              <p>
                Target Resource:{' '}
                <span className="font-mono font-semibold text-white">
                  {confirmStopModal.resource.canonical_name}
                </span>
              </p>
              <p>
                Active PID:{' '}
                <span className="font-mono text-cyan-300">
                  {confirmStopModal.resource.active_pid ?? 'None'}
                </span>{' '}
                · Ownership:{' '}
                <span className="font-mono font-semibold text-amber-300">
                  {confirmStopModal.resource.ownership_mode}
                </span>
              </p>

              {confirmStopModal.resource.ownership_mode === 'OBSERVED_EXTERNAL' && (
                <div className="p-3 rounded-lg bg-amber-500/10 border border-amber-500/30 text-amber-200 space-y-2">
                  <div className="font-semibold flex items-center gap-1.5">
                    <AlertTriangle className="w-4 h-4 text-amber-400 shrink-0" />
                    ADR-029 External Process Protection Active
                  </div>
                  <p className="text-[11px] leading-relaxed">
                    This process was not spawned by Engineering Cockpit. By default, stopping an{' '}
                    <code>OBSERVED_EXTERNAL</code> process is blocked to protect external Laragon or IDE daemons.
                  </p>
                  <label className="flex items-center gap-2 pt-1 cursor-pointer text-xs font-medium text-amber-300">
                    <input
                      type="checkbox"
                      checked={confirmStopModal.allowExternalOverride}
                      onChange={(e) =>
                        setConfirmStopModal({
                          ...confirmStopModal,
                          allowExternalOverride: e.target.checked,
                        })
                      }
                      className="rounded border-amber-500"
                    />
                    Explicitly override ADR-029 External Process Protection
                  </label>
                </div>
              )}
            </div>

            <div className="flex items-center justify-end gap-2 pt-2 border-t border-slate-800">
              <button
                onClick={() => setConfirmStopModal(null)}
                className="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs text-slate-300"
              >
                Cancel
              </button>
              <button
                onClick={handleExecuteStopOrRestart}
                className="px-3.5 py-1.5 rounded-lg bg-rose-600 hover:bg-rose-500 text-xs font-semibold text-white"
              >
                Confirm {confirmStopModal.action.toUpperCase()}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Modal 2: ADR-052 Local Crash Triage & 5-Step Quick Recovery Checklist */}
      {triageData && (
        <div className="fixed inset-0 z-50 bg-black/70 flex items-center justify-center p-4">
          <div className="bg-slate-900 border border-slate-700 rounded-xl max-w-2xl w-full p-5 space-y-4 shadow-2xl">
            <div className="flex items-center justify-between border-b border-slate-800 pb-3">
              <div className="flex items-center gap-2">
                <Stethoscope className="w-5 h-5 text-cyan-400" />
                <div>
                  <h4 className="text-sm font-bold text-white">
                    Local Crash Triage & Quick Recovery Checklist (ADR-052)
                  </h4>
                  <p className="text-[11px] font-mono text-slate-400">
                    {triageData.canonical_name} · Port :{triageData.port ?? 'N/A'} · Status:{' '}
                    {triageData.health_status}
                  </p>
                </div>
              </div>
              <button
                onClick={() => setTriageData(null)}
                className="text-slate-400 hover:text-white"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="space-y-2.5 max-h-[65vh] overflow-y-auto pr-1">
              {(triageData.checklist || []).map((item: any, i: number) => (
                <div
                  key={i}
                  className="p-3 rounded-lg bg-slate-950/80 border border-slate-800 space-y-1.5"
                >
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-semibold text-slate-200">{item.step}</span>
                    <span
                      className={`px-2 py-0.5 text-[10px] font-bold rounded border ${
                        item.status === 'PASS'
                          ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30'
                          : item.status === 'WARNING'
                          ? 'bg-amber-500/15 text-amber-300 border-amber-500/30'
                          : 'bg-rose-500/15 text-rose-300 border-rose-500/30'
                      }`}
                    >
                      {item.status}
                    </span>
                  </div>
                  <p className="text-xs text-slate-400">{item.detail}</p>
                  {item.error_excerpts && item.error_excerpts.length > 0 && (
                    <div className="mt-2 p-2 rounded bg-slate-900 border border-rose-500/30 font-mono text-[11px] text-rose-300 space-y-1 overflow-x-auto">
                      {item.error_excerpts.map((line: string, idx: number) => (
                        <div key={idx} className="truncate">
                          {line}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              ))}
            </div>

            <div className="flex items-center justify-end gap-2 pt-2 border-t border-slate-800">
              <button
                onClick={() => setTriageData(null)}
                className="px-3.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs font-medium text-slate-200"
              >
                Close Checklist
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

