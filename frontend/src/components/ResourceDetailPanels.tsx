import React, { useCallback, useEffect, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  Bot,
  CheckCircle2,
  Database,
  ExternalLink,
  Eye,
  FileText,
  FlaskConical,
  Lock,
  Network,
  Play,
  RefreshCw,
  RotateCcw,
  Server,
  ShieldAlert,
  ShieldCheck,
  Square,
  Stethoscope,
  Terminal,
  X,
} from 'lucide-react';
import { apiGet, apiPost } from '../lib/api';
import { LiveLogViewer } from './LiveLogViewer';
import { RiskConfirmRequest } from './RiskConfirmationModal';

export interface AllowedActionItem {
  action_name: string;
  label: string;
  risk_level: 'READ_ONLY' | 'SAFE' | 'CONTROLLED' | 'CONFIRMED';
  requires_confirmation: boolean;
  enabled: boolean;
  blocked_reason: string | null;
  endpoint: string;
  method: string;
  body: Record<string, any> | null;
}

export interface ReadOnlyQuickAction {
  action_name: string;
  label: string;
  target_tab: string;
  risk_level: 'READ_ONLY';
}

export interface ResourceAlertItem {
  id: string;
  resource_id: string | null;
  rule_code: string;
  severity: string;
  lifecycle_status: string;
  occurrence_count: number;
  title: string;
  message: string;
  first_triggered_at: string | null;
  last_triggered_at: string | null;
}

export interface ProcessOwnershipInfo {
  mode: string;
  is_external_protected: boolean;
  pid: number | null;
  port: number | null;
  health_status: string;
  telemetry_available: boolean;
  last_checked_at: string | null;
  note: string;
}

function healthBadgeStyle(health?: string): string {
  switch (health) {
    case 'HEALTHY':
      return 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30';
    case 'WARNING':
      return 'bg-amber-500/15 text-amber-300 border-amber-500/30';
    case 'CRITICAL':
      return 'bg-rose-500/15 text-rose-300 border-rose-500/30';
    case 'STOPPED':
      return 'bg-slate-700/60 text-slate-300 border-slate-600';
    default:
      return 'bg-cyan-500/15 text-cyan-300 border-cyan-500/30';
  }
}

function severityBadgeStyle(sev?: string): string {
  switch (sev) {
    case 'CRITICAL':
      return 'bg-rose-500/15 text-rose-300 border-rose-500/30';
    case 'WARNING':
      return 'bg-amber-500/15 text-amber-300 border-amber-500/30';
    default:
      return 'bg-blue-500/15 text-blue-300 border-blue-500/30';
  }
}

export const ResourceAlertsPanel: React.FC<{
  alerts: ResourceAlertItem[];
  compact?: boolean;
}> = ({ alerts, compact = false }) => {
  if (!alerts || alerts.length === 0) {
    return (
      <div className="p-3 rounded-lg bg-slate-950/70 border border-slate-800 text-xs text-slate-400 flex items-center gap-2">
        <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0" />
        <span>No active OPEN or ACKNOWLEDGED alerts scoped to this resource.</span>
      </div>
    );
  }

  return (
    <div className="space-y-2">
      {alerts.map((alert) => (
        <div
          key={alert.id}
          className={`p-3 rounded-lg border space-y-1 ${
            alert.severity === 'CRITICAL'
              ? 'bg-rose-950/20 border-rose-500/30'
              : 'bg-amber-950/20 border-amber-500/30'
          }`}
        >
          <div className="flex items-center justify-between gap-2 flex-wrap">
            <div className="flex items-center gap-2 min-w-0">
              <AlertTriangle
                className={`w-3.5 h-3.5 shrink-0 ${
                  alert.severity === 'CRITICAL' ? 'text-rose-400' : 'text-amber-400'
                }`}
              />
              <span className="text-xs font-semibold text-slate-100 truncate">{alert.title}</span>
            </div>
            <div className="flex items-center gap-1.5 shrink-0">
              <span className={`px-1.5 py-0.5 rounded text-[10px] font-bold border ${severityBadgeStyle(alert.severity)}`}>
                {alert.severity}
              </span>
              <span className="px-1.5 py-0.5 rounded bg-slate-800 text-slate-300 text-[10px] font-mono">
                {alert.lifecycle_status}
              </span>
              {alert.occurrence_count > 1 && (
                <span className="text-[10px] font-mono text-slate-400">×{alert.occurrence_count}</span>
              )}
            </div>
          </div>
          {!compact && <p className="text-xs text-slate-300 leading-relaxed">{alert.message}</p>}
          <div className="flex items-center justify-between text-[10px] font-mono text-slate-500">
            <span>{alert.rule_code}</span>
            <span>
              {alert.last_triggered_at
                ? new Date(alert.last_triggered_at).toLocaleString()
                : ''}
            </span>
          </div>
        </div>
      ))}
    </div>
  );
};

export const DatabaseSchemaPanel: React.FC<{
  detailData: any;
  onOpenDetail: (id: string, tab?: string) => void;
}> = ({ detailData, onOpenDetail }) => {
  const dbProfile = detailData.specialized?.database_profile || detailData.shared_shell?.metadata || {};
  const incoming = detailData.relationships?.incoming || [];

  return (
    <div className="space-y-4">
      <div className="p-3.5 rounded-lg bg-cyan-500/10 border border-cyan-500/30 flex items-center justify-between gap-3 flex-wrap">
        <div className="flex items-center gap-2.5 text-xs text-cyan-200">
          <Lock className="w-4 h-4 text-cyan-400 shrink-0" />
          <span>
            {dbProfile.connection_policy ||
              'READ_ONLY_COCKPIT_METADATA: Cockpit never opens live connections or probes MySQL/Redis sockets from Resource Detail (A2-D05).'}
          </span>
        </div>
        <span className="px-2 py-0.5 rounded bg-cyan-500/20 text-cyan-300 text-[10px] font-mono font-bold">
          READ_ONLY
        </span>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
        <div className="p-3 rounded-lg bg-slate-950 border border-slate-800">
          <div className="text-slate-400 mb-1">Database Engine</div>
          <div className="font-mono font-semibold text-slate-100">{dbProfile.engine || 'Unknown Engine'}</div>
        </div>
        <div className="p-3 rounded-lg bg-slate-950 border border-slate-800">
          <div className="text-slate-400 mb-1">Schema / Namespace</div>
          <div className="font-mono font-semibold text-emerald-300">{dbProfile.schema_name || 'N/A'}</div>
        </div>
        <div className="p-3 rounded-lg bg-slate-950 border border-slate-800">
          <div className="text-slate-400 mb-1">Configured Port</div>
          <div className="font-mono font-semibold text-blue-300">:{dbProfile.port ?? 'N/A'}</div>
        </div>
        <div className="p-3 rounded-lg bg-slate-950 border border-slate-800">
          <div className="text-slate-400 mb-1">Sandbox Isolation</div>
          <div className="font-semibold text-slate-100">
            {dbProfile.sandbox_isolated ? 'Isolated Sandbox Schema' : 'Standard'}
          </div>
        </div>
      </div>

      {dbProfile.role && (
        <div className="p-4 rounded-lg bg-slate-950 border border-slate-800 space-y-1 text-xs">
          <div className="text-slate-400 font-semibold uppercase text-[11px]">Architectural Role</div>
          <div className="text-slate-200">{dbProfile.role}</div>
        </div>
      )}

      <div className="p-4 rounded-lg bg-slate-950 border border-slate-800 space-y-2.5 text-xs">
        <div className="flex items-center justify-between">
          <span className="font-semibold text-slate-200 flex items-center gap-2">
            <Database className="w-4 h-4 text-blue-400" />
            Upstream Services & Repositories Relying on This Schema
          </span>
          <span className="text-slate-400 font-mono">{incoming.length} incoming edges</span>
        </div>
        {incoming.length === 0 ? (
          <div className="text-slate-500 py-1">No incoming DEPENDS_ON edges mapped to this schema yet.</div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
            {incoming.map((rel: any, idx: number) => (
              <button
                key={idx}
                onClick={() => onOpenDetail(rel.source_id)}
                className="p-2.5 rounded-lg bg-slate-900 hover:bg-slate-800 border border-slate-800 flex items-center justify-between text-left"
              >
                <div>
                  <div className="font-semibold text-slate-100">{rel.source_name}</div>
                  <div className="text-[10px] text-slate-400 font-mono">{rel.relationship_type}</div>
                </div>
                <ArrowRight className="w-3.5 h-3.5 text-slate-500" />
              </button>
            ))}
          </div>
        )}
      </div>
    </div>
  );
};

export const ServiceRuntimePanels: React.FC<{
  detailData: any;
  activeTab: string;
  selectedWorkspaceId?: string | null;
  onExecuteActionItem: (action: AllowedActionItem) => Promise<void>;
  showToast: (text: string, kind?: 'info' | 'warn' | 'error') => void;
}> = ({ detailData, activeTab, selectedWorkspaceId = null, onExecuteActionItem, showToast }) => {
  const res = detailData.shared_shell;
  const ownership: ProcessOwnershipInfo | undefined = detailData.process_ownership;
  const allowedActions: AllowedActionItem[] = detailData.allowed_actions || [];
  const serviceActions = allowedActions.filter((a) => a.action_name.startsWith('service.'));

  const [triageData, setTriageData] = useState<any | null>(null);
  const [triageLoading, setTriageLoading] = useState<boolean>(false);
  const [triageError, setTriageError] = useState<string | null>(null);

  const loadTriage = useCallback(async () => {
    if (!res?.id) return;
    setTriageLoading(true);
    setTriageError(null);
    try {
      const data = await apiGet<any>(`/runtime/triage/${res.id}`);
      setTriageData(data);
    } catch (err: any) {
      setTriageError(err.message);
    } finally {
      setTriageLoading(false);
    }
  }, [res?.id]);

  useEffect(() => {
    if (activeTab === 'Health & Triage') {
      loadTriage();
    }
  }, [activeTab, loadTriage]);

  if (activeTab === 'Logs') {
    return (
      <div className="space-y-3">
        <div className="text-xs text-slate-400 flex items-center gap-2">
          <Terminal className="w-4 h-4 text-emerald-400" />
          <span>
            Scoped live stream & tail viewer for <strong className="text-slate-200">{res.canonical_name}</strong>
          </span>
        </div>
        <LiveLogViewer
          selectedWorkspaceId={selectedWorkspaceId}
          initialSourceHint={detailData.specialized?.log_hint || res.canonical_name}
          showToast={showToast}
        />
      </div>
    );
  }

  if (activeTab === 'Health & Triage') {
    return (
      <div className="space-y-4">
        <div className="flex items-center justify-between flex-wrap gap-2">
          <div className="flex items-center gap-2">
            <Stethoscope className="w-4 h-4 text-cyan-400" />
            <h4 className="text-sm font-semibold text-white">
              Inline Runtime Crash Triage & 5-Step Quick Recovery Checklist (ADR-052)
            </h4>
          </div>
          <button
            onClick={loadTriage}
            disabled={triageLoading}
            className="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs text-slate-200 flex items-center gap-1.5"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${triageLoading ? 'animate-spin' : ''}`} />
            Re-run Triage
          </button>
        </div>

        {triageError && (
          <div className="p-3 rounded-lg bg-rose-500/15 border border-rose-500/30 text-xs text-rose-300">
            Failed to load runtime triage: {triageError}
          </div>
        )}

        {triageData && (
          <div className="space-y-2.5">
            <div className="flex items-center gap-3 text-xs font-mono text-slate-400">
              <span>Service: {triageData.canonical_name}</span>
              <span>·</span>
              <span>Port: :{triageData.port ?? 'N/A'}</span>
              <span>·</span>
              <span className={`px-2 py-0.5 rounded border ${healthBadgeStyle(triageData.health_status)}`}>
                {triageData.health_status}
              </span>
            </div>
            {(triageData.checklist || []).map((item: any, i: number) => (
              <div key={i} className="p-3 rounded-lg bg-slate-950 border border-slate-800 space-y-1.5">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-semibold text-slate-100">{item.step}</span>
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
                  <div className="mt-1.5 p-2 rounded bg-slate-900 border border-rose-500/30 font-mono text-[11px] text-rose-300 space-y-1 overflow-x-auto">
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
        )}

        <div className="pt-2 border-t border-slate-800 space-y-2">
          <div className="text-xs font-semibold text-slate-300">Active Alerts for This Service</div>
          <ResourceAlertsPanel alerts={detailData.alerts || []} />
        </div>
      </div>
    );
  }

  // Runtime or Process tab
  return (
    <div className="space-y-4">
      {ownership?.is_external_protected && (
        <div className="p-3.5 rounded-lg bg-amber-500/10 border border-amber-500/30 flex items-start gap-2.5 text-xs text-amber-200">
          <ShieldAlert className="w-4 h-4 text-amber-400 shrink-0 mt-0.5" />
          <div>
            <div className="font-semibold text-amber-300">External Process Protection Active (ADR-029)</div>
            <div className="text-amber-200/80 mt-0.5">{ownership.note}</div>
          </div>
        </div>
      )}

      {!detailData.telemetry_available && (
        <div className="p-3.5 rounded-lg bg-cyan-500/10 border border-cyan-500/30 flex items-start gap-2.5 text-xs text-cyan-200">
          <Activity className="w-4 h-4 text-cyan-400 shrink-0 mt-0.5" />
          <div>
            <div className="font-semibold text-cyan-300">
              Telemetry Unavailable / Stale ({res.health_status || ownership?.health_status || 'UNKNOWN'})
            </div>
            <div className="text-cyan-200/80 mt-0.5">
              State cannot be assumed STOPPED until runtime telemetry reconciles cleanly (A2-D04).
            </div>
          </div>
        </div>
      )}

      <div className="grid grid-cols-1 md:grid-cols-4 gap-3 text-xs">
        <div className="p-3 rounded-lg bg-slate-950 border border-slate-800">
          <div className="text-slate-400 mb-1">Ownership Mode</div>
          <div className="font-mono font-semibold text-slate-100">
            {ownership?.mode || res.ownership_mode || 'UNMANAGED'}
          </div>
        </div>
        <div className="p-3 rounded-lg bg-slate-950 border border-slate-800">
          <div className="text-slate-400 mb-1">Active / Target Port</div>
          <div className="font-mono font-semibold text-blue-300">
            :{ownership?.port ?? res.active_port ?? res.metadata?.default_port ?? 'N/A'}
          </div>
        </div>
        <div className="p-3 rounded-lg bg-slate-950 border border-slate-800">
          <div className="text-slate-400 mb-1">Process ID (PID)</div>
          <div className="font-mono font-semibold text-slate-100">{ownership?.pid ?? res.active_pid ?? 'None'}</div>
        </div>
        <div className="p-3 rounded-lg bg-slate-950 border border-slate-800">
          <div className="text-slate-400 mb-1">Service Kind / Repo</div>
          <div className="font-mono text-slate-200 truncate">
            {res.metadata?.service_kind || 'service'} · {res.metadata?.source_repo || 'standalone'}
          </div>
        </div>
      </div>

      {activeTab === 'Process' && (
        <div className="p-4 rounded-lg bg-slate-950 border border-slate-800 space-y-3 text-xs">
          <div className="flex items-center justify-between flex-wrap gap-2">
            <span className="font-semibold text-slate-200 flex items-center gap-2">
              <Server className="w-4 h-4 text-emerald-400" />
              Backend-Governed Process Lifecycle Controls
            </span>
            <span className="text-[11px] font-mono text-slate-400">
              {ownership?.last_checked_at ? `Last checked: ${new Date(ownership.last_checked_at).toLocaleString()}` : 'Never checked'}
            </span>
          </div>

          <div className="flex flex-wrap gap-2">
            {serviceActions.map((act) => (
              <button
                key={act.action_name}
                disabled={!act.enabled}
                title={act.blocked_reason || act.label}
                onClick={() => onExecuteActionItem(act)}
                className={`px-3 py-1.5 rounded-lg text-xs font-medium flex items-center gap-1.5 border ${
                  !act.enabled
                    ? 'bg-slate-900 border-slate-800 text-slate-500 cursor-not-allowed'
                    : act.action_name === 'service.start'
                    ? 'bg-emerald-600/20 hover:bg-emerald-600/30 border-emerald-500/40 text-emerald-300'
                    : act.action_name === 'service.restart'
                    ? 'bg-amber-500/20 hover:bg-amber-500/30 border-amber-500/40 text-amber-300'
                    : 'bg-rose-500/20 hover:bg-rose-500/30 border-rose-500/40 text-rose-300'
                }`}
              >
                {act.action_name === 'service.start' ? (
                  <Play className="w-3.5 h-3.5" />
                ) : act.action_name === 'service.restart' ? (
                  <RotateCcw className="w-3.5 h-3.5" />
                ) : (
                  <Square className="w-3.5 h-3.5" />
                )}
                <span>{act.label}</span>
                {act.requires_confirmation && act.enabled && (
                  <span className="text-[10px] opacity-75">({act.risk_level})</span>
                )}
              </button>
            ))}
          </div>

          {serviceActions.some((a) => !a.enabled && a.blocked_reason) && (
            <div className="space-y-1 pt-1">
              {serviceActions
                .filter((a) => !a.enabled && a.blocked_reason)
                .map((a) => (
                  <div key={a.action_name} className="text-[11px] text-slate-400 flex items-center gap-1.5">
                    <Lock className="w-3 h-3 text-slate-500 shrink-0" />
                    <span>
                      <strong className="text-slate-300">{a.label}:</strong> {a.blocked_reason}
                    </span>
                  </div>
                ))}
            </div>
          )}
        </div>
      )}

      {(res.state_summary || res.current_state?.state_summary) && (
        <div className="p-3 rounded-lg bg-slate-950 border border-slate-800 space-y-1.5 text-xs">
          <div className="text-slate-400 font-semibold uppercase text-[11px]">Observed State Summary</div>
          <pre className="text-[11px] font-mono text-slate-300 overflow-x-auto">
            {JSON.stringify(res.state_summary || res.current_state?.state_summary, null, 2)}
          </pre>
        </div>
      )}
    </div>
  );
};

export const EnvironmentSafeguardsPanel: React.FC<{ detailData: any }> = ({ detailData }) => {
  const saf = detailData.specialized?.environment_safeguards || {};
  const templates: string[] = saf.template_files || [];

  return (
    <div className="space-y-4">
      <div className="p-3.5 rounded-lg bg-emerald-500/10 border border-emerald-500/30 flex items-center justify-between gap-3 flex-wrap">
        <div className="flex items-center gap-2.5 text-xs text-emerald-200">
          <ShieldCheck className="w-4 h-4 text-emerald-400 shrink-0" />
          <span>{saf.redaction_note || 'Raw .env secret values are never read or transmitted (ADR-034 & A2-D05).'}</span>
        </div>
        <span className="px-2 py-0.5 rounded bg-emerald-500/20 text-emerald-300 text-[10px] font-mono font-bold">
          {saf.secret_redaction || 'ADR-034 REDACTED'}
        </span>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
        <div className="p-3 rounded-lg bg-slate-950 border border-slate-800">
          <div className="text-slate-400 mb-1">Profile Classification</div>
          <div className="font-semibold text-slate-100">{saf.profile_kind || 'Environment Profile'}</div>
        </div>
        <div className="p-3 rounded-lg bg-slate-950 border border-slate-800">
          <div className="text-slate-400 mb-1">Production Isolation</div>
          <div className={`font-semibold ${saf.zero_production_access ? 'text-emerald-300' : 'text-amber-300'}`}>
            {saf.zero_production_access ? 'Zero Production Access' : 'Verify Isolation Policy'}
          </div>
        </div>
        <div className="p-3 rounded-lg bg-slate-950 border border-slate-800">
          <div className="text-slate-400 mb-1">Exposed Credentials</div>
          <div className="font-mono font-semibold text-emerald-300">{saf.credentials_exposed ?? 0}</div>
        </div>
        <div className="p-3 rounded-lg bg-slate-950 border border-slate-800">
          <div className="text-slate-400 mb-1">.env.example Template</div>
          <div className="font-mono font-semibold text-slate-100">
            {saf.env_example_exists ? 'Detected (Metadata Only)' : 'Not Present at Root'}
          </div>
        </div>
      </div>

      {saf.isolation && (
        <div className="p-3 rounded-lg bg-slate-950 border border-slate-800 text-xs">
          <span className="text-slate-400 font-semibold mr-2">Isolation Boundary:</span>
          <span className="font-mono text-blue-300">{saf.isolation}</span>
        </div>
      )}

      <div className="p-4 rounded-lg bg-slate-950 border border-slate-800 space-y-2 text-xs">
        <div className="font-semibold text-slate-200 flex items-center gap-2">
          <FileText className="w-4 h-4 text-cyan-400" />
          Declared Sandbox / Template Filenames (Values Withheld)
        </div>
        {templates.length === 0 ? (
          <div className="text-slate-500">No safe sandbox template filenames listed in Cockpit metadata.</div>
        ) : (
          <div className="flex flex-wrap gap-2">
            {templates.map((fname) => (
              <span
                key={fname}
                className="px-2.5 py-1 rounded bg-slate-900 border border-slate-700 font-mono text-[11px] text-slate-200"
              >
                {fname}
              </span>
            ))}
          </div>
        )}
      </div>
    </div>
  );
};

export const TestConfigSuitePanel: React.FC<{
  detailData: any;
  onExecuteActionItem: (action: AllowedActionItem) => Promise<void>;
  onRequestConfirm?: (req: RiskConfirmRequest) => void;
  showToast: (text: string, kind?: 'info' | 'warn' | 'error') => void;
}> = ({ detailData, onRequestConfirm, showToast }) => {
  const suite = detailData.specialized?.test_suite || {};
  const allowedActions: AllowedActionItem[] = detailData.allowed_actions || [];
  const testAction = allowedActions.find((a) => a.action_name === 'test.run');

  const [running, setRunning] = useState<boolean>(false);
  const [liveRegistryEntry, setLiveRegistryEntry] = useState<any | null>(null);
  const [lastResult, setLastResult] = useState<any | null>(null);

  useEffect(() => {
    let mounted = true;
    const repo = suite.source_repo || detailData.shared_shell?.canonical_name;
    if (!repo) return;
    apiGet<any[]>('/quality/registry')
      .then((rows) => {
        if (!mounted) return;
        const found = (rows || []).find((r) => r.repo_name === repo);
        setLiveRegistryEntry(found || null);
      })
      .catch(() => {});
    return () => {
      mounted = false;
    };
  }, [suite.source_repo, detailData.shared_shell?.canonical_name]);

  const executeTestSuite = async () => {
    if (!testAction || !testAction.enabled) return;
    setRunning(true);
    try {
      const apiPath = testAction.endpoint.replace(/^\/api\/v1/, '');
      const res = await apiPost<any>(apiPath, { test_filter: null, test_file: null });
      setLastResult(res);
      showToast(
        `[${res.status}] ${res.passed_count} passed, ${res.failed_count} failed (${res.duration_ms}ms)`,
        res.failed_count > 0 ? 'warn' : 'info'
      );
    } catch (err: any) {
      showToast(`Test execution failed: ${err.message}`, 'error');
    } finally {
      setRunning(false);
    }
  };

  const handleRunSuite = () => {
    if (!testAction || !testAction.enabled) return;
    if (onRequestConfirm) {
      onRequestConfirm({
        title: 'Run Controlled Test Suite',
        actionName: testAction.action_name,
        riskLevel: testAction.risk_level,
        targetLabel: suite.source_repo || detailData.shared_shell?.canonical_name,
        description: `Execute canonical test suite for ${suite.source_repo || 'repository'} (${suite.runner || 'Test Runner'}).`,
        confirmLabel: 'Run Tests',
        onConfirm: executeTestSuite,
      });
      return;
    }
    void executeTestSuite();
  };

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-1 md:grid-cols-3 gap-3 text-xs">
        <div className="p-3 rounded-lg bg-slate-950 border border-slate-800">
          <div className="text-slate-400 mb-1">Test Runner Framework</div>
          <div className="font-semibold text-slate-100">{suite.runner || liveRegistryEntry?.framework || 'Unknown'}</div>
        </div>
        <div className="p-3 rounded-lg bg-slate-950 border border-slate-800">
          <div className="text-slate-400 mb-1">Source Repository</div>
          <div className="font-mono font-semibold text-blue-300">{suite.source_repo || 'Unlinked'}</div>
        </div>
        <div className="p-3 rounded-lg bg-slate-950 border border-slate-800">
          <div className="text-slate-400 mb-1">Configured Command</div>
          <div className="font-mono text-[11px] text-slate-200 break-all">
            {suite.test_command || liveRegistryEntry?.test_command || 'Not mapped'}
          </div>
        </div>
      </div>

      {suite.php_binary && (
        <div className="p-3 rounded-lg bg-slate-950 border border-slate-800 text-xs">
          <span className="text-slate-400 mr-2">Resolved Binary:</span>
          <span className="font-mono text-slate-200">{suite.php_binary}</span>
        </div>
      )}

      {testAction && (
        <div className="p-4 rounded-lg bg-slate-950 border border-slate-800 flex items-center justify-between gap-3 flex-wrap">
          <div className="text-xs">
            <div className="font-semibold text-slate-200 flex items-center gap-2">
              <FlaskConical className="w-4 h-4 text-emerald-400" />
              Controlled Test Execution (ADR-036)
            </div>
            <div className="text-slate-400 mt-0.5">
              {testAction.enabled
                ? `Executes canonical suite against ${suite.source_repo} (requires confirmation).`
                : testAction.blocked_reason}
            </div>
          </div>
          <button
            disabled={!testAction.enabled || running}
            onClick={handleRunSuite}
            className={`px-3.5 py-2 rounded-lg text-xs font-medium flex items-center gap-1.5 ${
              testAction.enabled
                ? 'bg-emerald-600 hover:bg-emerald-500 text-white'
                : 'bg-slate-800 text-slate-500 cursor-not-allowed'
            }`}
          >
            <Play className="w-3.5 h-3.5" />
            {running ? 'Running Suite...' : testAction.label}
          </button>
        </div>
      )}

      {lastResult && (
        <div className="p-4 rounded-lg bg-slate-950 border border-slate-800 space-y-2 text-xs">
          <div className="flex items-center justify-between">
            <span className="font-semibold text-white">Latest Inline Run Result</span>
            <span
              className={`px-2 py-0.5 rounded font-bold text-[10px] ${
                lastResult.failed_count > 0 ? 'bg-rose-500/20 text-rose-300' : 'bg-emerald-500/20 text-emerald-300'
              }`}
            >
              {lastResult.status} · {lastResult.regression_status}
            </span>
          </div>
          <div className="font-mono text-slate-300">
            Passed: {lastResult.passed_count} · Failed: {lastResult.failed_count} · Duration: {lastResult.duration_ms}ms
          </div>
        </div>
      )}
    </div>
  );
};

export const AgentProfilePanel: React.FC<{ detailData: any }> = ({ detailData }) => {
  const agent = detailData.specialized?.agent_profile || {};
  const excerpt = detailData.specialized?.governance_excerpt;
  const files: string[] = agent.governance_files || [];

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-1 md:grid-cols-3 gap-3 text-xs">
        <div className="p-3 rounded-lg bg-slate-950 border border-slate-800">
          <div className="text-slate-400 mb-1">Anchor Repository</div>
          <div className="font-mono font-semibold text-blue-300">{agent.source_repo || 'Standalone'}</div>
        </div>
        <div className="p-3 rounded-lg bg-slate-950 border border-slate-800">
          <div className="text-slate-400 mb-1">Codebase Index Status</div>
          <div className="font-semibold text-slate-100">
            {agent.has_codebase_index ? 'INDEX.md Present' : 'No Static Index Detected'}
          </div>
        </div>
        <div className="p-3 rounded-lg bg-slate-950 border border-slate-800">
          <div className="text-slate-400 mb-1">Brief Readiness</div>
          <div className={`font-semibold ${agent.ready_for_brief ? 'text-emerald-300' : 'text-amber-300'}`}>
            {agent.ready_for_brief ? 'Ready for Agent Handoff' : 'Needs Context Index'}
          </div>
        </div>
      </div>

      <div className="p-4 rounded-lg bg-slate-950 border border-slate-800 space-y-2 text-xs">
        <div className="font-semibold text-slate-200 flex items-center gap-2">
          <Bot className="w-4 h-4 text-cyan-400" />
          Governance & Guidance Artifacts
        </div>
        {files.length === 0 ? (
          <div className="text-slate-500">No AGENTS.md / CLAUDE.md files registered.</div>
        ) : (
          <div className="flex flex-wrap gap-2">
            {files.map((f) => (
              <span
                key={f}
                className="px-2.5 py-1 rounded bg-slate-900 border border-slate-700 font-mono text-[11px] text-slate-200"
              >
                {f}
              </span>
            ))}
          </div>
        )}
      </div>

      {excerpt && (
        <div className="p-4 rounded-lg bg-slate-950 border border-slate-800 space-y-2">
          <div className="text-xs font-semibold text-slate-300">Preview: {excerpt.file}</div>
          <pre className="text-xs font-mono text-slate-300 whitespace-pre-wrap leading-relaxed max-h-72 overflow-y-auto">
            {excerpt.preview}
          </pre>
        </div>
      )}
    </div>
  );
};

export const RelationshipImpactSection: React.FC<{
  resourceId: string;
  relationships: { outgoing: any[]; incoming: any[] };
  onOpenDetail: (id: string, tab?: string) => void;
}> = ({ resourceId, relationships, onOpenDetail }) => {
  const [impactData, setImpactData] = useState<any | null>(null);
  const [impactLoading, setImpactLoading] = useState<boolean>(false);

  useEffect(() => {
    let mounted = true;
    setImpactLoading(true);
    apiGet<any>(`/graph/impact/${resourceId}`)
      .then((res) => {
        if (mounted) setImpactData(res);
      })
      .catch(() => {
        if (mounted) setImpactData(null);
      })
      .finally(() => {
        if (mounted) setImpactLoading(false);
      });
    return () => {
      mounted = false;
    };
  }, [resourceId]);

  const outgoing = relationships?.outgoing || [];
  const incoming = relationships?.incoming || [];

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div className="bg-slate-950 rounded-lg border border-slate-800 p-4 space-y-2">
          <h4 className="text-xs font-semibold uppercase text-slate-400">
            1-Hop Outgoing Dependencies ({outgoing.length})
          </h4>
          {outgoing.length === 0 ? (
            <div className="text-xs text-slate-500">None mapped.</div>
          ) : (
            outgoing.map((r: any, i: number) => (
              <button
                key={i}
                onClick={() => onOpenDetail(r.target_id)}
                className="w-full p-2.5 rounded bg-slate-900 hover:bg-slate-800 border border-slate-800 flex items-center justify-between text-xs text-left"
              >
                <div className="flex items-center gap-2 truncate">
                  <span className="px-1.5 py-0.5 rounded bg-blue-500/20 text-blue-300 font-mono text-[10px]">
                    {r.relationship_type}
                  </span>
                  <span className="font-semibold text-white truncate">{r.target_name}</span>
                </div>
                <span className="text-slate-500 font-mono text-[10px] shrink-0">{r.target_type}</span>
              </button>
            ))
          )}
        </div>

        <div className="bg-slate-950 rounded-lg border border-slate-800 p-4 space-y-2">
          <h4 className="text-xs font-semibold uppercase text-slate-400">
            1-Hop Incoming Consumers ({incoming.length})
          </h4>
          {incoming.length === 0 ? (
            <div className="text-xs text-slate-500">None mapped.</div>
          ) : (
            incoming.map((r: any, i: number) => (
              <button
                key={i}
                onClick={() => onOpenDetail(r.source_id)}
                className="w-full p-2.5 rounded bg-slate-900 hover:bg-slate-800 border border-slate-800 flex items-center justify-between text-xs text-left"
              >
                <div className="flex items-center gap-2 truncate">
                  <span className="font-semibold text-white truncate">{r.source_name}</span>
                  <span className="px-1.5 py-0.5 rounded bg-emerald-500/20 text-emerald-300 font-mono text-[10px]">
                    {r.relationship_type}
                  </span>
                </div>
                <span className="text-slate-500 font-mono text-[10px] shrink-0">{r.source_type}</span>
              </button>
            ))
          )}
        </div>
      </div>

      {/* Transitive Blast Radius (ADR-015 Contextual Impact) */}
      <div className="bg-slate-950 rounded-lg border border-slate-800 p-4 space-y-3">
        <div className="flex items-center justify-between flex-wrap gap-2">
          <div className="flex items-center gap-2">
            <Network className="w-4 h-4 text-blue-400" />
            <h4 className="text-xs font-semibold uppercase text-slate-300">
              Transitive Blast Radius & Contextual Impact (ADR-015)
            </h4>
          </div>
          {impactData?.impact_summary && (
            <div className="flex items-center gap-3 text-[11px] font-mono text-slate-400">
              <span>Total: {impactData.impact_summary.blast_radius_total}</span>
              <span>Repos: {impactData.impact_summary.impacted_repositories_count}</span>
              <span>Services: {impactData.impact_summary.impacted_services_count}</span>
            </div>
          )}
        </div>

        {impactLoading && <div className="text-xs text-slate-400">Computing blast radius...</div>}

        {!impactLoading && (!impactData?.blast_radius || impactData.blast_radius.length === 0) && (
          <div className="text-xs text-slate-500">
            No transitive upstream dependents impacted by changes to this resource.
          </div>
        )}

        {!impactLoading && impactData?.blast_radius && impactData.blast_radius.length > 0 && (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-2 max-h-64 overflow-y-auto pr-1">
            {impactData.blast_radius.map((node: any) => (
              <button
                key={node.id}
                onClick={() => onOpenDetail(node.id)}
                className="p-2.5 rounded-lg bg-slate-900 hover:bg-slate-800 border border-slate-800 flex items-center justify-between gap-2 text-xs text-left"
              >
                <div className="flex items-center gap-2 min-w-0">
                  <span className="px-1.5 py-0.5 rounded bg-blue-500/15 text-blue-300 font-mono text-[10px] shrink-0">
                    Hop {node.hop_distance}
                  </span>
                  <span className="font-semibold text-slate-100 truncate">{node.canonical_name}</span>
                </div>
                <span className="text-[10px] font-mono text-slate-400 shrink-0">{node.resource_type}</span>
              </button>
            ))}
          </div>
        )}
      </div>
    </div>
  );
};

export const ResourceQuickDrawer: React.FC<{
  drawerResource: any;
  onClose: () => void;
  onOpenDetail: (resourceId: string, initialTab?: string) => void;
}> = ({ drawerResource, onClose, onOpenDetail }) => {
  if (!drawerResource) return null;

  const ownership: ProcessOwnershipInfo | undefined = drawerResource.process_ownership;
  const activeAlerts: ResourceAlertItem[] = drawerResource.active_alerts || [];
  const outgoing1Hop: any[] = drawerResource.impact_1hop?.outgoing || [];
  const incoming1Hop: any[] = drawerResource.impact_1hop?.incoming || [];
  const readOnlyActions: ReadOnlyQuickAction[] = drawerResource.read_only_actions || [
    { action_name: 'detail.open_overview', label: 'Open Full Detail', target_tab: 'Overview', risk_level: 'READ_ONLY' },
  ];
  const restrictedSummary: string[] = drawerResource.restricted_actions_summary || [];

  return (
    <div className="fixed inset-y-0 right-0 w-96 bg-slate-900 border-l border-slate-700 shadow-2xl z-50 flex flex-col">
      {/* Card 1: Header & Identity */}
      <div className="p-4 border-b border-slate-800 flex items-center justify-between bg-slate-950/60">
        <div className="min-w-0">
          <div className="flex items-center gap-1.5 text-[10px] font-mono uppercase text-blue-400">
            <Eye className="w-3 h-3" />
            <span>{drawerResource.resource_type} · Quick Inspect</span>
          </div>
          <h3 className="text-base font-bold text-white truncate">{drawerResource.canonical_name}</h3>
        </div>
        <button
          onClick={onClose}
          aria-label="Close Quick Drawer"
          className="p-1.5 rounded hover:bg-slate-800 text-slate-400 hover:text-white shrink-0"
        >
          <X className="w-4 h-4" />
        </button>
      </div>

      <div className="flex-1 overflow-y-auto p-4 space-y-4 text-xs">
        {/* Card 2: Health & Ownership */}
        <div className="p-3 rounded-lg bg-slate-950 border border-slate-800 space-y-2">
          <div className="flex items-center justify-between">
            <span className="text-slate-400">Registry / Health</span>
            <div className="flex items-center gap-1.5">
              <span className="px-1.5 py-0.5 rounded bg-slate-800 text-slate-300 font-mono text-[10px]">
                {drawerResource.registry_status}
              </span>
              <span
                className={`px-1.5 py-0.5 rounded font-mono text-[10px] border ${healthBadgeStyle(
                  drawerResource.health_status || ownership?.health_status
                )}`}
              >
                {drawerResource.health_status || ownership?.health_status || 'UNKNOWN'}
              </span>
            </div>
          </div>

          {ownership && (
            <div className="flex items-center justify-between pt-1 border-t border-slate-800/80">
              <span className="text-slate-400">Ownership</span>
              <span
                className={`px-1.5 py-0.5 rounded font-mono text-[10px] ${
                  ownership.is_external_protected
                    ? 'bg-amber-500/20 text-amber-300 border border-amber-500/30'
                    : 'bg-slate-800 text-slate-200'
                }`}
              >
                {ownership.mode}
                {ownership.pid ? ` · PID ${ownership.pid}` : ''}
                {ownership.port ? ` · :${ownership.port}` : ''}
              </span>
            </div>
          )}

          {drawerResource.physical_path && (
            <div className="font-mono text-[11px] text-slate-400 break-all pt-1 border-t border-slate-800/80">
              {drawerResource.physical_path}
            </div>
          )}
        </div>

        {/* Card 3: Active Alerts (Read-Only A2-D03) */}
        <div className="space-y-1.5">
          <div className="flex items-center justify-between text-[11px] font-semibold uppercase text-slate-400">
            <span>Active Alerts ({activeAlerts.length})</span>
            <span className="font-mono text-[10px] text-slate-500">Read-Only</span>
          </div>
          <ResourceAlertsPanel alerts={activeAlerts.slice(0, 3)} compact />
        </div>

        {/* Card 4: 1-Hop Impact Summary */}
        <div className="p-3 rounded-lg bg-slate-950 border border-slate-800 space-y-2">
          <div className="flex items-center justify-between text-[11px] font-semibold uppercase text-slate-400">
            <span>1-Hop Relationships</span>
            <span className="font-mono text-slate-300">
              {drawerResource.relationship_counts?.outgoing || 0} out /{' '}
              {drawerResource.relationship_counts?.incoming || 0} in
            </span>
          </div>
          {outgoing1Hop.length === 0 && incoming1Hop.length === 0 ? (
            <div className="text-slate-500 text-[11px]">No direct 1-hop edges recorded.</div>
          ) : (
            <div className="space-y-1">
              {outgoing1Hop.slice(0, 3).map((e, i) => (
                <div key={`o-${i}`} className="flex items-center justify-between text-[11px] text-slate-300">
                  <span className="font-mono text-blue-300 truncate">{e.relationship_type} →</span>
                  <span className="truncate ml-2 text-slate-100">{e.target_name}</span>
                </div>
              ))}
              {incoming1Hop.slice(0, 3).map((e, i) => (
                <div key={`i-${i}`} className="flex items-center justify-between text-[11px] text-slate-300">
                  <span className="truncate text-slate-100">{e.source_name}</span>
                  <span className="font-mono text-emerald-300 ml-2 shrink-0">→ {e.relationship_type}</span>
                </div>
              ))}
            </div>
          )}
        </div>

        {/* Card 5: Metadata Preview */}
        {drawerResource.metadata && Object.keys(drawerResource.metadata).length > 0 && (
          <div className="p-3 rounded-lg bg-slate-950 border border-slate-800 space-y-1">
            <div className="text-[11px] font-semibold uppercase text-slate-400">Metadata Summary</div>
            <pre className="text-[11px] font-mono text-slate-300 whitespace-pre-wrap break-all max-h-40 overflow-y-auto">
              {JSON.stringify(drawerResource.metadata, null, 2)}
            </pre>
          </div>
        )}

        {/* Governance Notice for Controlled Actions (A2-D02) */}
        {restrictedSummary.length > 0 && (
          <div className="p-2.5 rounded-lg bg-slate-950/90 border border-slate-800 text-[11px] text-slate-400 flex items-start gap-2">
            <Lock className="w-3.5 h-3.5 text-amber-400 shrink-0 mt-0.5" />
            <span>
              Quick Drawer is strictly read-only. Actions ({restrictedSummary.join(', ')}) require{' '}
              <strong className="text-slate-200">Full Resource Detail</strong>.
            </span>
          </div>
        )}
      </div>

      {/* Footer: Strictly READ_ONLY Quick Actions (A2-D02) */}
      <div className="p-4 border-t border-slate-800 bg-slate-950/70 space-y-2">
        <button
          onClick={() => onOpenDetail(drawerResource.id, 'Overview')}
          className="w-full py-2.5 rounded-lg bg-blue-600 hover:bg-blue-500 text-white text-xs font-semibold flex items-center justify-center gap-1.5"
        >
          <span>Open Full Resource Detail</span>
          <ExternalLink className="w-3.5 h-3.5" />
        </button>

        {readOnlyActions.length > 1 && (
          <div className="flex flex-wrap gap-1.5">
            {readOnlyActions
              .filter((a) => a.target_tab !== 'Overview')
              .map((act) => (
                <button
                  key={act.action_name}
                  onClick={() => onOpenDetail(drawerResource.id, act.target_tab)}
                  className="px-2.5 py-1 rounded bg-slate-800 hover:bg-slate-700 text-slate-200 text-[11px] font-medium border border-slate-700"
                >
                  {act.label}
                </button>
              ))}
          </div>
        )}
      </div>
    </div>
  );
};
