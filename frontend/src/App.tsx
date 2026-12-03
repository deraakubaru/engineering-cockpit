import React, { useEffect, useState, useCallback, useRef } from 'react';
import {
  Activity,
  AlertTriangle,
  Archive,
  ArrowRight,
  Boxes,
  Bot,
  CheckCircle2,
  Database,
  Eye,
  FileCode2,
  FolderGit2,
  GitBranch,
  GitCommit,
  Globe,
  KeyRound,
  Layers,
  LayoutDashboard,
  Network,
  RefreshCw,
  Search,
  Server,
  Settings,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Terminal,
  Wrench,
  X,
} from 'lucide-react';
import { apiGet, apiPost, getStoredAuthToken } from './lib/api';
import { OperatorAuthModal } from './components/OperatorAuthModal';
import { GitDiffViewer } from './components/GitDiffViewer';
import { ImpactGraphPanel } from './components/ImpactGraphPanel';
import { RuntimeControlCenter } from './components/RuntimeControlCenter';
import { ConfigVersionPanel } from './components/ConfigVersionPanel';
import { QualityTestingCenter } from './components/QualityTestingCenter';
import { AgentSessionHub } from './components/AgentSessionHub';
import { ActionableOverviewPanels, OverviewTopMetrics } from './components/OverviewPanels';
import { RiskConfirmationModal, RiskConfirmRequest } from './components/RiskConfirmationModal';
import {
  AiAgentsDomainPanel,
  LogsAndEventsPanel,
  SettingsConfigPanel,
  SystemObservabilityPanel,
  WorkspacesDomainPanel,
} from './components/NavigationDomainPanels';
import {
  AllowedActionItem,
  AgentProfilePanel,
  DatabaseSchemaPanel,
  EnvironmentSafeguardsPanel,
  RelationshipImpactSection,
  ResourceAlertsPanel,
  ResourceQuickDrawer,
  ServiceRuntimePanels,
  TestConfigSuitePanel,
} from './components/ResourceDetailPanels';

type NavDomain =
  | 'OVERVIEW'
  | 'WORKSPACES'
  | 'REGISTRY'
  | 'RUNTIME'
  | 'OBSERVABILITY'
  | 'LOGS'
  | 'QUALITY'
  | 'AGENTS'
  | 'SESSIONS'
  | 'AUDIT'
  | 'SETTINGS'
  | 'RESOURCE_DETAIL';

interface WorkspaceItem {
  id: string;
  slug: string;
  name: string;
  description: string;
  lifecycle_status: string;
  root_paths: string[];
}

interface ResourceItem {
  id: string;
  resource_type: string;
  canonical_name: string;
  fingerprint: string;
  physical_path: string | null;
  registry_status: string;
  metadata: Record<string, any>;
  health_status: string;
  ownership_mode: string;
  active_pid: number | null;
  active_port: number | null;
  state_summary: Record<string, any>;
  last_checked_at: string | null;
  associations: { workspace_id: string; association_type: string }[];
}

const ALLOWED_URL_DOMAINS: NavDomain[] = [
  'OVERVIEW',
  'WORKSPACES',
  'REGISTRY',
  'RUNTIME',
  'OBSERVABILITY',
  'LOGS',
  'QUALITY',
  'AGENTS',
  'SESSIONS',
  'AUDIT',
  'SETTINGS',
];

function getInitialUrlState(): { domain: NavDomain; ws: string | null; cat: string } {
  if (typeof window === 'undefined') {
    return { domain: 'OVERVIEW', ws: null, cat: 'ALL' };
  }
  const params = new URLSearchParams(window.location.search);
  const rawDom = (params.get('domain') || 'OVERVIEW').toUpperCase() as NavDomain;
  const domain = ALLOWED_URL_DOMAINS.includes(rawDom) ? rawDom : 'OVERVIEW';
  const ws = params.get('ws') || null;
  const cat = params.get('cat') || 'ALL';
  return { domain, ws, cat };
}

export default function App() {
  const initialUrl = getInitialUrlState();

  // ADR-002 & ADR-004: Hybrid Workspace Context & Navigation State (Synced to URL)
  const [activeDomain, setActiveDomain] = useState<NavDomain>(initialUrl.domain);
  const [selectedWorkspaceId, setSelectedWorkspaceId] = useState<string | null>(initialUrl.ws);
  const [workspaces, setWorkspaces] = useState<WorkspaceItem[]>([]);

  // Data states
  const [overview, setOverview] = useState<any | null>(null);
  const [registrySummary, setRegistrySummary] = useState<any | null>(null);
  const [resources, setResources] = useState<ResourceItem[]>([]);
  const [activeCategory, setActiveCategory] = useState<string>(initialUrl.cat);
  const [registryViewMode, setRegistryViewMode] = useState<'TABLE' | 'GRAPH'>('TABLE');
  const [searchQuery, setSearchQuery] = useState<string>('');
  const [statusFilter, setStatusFilter] = useState<string>('');

  // ADR-013 & ADR-014: Side Drawer (Quick Inspect) & Dedicated Detail Page
  const [drawerResource, setDrawerResource] = useState<any | null>(null);
  const [detailData, setDetailData] = useState<any | null>(null);
  const [activeDetailTab, setActiveDetailTab] = useState<string>('Overview');

  // Graph, Alerts, Sessions, Audit, Self-Health
  const [graphData, setGraphData] = useState<{ nodes: any[]; edges: any[] }>({ nodes: [], edges: [] });
  const [alerts, setAlerts] = useState<any[]>([]);
  const [sessions, setSessions] = useState<any[]>([]);
  const [auditLogs, setAuditLogs] = useState<any[]>([]);
  const [selfHealth, setSelfHealth] = useState<any | null>(null);

  // Loading, notifications, modal & search keyboard shortcut (Phase B)
  const [loading, setLoading] = useState<boolean>(false);
  const [toast, setToast] = useState<{ text: string; kind: 'info' | 'warn' | 'error' } | null>(null);
  const [sseConnected, setSseConnected] = useState<boolean>(false);
  const [globalSearchText, setGlobalSearchText] = useState<string>('');
  const [globalSearchResults, setGlobalSearchResults] = useState<any | null>(null);
  const [logSourceHint, setLogSourceHint] = useState<string | null>(null);
  const [logLevelHint, setLogLevelHint] = useState<string | null>(null);
  const [qualityRepoHint, setQualityRepoHint] = useState<string | null>(null);
  const [logsSubTab, setLogsSubTab] = useState<'LOGS' | 'EVENTS'>('LOGS');
  const [confirmRequest, setConfirmRequest] = useState<RiskConfirmRequest | null>(null);
  const [isAuthModalOpen, setIsAuthModalOpen] = useState<boolean>(false);
  const [hasOperatorToken, setHasOperatorToken] = useState<boolean>(() => !!getStoredAuthToken());
  const searchInputRef = useRef<HTMLInputElement | null>(null);

  const showToast = (text: string, kind: 'info' | 'warn' | 'error' = 'info') => {
    setToast({ text, kind });
    setTimeout(() => setToast(null), 4500);
  };

  // ADR-060: Operator Authentication events listener
  useEffect(() => {
    const handleAuthRequired = () => {
      setIsAuthModalOpen(true);
      showToast('Operator key required for mutative operations.', 'warn');
    };
    const handleAuthChanged = (e: any) => {
      setHasOperatorToken(!!e.detail?.hasToken);
    };
    window.addEventListener('cockpit:auth_required', handleAuthRequired);
    window.addEventListener('cockpit:auth_changed', handleAuthChanged);
    return () => {
      window.removeEventListener('cockpit:auth_required', handleAuthRequired);
      window.removeEventListener('cockpit:auth_changed', handleAuthChanged);
    };
  }, []);

  // Sync URL query params for domain/workspace/category continuity (ADR-004)
  useEffect(() => {
    const params = new URLSearchParams();
    if (activeDomain !== 'OVERVIEW' && activeDomain !== 'RESOURCE_DETAIL') {
      params.set('domain', activeDomain);
    }
    if (selectedWorkspaceId) {
      params.set('ws', selectedWorkspaceId);
    }
    if (activeDomain === 'REGISTRY' && activeCategory !== 'ALL') {
      params.set('cat', activeCategory);
    }
    const qs = params.toString();
    const nextUrl = `${window.location.pathname}${qs ? `?${qs}` : ''}`;
    window.history.replaceState(null, '', nextUrl);
  }, [activeDomain, selectedWorkspaceId, activeCategory]);

  // Global keyboard shortcuts: Ctrl+K for unified search (ADR-046), Escape to dismiss overlays
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        searchInputRef.current?.focus();
        searchInputRef.current?.select();
      } else if (e.key === 'Escape') {
        if (confirmRequest) {
          return;
        } else if (globalSearchResults) {
          setGlobalSearchResults(null);
        } else if (drawerResource) {
          setDrawerResource(null);
        }
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [confirmRequest, globalSearchResults, drawerResource]);

  const loadContextAndOverview = useCallback(async () => {
    try {
      const wsQuery = selectedWorkspaceId ? `?workspace_id=${encodeURIComponent(selectedWorkspaceId)}` : '';
      const [ctx, ov, sess] = await Promise.all([
        apiGet<any>(`/context${wsQuery}`),
        apiGet<any>('/overview'),
        apiGet<any[]>(`/sessions${wsQuery}`).catch(() => []),
      ]);
      setWorkspaces(ctx.workspaces || []);
      setOverview(ov);
      if (Array.isArray(sess)) {
        setSessions(sess);
      }
    } catch (err: any) {
      showToast(err.message || 'Failed to connect to Engineering Cockpit Backend (:8765)', 'error');
    }
  }, [selectedWorkspaceId]);

  const loadRegistry = useCallback(async () => {
    try {
      const wsParam = selectedWorkspaceId ? `workspace_id=${selectedWorkspaceId}&` : '';
      const catParam = activeCategory !== 'ALL' ? `category=${activeCategory}&` : '';
      const stParam = statusFilter ? `registry_status=${statusFilter}&` : '';
      const qParam = searchQuery ? `search=${encodeURIComponent(searchQuery)}&` : '';

      const [sum, list] = await Promise.all([
        apiGet<any>(`/registry/summary${selectedWorkspaceId ? `?workspace_id=${selectedWorkspaceId}` : ''}`),
        apiGet<ResourceItem[]>(`/registry/resources?${wsParam}${catParam}${stParam}${qParam}`),
      ]);
      setRegistrySummary(sum);
      setResources(list);
    } catch (err: any) {
      showToast(err.message || 'Failed to load Resource Registry', 'error');
    }
  }, [selectedWorkspaceId, activeCategory, statusFilter, searchQuery]);

  const loadDomainData = useCallback(async () => {
    setLoading(true);
    try {
      await loadContextAndOverview();
      const wsQuery = selectedWorkspaceId ? `?workspace_id=${encodeURIComponent(selectedWorkspaceId)}` : '';
      if (activeDomain === 'REGISTRY') {
        await loadRegistry();
        if (registryViewMode === 'GRAPH') {
          const g = await apiGet<any>(`/graph${wsQuery}`);
          setGraphData(g);
        }
      } else if (activeDomain === 'OBSERVABILITY') {
        const al = await apiGet<any[]>(`/alerts${wsQuery}`);
        setAlerts(al);
      } else if (activeDomain === 'SESSIONS') {
        const ss = await apiGet<any[]>(`/sessions${wsQuery}`);
        setSessions(ss);
      } else if (activeDomain === 'AUDIT') {
        const au = await apiGet<any[]>(`/audit-logs${wsQuery}`);
        setAuditLogs(au);
      } else if (activeDomain === 'SETTINGS') {
        const sh = await apiGet<any>('/self-health');
        setSelfHealth(sh);
      }
    } finally {
      setLoading(false);
    }
  }, [activeDomain, registryViewMode, selectedWorkspaceId, loadContextAndOverview, loadRegistry]);

  useEffect(() => {
    loadDomainData();
  }, [loadDomainData]);

  // ADR-047: Live Server-Sent Events (SSE) Telemetry & Event Stream
  useEffect(() => {
    let es: EventSource | null = null;
    try {
      es = new EventSource('http://127.0.0.1:8765/api/v1/stream/events');
      es.onopen = () => setSseConnected(true);
      es.onmessage = (evt) => {
        setSseConnected(true);
        try {
          const data = JSON.parse(evt.data);
          setOverview((prev: any) => {
            if (!prev) return prev;
            return {
              ...prev,
              counts: {
                ...prev.counts,
                open_alerts: data.open_alerts ?? prev.counts.open_alerts,
              },
              host_resources: {
                ...prev.host_resources,
                cpu: { ...prev.host_resources.cpu, percent: data.cpu_percent ?? prev.host_resources.cpu.percent },
                memory: {
                  ...prev.host_resources.memory,
                  percent: data.memory_percent ?? prev.host_resources.memory.percent,
                  available_gb: data.available_gb ?? prev.host_resources.memory.available_gb,
                },
              },
            };
          });
        } catch {
          // ignore parse error
        }
      };
      es.onerror = () => setSseConnected(false);
    } catch {
      setSseConnected(false);
    }
    return () => {
      if (es) es.close();
    };
  }, []);

  // ADR-046: Unified Global Search
  useEffect(() => {
    if (!globalSearchText.trim()) {
      setGlobalSearchResults(null);
      return;
    }
    const timer = setTimeout(async () => {
      try {
        const wsParam = selectedWorkspaceId ? `&workspace_id=${selectedWorkspaceId}` : '';
        const res = await apiGet<any>(`/search?q=${encodeURIComponent(globalSearchText)}${wsParam}`);
        setGlobalSearchResults(res);
      } catch {
        // ignore
      }
    }, 220);
    return () => clearTimeout(timer);
  }, [globalSearchText, selectedWorkspaceId]);

  // ADR-004: Hybrid Context-Preserving Workspace Switching
  const handleWorkspaceSwitch = (newWsId: string | null) => {
    setSelectedWorkspaceId(newWsId);
    if (activeDomain === 'RESOURCE_DETAIL' && detailData && newWsId) {
      const belongs = (detailData.shared_shell?.associations || []).some(
        (a: any) => a.workspace_id === newWsId
      );
      if (!belongs) {
        setActiveDomain('OVERVIEW');
        showToast('Resource not associated with target workspace; redirected to Global Overview (ADR-004)', 'info');
      }
    }
  };

  // ADR-013: Open Side Drawer Quick Inspection
  const handleQuickInspect = async (resourceId: string) => {
    try {
      const data = await apiGet<any>(`/resources/${resourceId}/quick-inspect`);
      setDrawerResource(data);
    } catch (err: any) {
      showToast(err.message, 'error');
    }
  };

  // ADR-013 & ADR-014: Open Full Dedicated Detail Page
  const handleOpenDetail = async (resourceId: string, initialTab: string = 'Overview') => {
    try {
      setLoading(true);
      const data = await apiGet<any>(`/resources/${resourceId}/detail`);
      setDetailData(data);
      const availableTabs: string[] = data.specialized?.tabs || ['Overview', 'Relationships', 'Configuration', 'Activity'];
      setActiveDetailTab(availableTabs.includes(initialTab) ? initialTab : 'Overview');
      setDrawerResource(null);
      setActiveDomain('RESOURCE_DETAIL');
    } catch (err: any) {
      showToast(err.message, 'error');
    } finally {
      setLoading(false);
    }
  };

  const runActionItemNow = async (action: AllowedActionItem, forceConfirmedBody: boolean = false) => {
    try {
      const apiPath = action.endpoint.replace(/^\/api\/v1/, '');
      const bodyPayload =
        forceConfirmedBody && action.body ? { ...action.body, confirmed: true } : action.body || undefined;
      const res = await apiPost<any>(apiPath, bodyPayload);
      if (res?.status === 'CONFIRMATION_REQUIRED' && !forceConfirmedBody) {
        setConfirmRequest({
          title: `Confirm ${action.risk_level} Action`,
          actionName: action.action_name,
          riskLevel: action.risk_level,
          targetLabel: detailData?.shared_shell?.canonical_name || undefined,
          description: res.message || `Execute ${action.label}?`,
          confirmLabel: action.label,
          onConfirm: async () => {
            await runActionItemNow(action, true);
          },
        });
        return;
      }
      if (res?.status === 'BLOCKED') {
        showToast(res.message || `${action.label} blocked.`, 'warn');
        return;
      }
      showToast(res?.message || `${action.label} completed.`, 'info');
      if (detailData?.shared_shell?.id) {
        const refreshed = await apiGet<any>(`/resources/${detailData.shared_shell.id}/detail`);
        setDetailData(refreshed);
      }
      await loadDomainData();
    } catch (err: any) {
      showToast(`Action failed: ${err.message}`, 'error');
    }
  };

  const handleExecuteActionItem = async (action: AllowedActionItem) => {
    if (!action.enabled) {
      showToast(action.blocked_reason || 'Action blocked by governance policy.', 'warn');
      return;
    }
    if (action.requires_confirmation) {
      setConfirmRequest({
        title: `Confirm ${action.risk_level} Action`,
        actionName: action.action_name,
        riskLevel: action.risk_level,
        targetLabel: detailData?.shared_shell?.canonical_name || undefined,
        description: `Execute "${action.label}" against ${detailData?.shared_shell?.canonical_name || 'resource'}?`,
        confirmLabel: action.label,
        onConfirm: async () => {
          setConfirmRequest(null);
          await runActionItemNow(action, true);
        },
      });
      return;
    }
    await runActionItemNow(action, false);
  };

  // Trigger Workspace Scan (ADR-006, ADR-010, ADR-016)
  const handleRescanWorkspace = async (workspaceId?: string) => {
    const targetWs = workspaceId || selectedWorkspaceId || workspaces[0]?.id;
    if (!targetWs) return;
    try {
      setLoading(true);
      const res = await apiPost<any>(`/workspaces/${targetWs}/scan?auto_register=false`);
      showToast(
        `Scan complete: ${res.repositories_found} Git repos & ${res.ntfs_junctions_detected?.length || 0} NTFS junctions verified read-only.`,
        'info'
      );
      await loadDomainData();
    } catch (err: any) {
      showToast(err.message, 'error');
    } finally {
      setLoading(false);
    }
  };

  // Execute Action via Action Orchestrator (ADR-021, ADR-022)
  const handleExecuteAction = async (
    actionName: string,
    resourceId?: string,
    confirmed: boolean = false
  ) => {
    try {
      const res = await apiPost<any>('/actions/execute', {
        action_name: actionName,
        workspace_id: selectedWorkspaceId,
        resource_id: resourceId,
        confirmed,
      });
      if (res.status === 'CONFIRMATION_REQUIRED') {
        setConfirmRequest({
          title: 'Confirm Action Execution (ADR-021)',
          actionName,
          riskLevel: (res.risk_level || 'CONFIRMED') as RiskConfirmRequest['riskLevel'],
          targetLabel: resourceId || undefined,
          description: res.message || `Proceed with '${actionName}'?`,
          confirmLabel: 'Confirm & Execute',
          onConfirm: async () => {
            setConfirmRequest(null);
            await handleExecuteAction(actionName, resourceId, true);
          },
        });
        return;
      }
      if (res.status === 'BLOCKED') {
        showToast(res.message, 'warn');
      } else {
        showToast(res.message, 'info');
      }
      await loadDomainData();
      if (activeDomain === 'RESOURCE_DETAIL' && resourceId) {
        await handleOpenDetail(resourceId);
      }
    } catch (err: any) {
      showToast(err.message, 'error');
    }
  };

  const handleConfirmAllCandidates = async () => {
    try {
      const res = await apiPost<any>(
        `/registry/candidates/confirm-all${selectedWorkspaceId ? `?workspace_id=${selectedWorkspaceId}` : ''}`
      );
      showToast(`Confirmed ${res.confirmed_count} candidate resources into REGISTERED status.`, 'info');
      await loadRegistry();
    } catch (err: any) {
      showToast(err.message, 'error');
    }
  };

  const handleBackupDatabase = async () => {
    try {
      const res = await apiPost<any>('/backup');
      showToast(`SQLite WAL Backup created (${res.size_kb} KB): ${res.backup_file}`, 'info');
    } catch (err: any) {
      showToast(err.message, 'error');
    }
  };

  const renderHealthBadge = (status: string) => {
    const colors: Record<string, string> = {
      HEALTHY: 'bg-emerald-500/15 text-emerald-400 border-emerald-500/30',
      WARNING: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
      CRITICAL: 'bg-rose-500/15 text-rose-400 border-rose-500/30',
      STOPPED: 'bg-slate-800 text-slate-400 border-slate-700',
      UNAVAILABLE: 'bg-rose-500/15 text-rose-400 border-rose-500/30',
      UNKNOWN: 'bg-slate-800 text-slate-400 border-slate-700',
    };
    return (
      <span
        className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-medium border ${
          colors[status] || colors.UNKNOWN
        }`}
      >
        <span
          className={`w-1.5 h-1.5 rounded-full ${
            status === 'HEALTHY'
              ? 'bg-emerald-400'
              : status === 'WARNING'
              ? 'bg-amber-400'
              : status === 'CRITICAL'
              ? 'bg-rose-400'
              : 'bg-slate-400'
          }`}
        />
        {status}
      </span>
    );
  };

  const renderRegistryStatusBadge = (status: string) => {
    const map: Record<string, string> = {
      REGISTERED: 'bg-blue-500/15 text-blue-300 border-blue-500/30',
      CANDIDATE: 'bg-purple-500/15 text-purple-300 border-purple-500/30',
      CHANGED: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
      UNAVAILABLE: 'bg-rose-500/15 text-rose-300 border-rose-500/30',
      ARCHIVED: 'bg-slate-800 text-slate-400 border-slate-700',
    };
    return (
      <span className={`px-2 py-0.5 rounded text-xs font-medium border ${map[status] || map.REGISTERED}`}>
        {status}
      </span>
    );
  };

  return (
    <div className="min-h-screen flex flex-col bg-slate-950 text-slate-100">
      {/* Top Global Navigation & Workspace Context Selector (ADR-002, ADR-004, ADR-027) */}
      <header className="h-14 border-b border-slate-800/80 bg-slate-900/80 backdrop-blur px-4 flex items-center justify-between sticky top-0 z-30">
        <div className="flex items-center gap-4">
          <div
            onClick={() => setActiveDomain('OVERVIEW')}
            className="flex items-center gap-2.5 cursor-pointer"
          >
            <div className="w-8 h-8 rounded-lg bg-blue-600/20 border border-blue-500/40 flex items-center justify-center text-blue-400">
              <Terminal className="w-4 h-4" />
            </div>
            <div>
              <div className="font-semibold text-sm tracking-wide flex items-center gap-2">
                ENGINEERING COCKPIT
                <span className="text-[10px] px-1.5 py-0.5 rounded bg-blue-500/20 text-blue-300 border border-blue-500/30">
                  v0.1 Local-First
                </span>
              </div>
              <div className="text-[11px] text-slate-400">
                Observe · Understand · Manage · Coordinate
              </div>
            </div>
          </div>

          <div className="h-5 w-px bg-slate-800 mx-1" />

          {/* Workspace Context Switcher (ADR-002 & ADR-004) */}
          <div className="flex items-center gap-2 bg-slate-950 border border-slate-800 rounded-lg px-2.5 py-1">
            <Globe className="w-3.5 h-3.5 text-blue-400" />
            <span className="text-xs text-slate-400">Context:</span>
            <select
              value={selectedWorkspaceId || 'GLOBAL'}
              onChange={(e) =>
                handleWorkspaceSwitch(e.target.value === 'GLOBAL' ? null : e.target.value)
              }
              className="bg-transparent text-xs font-medium text-slate-100 focus:outline-none cursor-pointer"
            >
              <option value="GLOBAL" className="bg-slate-900">
                Global Context (All Ecosystems)
              </option>
              {workspaces.map((w) => (
                <option key={w.id} value={w.id} className="bg-slate-900">
                  Workspace: {w.name}
                </option>
              ))}
            </select>
          </div>
        </div>

        <div className="flex items-center gap-2.5">
          {/* Global Unified Search Input (ADR-046) */}
          <div className="relative hidden lg:block w-60">
            <Search className="w-3.5 h-3.5 text-slate-500 absolute left-2.5 top-1/2 -translate-y-1/2" />
            <input
              ref={searchInputRef}
              type="text"
              value={globalSearchText}
              onChange={(e) => setGlobalSearchText(e.target.value)}
              placeholder="Search (Ctrl+K) — repos, alerts, events, sessions..."
              className="w-full pl-8 pr-6 py-1 rounded-lg bg-slate-950 border border-slate-800 text-xs text-slate-100 focus:outline-none focus:border-blue-500"
            />
            {globalSearchText && (
              <button
                onClick={() => {
                  setGlobalSearchText('');
                  setGlobalSearchResults(null);
                }}
                className="absolute right-2 top-1/2 -translate-y-1/2 text-slate-500 hover:text-slate-300"
              >
                <X className="w-3 h-3" />
              </button>
            )}
            {globalSearchResults && (
              <div className="absolute right-0 mt-1.5 w-96 rounded-xl bg-slate-900 border border-slate-700 shadow-2xl p-3 z-50 text-xs space-y-2 max-h-96 overflow-y-auto">
                <div className="font-semibold text-slate-300 border-b border-slate-800 pb-1">
                  Resources ({globalSearchResults.resources?.length || 0})
                </div>
                {(globalSearchResults.resources || []).map((r: any) => (
                  <button
                    key={r.id}
                    onClick={() => {
                      setGlobalSearchText('');
                      setGlobalSearchResults(null);
                      handleOpenDetail(r.id);
                    }}
                    className="w-full text-left p-1.5 rounded hover:bg-slate-800 flex items-center justify-between"
                  >
                    <span className="font-medium text-slate-100 truncate">{r.canonical_name}</span>
                    <span className="font-mono text-[10px] px-1.5 py-0.5 rounded bg-slate-800 text-blue-300">
                      {r.resource_type}
                    </span>
                  </button>
                ))}
                {globalSearchResults.alerts?.length > 0 && (
                  <>
                    <div className="font-semibold text-amber-300 border-b border-slate-800 pb-1 pt-1">
                      Alerts ({globalSearchResults.alerts.length})
                    </div>
                    {globalSearchResults.alerts.map((a: any) => (
                      <button
                        key={a.id}
                        onClick={() => {
                          setGlobalSearchText('');
                          setGlobalSearchResults(null);
                          setActiveDomain('OBSERVABILITY');
                        }}
                        className="w-full text-left p-1.5 rounded hover:bg-slate-800 text-slate-200 truncate block"
                      >
                        [{a.severity}] {a.title}
                      </button>
                    ))}
                  </>
                )}
                {globalSearchResults.events?.length > 0 && (
                  <>
                    <div className="font-semibold text-cyan-300 border-b border-slate-800 pb-1 pt-1">
                      Events ({globalSearchResults.events.length})
                    </div>
                    {globalSearchResults.events.map((ev: any) => (
                      <button
                        key={ev.id}
                        onClick={() => {
                          setGlobalSearchText('');
                          setGlobalSearchResults(null);
                          setLogsSubTab('EVENTS');
                          setActiveDomain('LOGS');
                        }}
                        className="w-full text-left p-1.5 rounded hover:bg-slate-800 text-slate-200 truncate block"
                      >
                        [{ev.event_type}] {ev.summary}
                      </button>
                    ))}
                  </>
                )}
                {globalSearchResults.sessions?.length > 0 && (
                  <>
                    <div className="font-semibold text-purple-300 border-b border-slate-800 pb-1 pt-1">
                      Sessions ({globalSearchResults.sessions.length})
                    </div>
                    {globalSearchResults.sessions.map((s: any) => (
                      <button
                        key={s.id}
                        onClick={() => {
                          setGlobalSearchText('');
                          setGlobalSearchResults(null);
                          setActiveDomain('SESSIONS');
                        }}
                        className="w-full text-left p-1.5 rounded hover:bg-slate-800 text-slate-200 truncate block"
                      >
                        {s.session_code} — {s.title}
                      </button>
                    ))}
                  </>
                )}
              </div>
            )}
          </div>

          <span
            className={`hidden md:inline-flex items-center gap-1.5 text-xs px-2.5 py-1 rounded-md border ${
              sseConnected
                ? 'bg-emerald-500/10 text-emerald-300 border-emerald-500/20'
                : 'bg-slate-800 text-slate-400 border-slate-700'
            }`}
            title="ADR-047 Real-Time SSE Event Stream"
          >
            <span
              className={`w-1.5 h-1.5 rounded-full ${
                sseConnected ? 'bg-emerald-400 animate-pulse' : 'bg-slate-500'
              }`}
            />
            {sseConnected ? 'SSE Live' : 'Read-Only'}
          </span>

          {/* ADR-060: Operator Auth Status & Unlock Button */}
          <button
            onClick={() => setIsAuthModalOpen(true)}
            className={`inline-flex items-center gap-1.5 text-xs px-2.5 py-1 rounded-md border transition ${
              hasOperatorToken
                ? 'bg-emerald-500/10 text-emerald-300 border-emerald-500/30 hover:bg-emerald-500/20'
                : 'bg-amber-500/10 text-amber-300 border-amber-500/30 hover:bg-amber-500/20'
            }`}
            title={
              hasOperatorToken
                ? 'Operator mode active (Click to manage credentials)'
                : 'Read-only viewer mode (Click to enter operator key)'
            }
          >
            {hasOperatorToken ? (
              <>
                <ShieldCheck className="w-3.5 h-3.5 text-emerald-400" />
                <span>Operator</span>
              </>
            ) : (
              <>
                <KeyRound className="w-3.5 h-3.5 text-amber-400" />
                <span>Unlock</span>
              </>
            )}
          </button>

          <button
            onClick={() => handleRescanWorkspace()}
            disabled={loading}
            title="Read-only discovery scan (ADR-016)"
            className="inline-flex items-center gap-1.5 text-xs px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 transition max-w-[200px]"
          >
            <RefreshCw className={`w-3.5 h-3.5 shrink-0 ${loading ? 'animate-spin text-blue-400' : ''}`} />
            <span className="truncate">
              Rescan {workspaces.find((w) => w.id === selectedWorkspaceId)?.name || 'Workspace'}
            </span>
          </button>

          <button
            onClick={handleBackupDatabase}
            className="inline-flex items-center gap-1.5 text-xs px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 transition"
          >
            <Database className="w-3.5 h-3.5 text-blue-400" />
            Backup DB
          </button>

          <button
            onClick={() => setActiveDomain('OBSERVABILITY')}
            className="relative inline-flex items-center gap-1.5 text-xs px-3 py-1.5 rounded-lg bg-amber-500/10 hover:bg-amber-500/20 text-amber-300 border border-amber-500/30 transition"
          >
            <AlertTriangle className="w-3.5 h-3.5" />
            Alerts ({overview?.counts?.open_alerts ?? 0})
          </button>
        </div>
      </header>

      {/* Toast Notification */}
      {toast && (
        <div
          className={`fixed bottom-5 right-5 z-50 px-4 py-3 rounded-xl border shadow-xl text-xs font-medium flex items-center gap-2.5 max-w-md ${
            toast.kind === 'error'
              ? 'bg-rose-950/95 border-rose-500/50 text-rose-200'
              : toast.kind === 'warn'
              ? 'bg-amber-950/95 border-amber-500/50 text-amber-200'
              : 'bg-slate-900/95 border-blue-500/50 text-blue-100'
          }`}
        >
          <Sparkles className="w-4 h-4 shrink-0 text-blue-400" />
          <span>{toast.text}</span>
        </div>
      )}

      <div className="flex flex-1 min-h-0">
        {/* Left Domain Sidebar — Canonical 5-Group / 12-Destination Architecture (ADR-001) */}
        <aside className="w-60 border-r border-slate-800/80 bg-slate-900/40 p-3 flex flex-col justify-between shrink-0">
          <div className="space-y-4">
            {/* Group 1: Overview (1) */}
            <div>
              <div className="px-2.5 pb-1 text-[10px] font-semibold uppercase tracking-wider text-slate-500">
                Overview
              </div>
              <button
                onClick={() => setActiveDomain('OVERVIEW')}
                className={`w-full flex items-center justify-between px-3 py-2 rounded-lg text-xs font-medium transition ${
                  activeDomain === 'OVERVIEW'
                    ? 'bg-blue-600/20 text-blue-300 border border-blue-500/30'
                    : 'text-slate-400 hover:bg-slate-800/60 hover:text-slate-200'
                }`}
              >
                <span className="flex items-center gap-2.5">
                  <LayoutDashboard className="w-4 h-4" />
                  Overview
                </span>
                <span className="text-[10px] px-1.5 py-0.5 rounded bg-slate-800 text-slate-400">
                  Global
                </span>
              </button>
            </div>

            {/* Group 2: Workspace (3) */}
            <div>
              <div className="px-2.5 pb-1 text-[10px] font-semibold uppercase tracking-wider text-slate-500">
                Workspace
              </div>
              <div className="space-y-1">
                <button
                  onClick={() => {
                    setActiveCategory('ALL');
                    setRegistryViewMode('TABLE');
                    setActiveDomain('REGISTRY');
                  }}
                  className={`w-full flex items-center justify-between px-3 py-2 rounded-lg text-xs font-medium transition ${
                    activeDomain === 'REGISTRY' && activeCategory !== 'REPOSITORY'
                      ? 'bg-blue-600/20 text-blue-300 border border-blue-500/30'
                      : 'text-slate-400 hover:bg-slate-800/60 hover:text-slate-200'
                  }`}
                >
                  <span className="flex items-center gap-2.5">
                    <Boxes className="w-4 h-4" />
                    Resource Registry
                  </span>
                  <span className="text-[10px] px-1.5 py-0.5 rounded bg-slate-800 text-slate-300">
                    {overview?.counts?.total_resources ?? 0}
                  </span>
                </button>

                <button
                  onClick={() => {
                    setActiveCategory('REPOSITORY');
                    setRegistryViewMode('TABLE');
                    setActiveDomain('REGISTRY');
                  }}
                  className={`w-full flex items-center justify-between px-3 py-2 rounded-lg text-xs font-medium transition ${
                    activeDomain === 'REGISTRY' && activeCategory === 'REPOSITORY'
                      ? 'bg-blue-600/20 text-blue-300 border border-blue-500/30'
                      : 'text-slate-400 hover:bg-slate-800/60 hover:text-slate-200'
                  }`}
                >
                  <span className="flex items-center gap-2.5">
                    <FolderGit2 className="w-4 h-4" />
                    Repositories
                  </span>
                  <span className="text-[10px] px-1.5 py-0.5 rounded bg-slate-800 text-slate-300">
                    {overview?.counts?.total_repositories ?? 0}
                  </span>
                </button>

                <button
                  onClick={() => setActiveDomain('WORKSPACES')}
                  className={`w-full flex items-center justify-between px-3 py-2 rounded-lg text-xs font-medium transition ${
                    activeDomain === 'WORKSPACES'
                      ? 'bg-blue-600/20 text-blue-300 border border-blue-500/30'
                      : 'text-slate-400 hover:bg-slate-800/60 hover:text-slate-200'
                  }`}
                >
                  <span className="flex items-center gap-2.5">
                    <Layers className="w-4 h-4" />
                    Projects & Workspaces
                  </span>
                  <span className="text-[10px] px-1.5 py-0.5 rounded bg-slate-800 text-slate-300">
                    {workspaces.length}
                  </span>
                </button>
              </div>
            </div>

            {/* Group 3: Operations (3) */}
            <div>
              <div className="px-2.5 pb-1 text-[10px] font-semibold uppercase tracking-wider text-slate-500">
                Operations
              </div>
              <div className="space-y-1">
                <button
                  onClick={() => setActiveDomain('RUNTIME')}
                  className={`w-full flex items-center justify-between px-3 py-2 rounded-lg text-xs font-medium transition ${
                    activeDomain === 'RUNTIME'
                      ? 'bg-cyan-600/20 text-cyan-300 border border-cyan-500/30'
                      : 'text-slate-400 hover:bg-slate-800/60 hover:text-slate-200'
                  }`}
                >
                  <span className="flex items-center gap-2.5">
                    <Server className="w-4 h-4 text-emerald-400" />
                    Runtime & Services
                  </span>
                  <span className="text-[10px] px-1.5 py-0.5 rounded bg-slate-800 text-emerald-300">
                    {overview?.counts?.running_services ?? 0}/{overview?.counts?.total_services ?? 0}
                  </span>
                </button>

                <button
                  onClick={() => setActiveDomain('OBSERVABILITY')}
                  className={`w-full flex items-center justify-between px-3 py-2 rounded-lg text-xs font-medium transition ${
                    activeDomain === 'OBSERVABILITY'
                      ? 'bg-blue-600/20 text-blue-300 border border-blue-500/30'
                      : 'text-slate-400 hover:bg-slate-800/60 hover:text-slate-200'
                  }`}
                >
                  <span className="flex items-center gap-2.5">
                    <AlertTriangle className="w-4 h-4 text-amber-400" />
                    System Observability
                  </span>
                  <span className="text-[10px] px-1.5 py-0.5 rounded bg-amber-500/20 text-amber-300">
                    {overview?.counts?.open_alerts ?? 0}
                  </span>
                </button>

                <button
                  onClick={() => {
                    setLogSourceHint(null);
                    setLogsSubTab('LOGS');
                    setActiveDomain('LOGS');
                  }}
                  className={`w-full flex items-center justify-between px-3 py-2 rounded-lg text-xs font-medium transition ${
                    activeDomain === 'LOGS'
                      ? 'bg-emerald-600/20 text-emerald-300 border border-emerald-500/30'
                      : 'text-slate-400 hover:bg-slate-800/60 hover:text-slate-200'
                  }`}
                >
                  <span className="flex items-center gap-2.5">
                    <Terminal className="w-4 h-4 text-cyan-400" />
                    Logs & Events
                  </span>
                  <span className="text-[10px] px-1.5 py-0.5 rounded bg-slate-800 text-cyan-300">
                    SSE
                  </span>
                </button>
              </div>
            </div>

            {/* Group 4: Engineering (3) */}
            <div>
              <div className="px-2.5 pb-1 text-[10px] font-semibold uppercase tracking-wider text-slate-500">
                Engineering
              </div>
              <div className="space-y-1">
                <button
                  onClick={() => setActiveDomain('QUALITY')}
                  className={`w-full flex items-center gap-2.5 px-3 py-2 rounded-lg text-xs font-medium transition ${
                    activeDomain === 'QUALITY'
                      ? 'bg-emerald-600/20 text-emerald-300 border border-emerald-500/30'
                      : 'text-slate-400 hover:bg-slate-800/60 hover:text-slate-200'
                  }`}
                >
                  <CheckCircle2 className="w-4 h-4 text-emerald-400" />
                  Quality & Testing
                </button>

                <button
                  onClick={() => setActiveDomain('AGENTS')}
                  className={`w-full flex items-center gap-2.5 px-3 py-2 rounded-lg text-xs font-medium transition ${
                    activeDomain === 'AGENTS'
                      ? 'bg-purple-600/20 text-purple-300 border border-purple-500/30'
                      : 'text-slate-400 hover:bg-slate-800/60 hover:text-slate-200'
                  }`}
                >
                  <Bot className="w-4 h-4 text-cyan-400" />
                  AI Agents
                </button>

                <button
                  onClick={() => setActiveDomain('SESSIONS')}
                  className={`w-full flex items-center gap-2.5 px-3 py-2 rounded-lg text-xs font-medium transition ${
                    activeDomain === 'SESSIONS'
                      ? 'bg-blue-600/20 text-blue-300 border border-blue-500/30'
                      : 'text-slate-400 hover:bg-slate-800/60 hover:text-slate-200'
                  }`}
                >
                  <FileCode2 className="w-4 h-4 text-purple-400" />
                  Knowledge Base & Sessions
                </button>
              </div>
            </div>

            {/* Group 5: System (2) */}
            <div>
              <div className="px-2.5 pb-1 text-[10px] font-semibold uppercase tracking-wider text-slate-500">
                System
              </div>
              <div className="space-y-1">
                <button
                  onClick={() => setActiveDomain('AUDIT')}
                  className={`w-full flex items-center gap-2.5 px-3 py-2 rounded-lg text-xs font-medium transition ${
                    activeDomain === 'AUDIT'
                      ? 'bg-blue-600/20 text-blue-300 border border-blue-500/30'
                      : 'text-slate-400 hover:bg-slate-800/60 hover:text-slate-200'
                  }`}
                >
                  <Activity className="w-4 h-4" />
                  Activity History & Audit
                </button>

                <button
                  onClick={() => setActiveDomain('SETTINGS')}
                  className={`w-full flex items-center gap-2.5 px-3 py-2 rounded-lg text-xs font-medium transition ${
                    activeDomain === 'SETTINGS'
                      ? 'bg-blue-600/20 text-blue-300 border border-blue-500/30'
                      : 'text-slate-400 hover:bg-slate-800/60 hover:text-slate-200'
                  }`}
                >
                  <Settings className="w-4 h-4 text-emerald-400" />
                  Settings & Configuration
                </button>
              </div>
            </div>
          </div>

          <div className="p-3 rounded-xl bg-slate-900 border border-slate-800 text-[11px] text-slate-400 space-y-1">
            <div className="font-semibold text-slate-200 flex items-center justify-between">
              <span>ADR-001..056 Active</span>
              <span className="w-2 h-2 rounded-full bg-emerald-400" />
            </div>
            <div>SQLite WAL · Zero Git Mutation</div>
            <div className="text-[10px] text-slate-500 truncate">
              Root: C:\laragon\www
            </div>
          </div>
        </aside>

        {/* Main Content Viewport */}
        <main className="flex-1 p-6 overflow-y-auto space-y-6">
          {/* 1. HYBRID HOME EXPERIENCE: ENGINEERING OVERVIEW (ADR-001, ADR-002, ADR-026) */}
          {activeDomain === 'OVERVIEW' && overview && (
            <div className="space-y-6">
              <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
                <div>
                  <h1 className="text-xl font-bold text-slate-100 flex items-center gap-2.5">
                    Engineering Ecosystem Overview
                    {renderHealthBadge(overview.workspace_health)}
                  </h1>
                  <p className="text-xs text-slate-400 mt-1">
                    Global visibility across registered repositories, local host resources, active ports, and uncommitted changes (ADR-002 & ADR-026).
                  </p>
                </div>
              </div>

              {/* Top Metric Cards */}
              <OverviewTopMetrics
                overview={overview}
                onOpenRepositories={() => {
                  setActiveCategory('REPOSITORY');
                  setRegistryViewMode('TABLE');
                  setActiveDomain('REGISTRY');
                }}
                onOpenRuntime={() => setActiveDomain('RUNTIME')}
                onOpenAlerts={() => setActiveDomain('OBSERVABILITY')}
              />

              {/* Toolchain Split Alert Banner (From firstofall.html Discovery Audit) */}
              {overview.toolchains?.php?.split_detected && (
                <div className="p-3.5 rounded-xl bg-blue-950/40 border border-blue-500/30 flex items-center justify-between text-xs">
                  <div className="flex items-center gap-3">
                    <Wrench className="w-4 h-4 text-blue-400 shrink-0" />
                    <div>
                      <span className="font-semibold text-blue-200">
                        Toolchain Guard Active (ADR-049):
                      </span>{' '}
                      <span className="text-slate-300">
                        Detected Windows PATH PHP split (`{overview.toolchains.php.system_path_binary}`). Cockpit automatically routed PHP/Laravel resources to{' '}
                        <code className="px-1.5 py-0.5 rounded bg-slate-900 text-emerald-300">
                          {overview.toolchains.php.preferred_binary}
                        </code>{' '}
                        with `pdo_sqlite` & `curl`.
                      </span>
                    </div>
                  </div>
                </div>
              )}

              {/* Actionable Overview Row: Priority Alerts, Active Session & Running Services (ADR-026) */}
              <ActionableOverviewPanels
                overview={overview}
                sessions={sessions}
                onOpenDetail={handleOpenDetail}
                onQuickInspect={handleQuickInspect}
                onNavigateAlerts={() => setActiveDomain('OBSERVABILITY')}
                onNavigateRuntime={() => setActiveDomain('RUNTIME')}
                onNavigateSessions={() => setActiveDomain('SESSIONS')}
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
                      onClick={() => {
                        setActiveCategory('REPOSITORY');
                        setActiveDomain('REGISTRY');
                      }}
                      className="text-xs text-blue-400 hover:underline flex items-center gap-1"
                    >
                      View all <ArrowRight className="w-3 h-3" />
                    </button>
                  </div>

                  <div className="divide-y divide-slate-800/80">
                    {overview.attention_repositories.map((repo: ResourceItem) => (
                      <div
                        key={repo.id}
                        className="py-2.5 flex items-center justify-between gap-4 text-xs"
                      >
                        <div className="min-w-0">
                          <div className="flex items-center gap-2">
                            <button
                              onClick={() => handleOpenDetail(repo.id)}
                              className="font-semibold text-slate-100 hover:text-blue-400 transition truncate"
                            >
                              {repo.canonical_name}
                            </button>
                            <span className="px-2 py-0.5 rounded bg-slate-800 text-slate-300 font-mono text-[11px]">
                              {repo.state_summary?.branch || 'main'}
                            </span>
                            {(repo.metadata?.frameworks || []).map((fw: string) => (
                              <span
                                key={fw}
                                className="px-1.5 py-0.5 rounded bg-blue-500/10 text-blue-300 text-[10px]"
                              >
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
                            {repo.state_summary?.counts?.modified || 0}M ·{' '}
                            {repo.state_summary?.counts?.untracked || 0}U
                          </span>
                          <button
                            onClick={() => handleQuickInspect(repo.id)}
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
                                :{p.port}{' '}
                                <span className="font-sans font-normal text-slate-300">
                                  ({p.process_name})
                                </span>
                              </div>
                              <div className="text-[11px] text-slate-400">{p.known_role}</div>
                            </div>
                            <span className="text-[10px] px-2 py-0.5 rounded bg-slate-800 text-slate-400">
                              PID {p.pid || 'N/A'}
                            </span>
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
                        <div
                          key={ev.id}
                          className="p-2 rounded-lg bg-slate-950/60 border border-slate-800/80 text-xs"
                        >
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
          )}

          {/* 2. GLOBAL RESOURCE REGISTRY — 2-LAYER INTERFACE (ADR-011 & ADR-012) */}
          {activeDomain === 'REGISTRY' && (
            <div className="space-y-6">
              <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
                <div>
                  <h1 className="text-xl font-bold text-slate-100">
                    Global Resource Registry
                  </h1>
                  <p className="text-xs text-slate-400 mt-1">
                    Two-layer unified engineering inventory across Repositories, Runtime Services, Test Configs, and AI Agent Contexts (ADR-011 & ADR-012).
                  </p>
                </div>

                <div className="flex items-center gap-2 flex-wrap">
                  <div className="inline-flex rounded-lg bg-slate-900 border border-slate-800 p-0.5 text-xs">
                    <button
                      onClick={() => setRegistryViewMode('TABLE')}
                      className={`px-3 py-1.5 rounded-md font-medium transition ${
                        registryViewMode === 'TABLE'
                          ? 'bg-blue-600 text-white'
                          : 'text-slate-400 hover:text-slate-200'
                      }`}
                    >
                      Table View
                    </button>
                    <button
                      onClick={() => setRegistryViewMode('GRAPH')}
                      className={`px-3 py-1.5 rounded-md font-medium inline-flex items-center gap-1.5 transition ${
                        registryViewMode === 'GRAPH'
                          ? 'bg-blue-600 text-white'
                          : 'text-slate-400 hover:text-slate-200'
                      }`}
                    >
                      <Network className="w-3.5 h-3.5" />
                      Dependency & Impact Graph
                    </button>
                  </div>

                  {registrySummary?.by_status?.CANDIDATE > 0 && (
                    <button
                      onClick={handleConfirmAllCandidates}
                      className="inline-flex items-center gap-2 px-3.5 py-2 rounded-xl bg-purple-600 hover:bg-purple-500 text-white text-xs font-semibold shadow-lg transition"
                    >
                      <CheckCircle2 className="w-4 h-4" />
                      Approve All {registrySummary.by_status.CANDIDATE} Candidates (ADR-016)
                    </button>
                  )}
                </div>
              </div>

              {registryViewMode === 'GRAPH' ? (
                <ImpactGraphPanel
                  nodes={graphData.nodes}
                  edges={graphData.edges}
                  onOpenDetail={handleOpenDetail}
                  onOpenQuality={(repoName) => {
                    setQualityRepoHint(repoName);
                    setActiveDomain('QUALITY');
                  }}
                />
              ) : (
                <>

              {/* Layer 1 — Unified Overview Summary Cards (ADR-012) */}
              {registrySummary && (
                <div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
                  <div
                    onClick={() => setStatusFilter('')}
                    className={`p-3.5 rounded-xl border cursor-pointer transition ${
                      statusFilter === ''
                        ? 'bg-blue-950/40 border-blue-500/40'
                        : 'bg-slate-900/60 border-slate-800'
                    }`}
                  >
                    <div className="text-[11px] text-slate-400">Total Resources</div>
                    <div className="text-xl font-bold mt-1">{registrySummary.total_resources}</div>
                  </div>
                  <div
                    onClick={() => setStatusFilter('REGISTERED')}
                    className={`p-3.5 rounded-xl border cursor-pointer transition ${
                      statusFilter === 'REGISTERED'
                        ? 'bg-blue-950/40 border-blue-500/40'
                        : 'bg-slate-900/60 border-slate-800'
                    }`}
                  >
                    <div className="text-[11px] text-blue-300">Registered</div>
                    <div className="text-xl font-bold mt-1">
                      {registrySummary.by_status?.REGISTERED ?? 0}
                    </div>
                  </div>
                  <div
                    onClick={() => setStatusFilter('CANDIDATE')}
                    className={`p-3.5 rounded-xl border cursor-pointer transition ${
                      statusFilter === 'CANDIDATE'
                        ? 'bg-purple-950/40 border-purple-500/40'
                        : 'bg-slate-900/60 border-slate-800'
                    }`}
                  >
                    <div className="text-[11px] text-purple-300">Candidates (Review)</div>
                    <div className="text-xl font-bold mt-1">
                      {registrySummary.by_status?.CANDIDATE ?? 0}
                    </div>
                  </div>
                  <div
                    onClick={() => setStatusFilter('CHANGED')}
                    className={`p-3.5 rounded-xl border cursor-pointer transition ${
                      statusFilter === 'CHANGED'
                        ? 'bg-amber-950/40 border-amber-500/40'
                        : 'bg-slate-900/60 border-slate-800'
                    }`}
                  >
                    <div className="text-[11px] text-amber-300">Changed</div>
                    <div className="text-xl font-bold mt-1">
                      {registrySummary.by_status?.CHANGED ?? 0}
                    </div>
                  </div>
                  <div
                    onClick={() => setStatusFilter('UNAVAILABLE')}
                    className={`p-3.5 rounded-xl border cursor-pointer transition ${
                      statusFilter === 'UNAVAILABLE'
                        ? 'bg-rose-950/40 border-rose-500/40'
                        : 'bg-slate-900/60 border-slate-800'
                    }`}
                  >
                    <div className="text-[11px] text-rose-300">Unavailable</div>
                    <div className="text-xl font-bold mt-1">
                      {registrySummary.by_status?.UNAVAILABLE ?? 0}
                    </div>
                  </div>
                </div>
              )}

              {/* Layer 2 — Category Tabs & Search Filter Bar (ADR-012) */}
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-slate-800 pb-3">
                <div className="flex items-center gap-1.5 flex-wrap">
                  {[
                    { id: 'ALL', label: 'All Resources' },
                    { id: 'REPOSITORY', label: 'Repositories' },
                    { id: 'SERVICE', label: 'Services' },
                    { id: 'DATABASE', label: 'Databases' },
                    { id: 'ENVIRONMENT', label: 'Environments' },
                    { id: 'TEST_CONFIG', label: 'Testing' },
                    { id: 'AI_AGENT', label: 'AI Agents' },
                  ].map((tab) => (
                    <button
                      key={tab.id}
                      onClick={() => setActiveCategory(tab.id)}
                      className={`px-3 py-1.5 rounded-lg text-xs font-medium transition ${
                        activeCategory === tab.id
                          ? 'bg-blue-600 text-white'
                          : 'bg-slate-900 text-slate-400 hover:text-slate-200 border border-slate-800'
                      }`}
                    >
                      {tab.label}
                    </button>
                  ))}
                </div>

                <div className="relative w-full sm:w-72">
                  <Search className="w-3.5 h-3.5 text-slate-500 absolute left-3 top-1/2 -translate-y-1/2" />
                  <input
                    type="text"
                    value={searchQuery}
                    onChange={(e) => setSearchQuery(e.target.value)}
                    placeholder="Search across resource types..."
                    className="w-full pl-8 pr-3 py-1.5 rounded-lg bg-slate-900 border border-slate-800 text-xs text-slate-100 focus:outline-none focus:border-blue-500"
                  />
                </div>
              </div>

              {/* Resource Table */}
              <div className="rounded-xl border border-slate-800 bg-slate-900/50 overflow-hidden">
                <table className="w-full text-left border-collapse">
                  <thead>
                    <tr className="border-b border-slate-800 text-[11px] uppercase tracking-wider text-slate-400 bg-slate-900/90">
                      <th className="py-3 px-4">Resource Name</th>
                      <th className="py-3 px-4">Type</th>
                      <th className="py-3 px-4">Registry State</th>
                      <th className="py-3 px-4">Health / Operational</th>
                      <th className="py-3 px-4">Engineering Summary</th>
                      <th className="py-3 px-4 text-right">Actions (ADR-013)</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/70 text-xs">
                    {resources.map((r) => (
                      <tr key={r.id} className="hover:bg-slate-800/40 transition">
                        <td className="py-3 px-4">
                          <button
                            onClick={() => handleOpenDetail(r.id)}
                            className="font-semibold text-slate-100 hover:text-blue-400 transition flex items-center gap-2"
                          >
                            {r.canonical_name}
                            {r.metadata?.is_ntfs_junction && (
                              <span className="text-[10px] px-1.5 py-0.5 rounded bg-cyan-500/15 text-cyan-300 border border-cyan-500/30">
                                NTFS Junction
                              </span>
                            )}
                          </button>
                          <div className="text-[11px] text-slate-500 truncate max-w-xs">
                            {r.physical_path}
                          </div>
                        </td>
                        <td className="py-3 px-4">
                          <span className="px-2 py-0.5 rounded bg-slate-800 text-slate-300 font-mono text-[11px]">
                            {r.resource_type}
                          </span>
                        </td>
                        <td className="py-3 px-4">{renderRegistryStatusBadge(r.registry_status)}</td>
                        <td className="py-3 px-4">{renderHealthBadge(r.health_status)}</td>
                        <td className="py-3 px-4 text-slate-300">
                          {r.resource_type === 'REPOSITORY' && (
                            <div className="flex items-center gap-2">
                              <span className="font-mono text-[11px] text-blue-300">
                                {r.state_summary?.branch || 'main'}
                              </span>
                              {r.state_summary?.is_dirty ? (
                                <span className="text-amber-300">
                                  ({r.state_summary?.counts?.total_changes || 0} uncommitted)
                                </span>
                              ) : (
                                <span className="text-emerald-400">Clean working tree</span>
                              )}
                            </div>
                          )}
                          {r.resource_type === 'SERVICE' && (
                            <div>
                              {r.state_summary?.service_kind || r.metadata?.service_kind}
                              {r.active_port ? ` · Port :${r.active_port}` : ''}
                            </div>
                          )}
                          {r.resource_type === 'DATABASE' && (
                            <div>
                              {r.metadata?.engine} · {r.metadata?.role}
                            </div>
                          )}
                          {r.resource_type === 'ENVIRONMENT' && (
                            <div>
                              {r.metadata?.profile_kind} · {r.state_summary?.isolation}
                            </div>
                          )}
                          {r.resource_type === 'TEST_CONFIG' && (
                            <div>Runner: {r.metadata?.runner}</div>
                          )}
                          {r.resource_type === 'AI_AGENT' && (
                            <div className="flex items-center gap-1 flex-wrap">
                              {(r.metadata?.governance_files || []).map((g: string) => (
                                <span
                                  key={g}
                                  className="px-1.5 py-0.5 rounded bg-slate-800 text-slate-300 text-[10px]"
                                >
                                  {g}
                                </span>
                              ))}
                            </div>
                          )}
                        </td>
                        <td className="py-3 px-4 text-right space-x-2 whitespace-nowrap">
                          {r.registry_status === 'CANDIDATE' && (
                            <button
                              onClick={() =>
                                handleExecuteAction('registry.confirm_candidate', r.id)
                              }
                              className="px-2.5 py-1 rounded bg-purple-600 hover:bg-purple-500 text-white font-medium"
                            >
                              Approve
                            </button>
                          )}
                          <button
                            onClick={() => handleQuickInspect(r.id)}
                            className="px-2.5 py-1 rounded bg-slate-800 hover:bg-slate-700 text-slate-200 inline-flex items-center gap-1"
                          >
                            <Eye className="w-3.5 h-3.5" />
                            Drawer
                          </button>
                          <button
                            onClick={() => handleOpenDetail(r.id)}
                            className="px-2.5 py-1 rounded bg-blue-600/20 hover:bg-blue-600/30 text-blue-300 border border-blue-500/30"
                          >
                            Detail Page
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
                </>
              )}
            </div>
          )}

          {/* 3. DEDICATED RESOURCE DETAIL PAGE — SHARED SHELL + SPECIALIZED CONTENT (ADR-013 & ADR-014) */}
          {activeDomain === 'RESOURCE_DETAIL' && detailData && (
            <div className="space-y-6">
              {/* Breadcrumb & Shared Shell Header (ADR-014) */}
              <div className="p-5 rounded-xl bg-slate-900/80 border border-slate-800 space-y-4">
                <div className="flex items-center justify-between">
                  <button
                    onClick={() => setActiveDomain('REGISTRY')}
                    className="text-xs text-blue-400 hover:underline"
                  >
                    ← Back to Global Resource Registry
                  </button>
                  <div className="flex items-center gap-2">
                    {renderRegistryStatusBadge(detailData.shared_shell.registry_status)}
                    {renderHealthBadge(detailData.shared_shell.health_status)}
                  </div>
                </div>

                <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
                  <div>
                    <div className="flex items-center gap-3">
                      <h1 className="text-xl font-bold text-slate-100">
                        {detailData.shared_shell.canonical_name}
                      </h1>
                      <span className="px-2 py-0.5 rounded bg-slate-800 text-slate-300 font-mono text-xs">
                        {detailData.shared_shell.resource_type}
                      </span>
                    </div>
                    <div className="text-xs text-slate-400 mt-1 font-mono">
                      Path: {detailData.shared_shell.physical_path || 'Logical Resource'} · ID:{' '}
                      {detailData.shared_shell.fingerprint}
                    </div>
                  </div>

                  {/* Dynamic Backend-Governed Actions (ADR-014, ADR-021, A2-D04) */}
                  <div className="flex flex-wrap items-center gap-2 justify-end">
                    {detailData.process_ownership?.is_external_protected && (
                      <span
                        title={detailData.process_ownership.note}
                        className="px-2.5 py-1.5 rounded-lg bg-amber-500/15 border border-amber-500/30 text-amber-300 text-[11px] font-medium flex items-center gap-1"
                      >
                        <ShieldAlert className="w-3.5 h-3.5" />
                        OBSERVED_EXTERNAL Protected
                      </span>
                    )}
                    {!detailData.telemetry_available && detailData.shared_shell.resource_type === 'SERVICE' && (
                      <span className="px-2.5 py-1.5 rounded-lg bg-cyan-500/15 border border-cyan-500/30 text-cyan-300 text-[11px] font-mono">
                        Telemetry{' '}
                        {detailData.shared_shell.health_status ||
                          detailData.process_ownership?.health_status ||
                          'UNKNOWN'}
                      </span>
                    )}
                    {(detailData.allowed_actions || []).map((act: AllowedActionItem) => (
                      <button
                        key={act.action_name}
                        disabled={!act.enabled}
                        title={act.blocked_reason || act.label}
                        onClick={() => handleExecuteActionItem(act)}
                        className={`px-3 py-1.5 rounded-lg text-xs font-medium flex items-center gap-1.5 border transition ${
                          !act.enabled
                            ? 'bg-slate-900 border-slate-800 text-slate-500 cursor-not-allowed opacity-60'
                            : act.action_name === 'registry.confirm_candidate'
                            ? 'bg-purple-600 hover:bg-purple-500 border-purple-500 text-white'
                            : act.action_name === 'service.start' || act.action_name === 'test.run'
                            ? 'bg-emerald-600/20 hover:bg-emerald-600/30 border-emerald-500/30 text-emerald-300'
                            : act.action_name === 'service.stop'
                            ? 'bg-rose-500/20 hover:bg-rose-500/30 border-rose-500/30 text-rose-300'
                            : act.risk_level === 'CONFIRMED' && act.action_name !== 'registry.archive_resource'
                            ? 'bg-amber-500/20 hover:bg-amber-500/30 border-amber-500/30 text-amber-300'
                            : 'bg-slate-800 hover:bg-slate-700 border-slate-700 text-slate-300'
                        }`}
                      >
                        {act.action_name === 'registry.archive_resource' && <Archive className="w-3.5 h-3.5" />}
                        <span>{act.label}</span>
                        {act.requires_confirmation && act.enabled && (
                          <span className="text-[10px] opacity-75">({act.risk_level})</span>
                        )}
                      </button>
                    ))}
                  </div>
                </div>

                {/* Read-Only Resource-Scoped Active Alerts (A2-D03) */}
                {(detailData.alerts || []).length > 0 && (
                  <div className="border-t border-slate-800 pt-3 space-y-2">
                    <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                      Active Resource Alerts ({detailData.alerts.length} · Read-Only)
                    </div>
                    <ResourceAlertsPanel alerts={detailData.alerts} />
                  </div>
                )}

                {/* Specialized Navigation Tabs (ADR-014) */}
                <div className="flex items-center gap-2 border-t border-slate-800 pt-3 flex-wrap">
                  {(detailData.specialized?.tabs || ['Overview', 'Relationships', 'Configuration', 'Activity']).map(
                    (tab: string) => (
                      <button
                        key={tab}
                        onClick={() => setActiveDetailTab(tab)}
                        className={`px-3 py-1.5 rounded-lg text-xs font-medium transition ${
                          activeDetailTab === tab
                            ? 'bg-blue-600 text-white'
                            : 'bg-slate-950 text-slate-400 hover:text-slate-200 border border-slate-800'
                        }`}
                      >
                        {tab}
                      </button>
                    )
                  )}
                </div>
              </div>

              {/* Specialized Tab Content */}
              {activeDetailTab === 'Overview' && (
                <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
                  <div className="p-5 rounded-xl bg-slate-900/60 border border-slate-800 space-y-3">
                    <h3 className="text-sm font-semibold text-slate-200">
                      Resource Metadata & State Summary
                    </h3>
                    <pre className="p-3 rounded-lg bg-slate-950 border border-slate-800 text-xs text-slate-300 overflow-x-auto">
                      {JSON.stringify(
                        {
                          metadata: detailData.shared_shell.metadata,
                          state_summary: detailData.shared_shell.state_summary,
                          associations: detailData.shared_shell.associations,
                        },
                        null,
                        2
                      )}
                    </pre>
                  </div>

                  {detailData.specialized?.governance_excerpt && (
                    <div className="p-5 rounded-xl bg-slate-900/60 border border-slate-800 space-y-3">
                      <h3 className="text-sm font-semibold text-slate-200 flex items-center gap-2">
                        <FileCode2 className="w-4 h-4 text-blue-400" />
                        Canonical Governance Indexed ({detailData.specialized.governance_excerpt.file})
                      </h3>
                      <pre className="p-3 rounded-lg bg-slate-950 border border-slate-800 text-xs text-slate-300 whitespace-pre-wrap max-h-80 overflow-y-auto">
                        {detailData.specialized.governance_excerpt.preview}
                      </pre>
                    </div>
                  )}
                </div>
              )}

              {activeDetailTab === 'Git' && detailData.specialized?.git && (
                <div className="p-5 rounded-xl bg-slate-900/60 border border-slate-800 space-y-4">
                  <div className="flex items-center justify-between">
                    <h3 className="text-sm font-semibold text-slate-200">
                      Read-Only Git Working Tree Inspection (`git --no-optional-locks`)
                    </h3>
                    <span className="font-mono text-xs px-2.5 py-1 rounded bg-blue-500/15 text-blue-300">
                      Branch: {detailData.specialized.git.branch}
                    </span>
                  </div>

                  {detailData.specialized.git.sensitive_warnings?.length > 0 && (
                    <div className="p-3 rounded-lg bg-amber-950/50 border border-amber-500/40 text-xs text-amber-200">
                      <strong>Sensitive File Protection Alert (ADR-028 & ADR-034):</strong>{' '}
                      {detailData.specialized.git.sensitive_warnings.join('; ')}
                    </div>
                  )}

                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
                    <div className="p-3.5 rounded-lg bg-slate-950 border border-slate-800">
                      <div className="font-semibold text-amber-300 mb-2">
                        Modified Tracked Files ({detailData.specialized.git.files?.modified?.length || 0})
                      </div>
                      <ul className="space-y-1 font-mono text-slate-300 max-h-60 overflow-y-auto">
                        {(detailData.specialized.git.files?.modified || []).map((f: string) => (
                          <li key={f}>M {f}</li>
                        ))}
                      </ul>
                    </div>
                    <div className="p-3.5 rounded-lg bg-slate-950 border border-slate-800">
                      <div className="font-semibold text-purple-300 mb-2">
                        Untracked Files ({detailData.specialized.git.files?.untracked?.length || 0})
                      </div>
                      <ul className="space-y-1 font-mono text-slate-300 max-h-60 overflow-y-auto">
                        {(detailData.specialized.git.files?.untracked || []).map((f: string) => (
                          <li key={f}>? {f}</li>
                        ))}
                      </ul>
                    </div>
                  </div>
                </div>
              )}

              {activeDetailTab === 'Diff & Compare' && detailData.specialized?.git && (
                <GitDiffViewer
                  resourceId={detailData.shared_shell.id}
                  repoName={detailData.shared_shell.canonical_name}
                  branches={detailData.specialized.git.branches || []}
                  currentBranch={detailData.specialized.git.branch || 'main'}
                  onOpenQuality={(repoName) => {
                    setQualityRepoHint(repoName);
                    setActiveDomain('QUALITY');
                  }}
                />
              )}

              {activeDetailTab === 'Branches' && detailData.specialized?.git && (
                <div className="p-5 rounded-xl bg-slate-900/60 border border-slate-800 space-y-3">
                  <h3 className="text-sm font-semibold text-slate-200">Local Git Branches</h3>
                  <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-3 text-xs">
                    {(detailData.specialized.git.branches || []).map((b: any) => (
                      <div
                        key={b.name}
                        className={`p-3 rounded-lg border flex items-center justify-between ${
                          b.is_current
                            ? 'bg-blue-950/40 border-blue-500/40 text-blue-200'
                            : 'bg-slate-950 border-slate-800 text-slate-300'
                        }`}
                      >
                        <span className="font-mono font-semibold">{b.name}</span>
                        <span className="text-[11px] text-slate-400">{b.last_activity}</span>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {activeDetailTab === 'History' && detailData.specialized?.git && (
                <div className="p-5 rounded-xl bg-slate-900/60 border border-slate-800 space-y-3">
                  <h3 className="text-sm font-semibold text-slate-200">Recent Commit History</h3>
                  <div className="divide-y divide-slate-800 text-xs">
                    {(detailData.specialized.git.recent_commits || []).map((c: any) => (
                      <div key={c.hash} className="py-2.5 flex items-center justify-between gap-4">
                        <div className="flex items-center gap-3">
                          <span className="font-mono px-2 py-0.5 rounded bg-slate-800 text-blue-300">
                            {c.hash}
                          </span>
                          <span className="text-slate-100 font-medium">{c.subject}</span>
                        </div>
                        <div className="text-slate-400 shrink-0">
                          {c.author} · {c.relative_time}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {activeDetailTab === 'Relationships' && (
                <div className="p-5 rounded-xl bg-slate-900/60 border border-slate-800 space-y-4">
                  <h3 className="text-sm font-semibold text-slate-200">
                    Resource Relationships & Impact Analysis (ADR-015)
                  </h3>
                  <RelationshipImpactSection
                    resourceId={detailData.shared_shell.id}
                    relationships={detailData.relationships}
                    onOpenDetail={handleOpenDetail}
                  />
                </div>
              )}

              {(activeDetailTab === 'Runtime' ||
                activeDetailTab === 'Process' ||
                activeDetailTab === 'Health & Triage' ||
                activeDetailTab === 'Health' ||
                activeDetailTab === 'Logs') && (
                <div className="p-5 rounded-xl bg-slate-900/60 border border-slate-800 space-y-4">
                  <ServiceRuntimePanels
                    detailData={detailData}
                    activeTab={activeDetailTab === 'Health' ? 'Health & Triage' : activeDetailTab}
                    selectedWorkspaceId={selectedWorkspaceId}
                    onExecuteActionItem={handleExecuteActionItem}
                    showToast={showToast}
                  />
                </div>
              )}

              {activeDetailTab === 'Schema & Role' && (
                <div className="p-5 rounded-xl bg-slate-900/60 border border-slate-800 space-y-4">
                  <h3 className="text-sm font-semibold text-slate-200">
                    Database Schema & Architectural Role Metadata (A2-D05 Read-Only)
                  </h3>
                  <DatabaseSchemaPanel detailData={detailData} onOpenDetail={handleOpenDetail} />
                </div>
              )}

              {activeDetailTab === 'Profile & Safeguards' && (
                <div className="p-5 rounded-xl bg-slate-900/60 border border-slate-800 space-y-4">
                  <h3 className="text-sm font-semibold text-slate-200">
                    Environment Isolation & Secret Safeguards (ADR-034)
                  </h3>
                  <EnvironmentSafeguardsPanel detailData={detailData} />
                </div>
              )}

              {activeDetailTab === 'Test Suite' && (
                <div className="p-5 rounded-xl bg-slate-900/60 border border-slate-800 space-y-4">
                  <h3 className="text-sm font-semibold text-slate-200">
                    Quality & Test Configuration Profile (ADR-036)
                  </h3>
                  <TestConfigSuitePanel
                    detailData={detailData}
                    onExecuteActionItem={handleExecuteActionItem}
                    onRequestConfirm={setConfirmRequest}
                    showToast={showToast}
                  />
                </div>
              )}

              {activeDetailTab === 'Agent Profile' && (
                <div className="p-5 rounded-xl bg-slate-900/60 border border-slate-800 space-y-4">
                  <h3 className="text-sm font-semibold text-slate-200">
                    AI Agent Context & Governance Readiness
                  </h3>
                  <AgentProfilePanel detailData={detailData} />
                </div>
              )}

              {activeDetailTab === 'Configuration' && (
                <div className="p-5 rounded-xl bg-slate-900/60 border border-slate-800">
                  <ConfigVersionPanel
                    resourceId={detailData.shared_shell.id}
                    canonicalName={detailData.shared_shell.canonical_name}
                    configurations={detailData.configurations || []}
                    onRefreshDetail={() => handleOpenDetail(detailData.shared_shell.id)}
                    onRequestConfirm={setConfirmRequest}
                    showToast={showToast}
                  />
                </div>
              )}

              {activeDetailTab === 'Activity' && (
                <div className="p-5 rounded-xl bg-slate-900/60 border border-slate-800 space-y-3">
                  <h3 className="text-sm font-semibold text-slate-200">Resource Activity History</h3>
                  <div className="space-y-2 text-xs">
                    {detailData.activity_history.map((ev: any) => (
                      <div key={ev.id} className="p-3 rounded-lg bg-slate-950 border border-slate-800 flex items-center justify-between">
                        <span>{ev.summary}</span>
                        <span className="text-slate-500">{new Date(ev.occurred_at).toLocaleString()}</span>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}

          {/* 2B. PROJECTS & WORKSPACES (ADR-002..007) */}
          {activeDomain === 'WORKSPACES' && (
            <WorkspacesDomainPanel
              selectedWorkspaceId={selectedWorkspaceId}
              candidateCount={registrySummary?.by_status?.CANDIDATE ?? 0}
              onSelectWorkspace={handleWorkspaceSwitch}
              onSelectWorkspaceAndNavigate={(wsId: string) => {
                handleWorkspaceSwitch(wsId);
                setActiveDomain('OVERVIEW');
              }}
              onOpenRegistry={() => {
                setActiveCategory('ALL');
                setRegistryViewMode('TABLE');
                setActiveDomain('REGISTRY');
              }}
              onRescanWorkspace={handleRescanWorkspace}
              onWorkspaceMutated={loadContextAndOverview}
              onRequestConfirm={setConfirmRequest}
              showToast={showToast}
            />
          )}

          {/* 3A. PHASE 3: SANDBOX RUNTIME & SELECTIVE PROFILE ORCHESTRATION (ADR-021, ADR-029, ADR-049, ADR-052) */}
          {activeDomain === 'RUNTIME' && (
            <RuntimeControlCenter
              onSelectResource={handleOpenDetail}
              onOpenLogsForResource={(canonicalName) => {
                setLogSourceHint(canonicalName);
                setLogLevelHint(null);
                setLogsSubTab('LOGS');
                setActiveDomain('LOGS');
              }}
              showToast={showToast}
            />
          )}

          {/* 3B. SYSTEM OBSERVABILITY: ALERT INBOX + MONITORING SNAPSHOTS (ADR-017..020) */}
          {activeDomain === 'OBSERVABILITY' && (
            <SystemObservabilityPanel
              alerts={alerts}
              selectedWorkspaceId={selectedWorkspaceId}
              onRefresh={loadDomainData}
              onOpenDetail={handleOpenDetail}
              onInspectLogsForResource={(sourceHint, levelHint) => {
                setLogSourceHint(sourceHint);
                setLogLevelHint(levelHint || 'ERROR');
                setLogsSubTab('LOGS');
                setActiveDomain('LOGS');
              }}
              showToast={showToast}
            />
          )}

          {/* 3C. LOGS & ENGINEERING EVENTS (ADR-031, ADR-034, ADR-047) */}
          {activeDomain === 'LOGS' && (
            <LogsAndEventsPanel
              selectedWorkspaceId={selectedWorkspaceId}
              logSourceHint={logSourceHint}
              initialLevelHint={logLevelHint}
              recentEvents={overview?.recent_events || []}
              initialSubTab={logsSubTab}
              onRefreshEvents={loadContextAndOverview}
              showToast={showToast}
            />
          )}

          {/* 4A. PHASE 4: QUALITY, TESTING & VALIDATION CENTER (ADR-030, ADR-036, ADR-037, ADR-049) */}
          {activeDomain === 'QUALITY' && (
            <QualityTestingCenter
              selectedWorkspaceId={selectedWorkspaceId}
              initialRepoHint={qualityRepoHint}
              onSelectResource={handleOpenDetail}
              showToast={showToast}
            />
          )}

          {/* 4B. AI AGENTS & MCP SERVER BRIDGE (ADR-032 & ADR-033) */}
          {activeDomain === 'AGENTS' && (
            <AiAgentsDomainPanel
              selectedWorkspaceId={selectedWorkspaceId}
              onOpenDetail={handleOpenDetail}
              onQuickInspect={handleQuickInspect}
              showToast={showToast}
            />
          )}

          {/* 4C. ENGINEERING KNOWLEDGE BASE, SESSIONS & TASK BRIEFS (ADR-032) */}
          {activeDomain === 'SESSIONS' && (
            <AgentSessionHub
              selectedWorkspaceId={selectedWorkspaceId}
              onSelectResource={handleOpenDetail}
              showToast={showToast}
              initialTab="SESSIONS"
            />
          )}

          {/* 7. IMMUTABLE AUDIT LOG & 5-TIER RISK LEDGER (ADR-021, ADR-022, ADR-044) */}
          {activeDomain === 'AUDIT' && (
            <div className="space-y-6">
              <div>
                <h1 className="text-xl font-bold text-slate-100">
                  Action Execution & Security Audit Trail (ADR-021, ADR-022 & ADR-044)
                </h1>
                <p className="text-xs text-slate-400 mt-1">
                  Every management action is validated against the 5-Tier Risk Classification (`READ_ONLY`, `SAFE`, `CONTROLLED`, `CONFIRMED`, `RESTRICTED`) and recorded append-only.
                </p>
              </div>

              <div className="flex gap-2">
                <button
                  onClick={() => handleExecuteAction('script.execute_arbitrary')}
                  className="px-3 py-1.5 rounded-lg bg-rose-500/15 hover:bg-rose-500/25 text-rose-300 border border-rose-500/30 text-xs font-medium"
                >
                  Test Restricted Action Block (ADR-021 Demo)
                </button>
              </div>

              <div className="rounded-xl border border-slate-800 bg-slate-900/50 overflow-hidden">
                <table className="w-full text-left border-collapse text-xs">
                  <thead>
                    <tr className="border-b border-slate-800 text-[11px] uppercase text-slate-400 bg-slate-900">
                      <th className="py-3 px-4">Time</th>
                      <th className="py-3 px-4">Action</th>
                      <th className="py-3 px-4">Risk Tier (ADR-021)</th>
                      <th className="py-3 px-4">Status</th>
                      <th className="py-3 px-4">Outcome Summary</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/70">
                    {auditLogs.map((log) => (
                      <tr key={log.id}>
                        <td className="py-2.5 px-4 text-slate-400">
                          {new Date(log.executed_at).toLocaleTimeString()}
                        </td>
                        <td className="py-2.5 px-4 font-mono text-slate-200">{log.action_name}</td>
                        <td className="py-2.5 px-4">
                          <span className="px-2 py-0.5 rounded bg-slate-800 text-slate-300 font-mono text-[11px]">
                            {log.risk_level}
                          </span>
                        </td>
                        <td className="py-2.5 px-4">
                          <span
                            className={`px-2 py-0.5 rounded font-semibold ${
                              log.execution_status === 'SUCCEEDED'
                                ? 'bg-emerald-500/15 text-emerald-300'
                                : 'bg-rose-500/15 text-rose-300'
                            }`}
                          >
                            {log.execution_status}
                          </span>
                        </td>
                        <td className="py-2.5 px-4 text-slate-300">{log.outcome_summary}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* 5B. SETTINGS & CONFIGURATION (SELF-HEALTH, BACKUPS & PLATFORM POLICY) */}
          {activeDomain === 'SETTINGS' && (
            <SettingsConfigPanel
              selfHealth={selfHealth}
              overview={overview}
              onRefreshSelfHealth={async () => {
                const sh = await apiGet<any>('/self-health');
                setSelfHealth(sh);
              }}
              onRequestConfirm={setConfirmRequest}
              showToast={showToast}
            />
          )}
        </main>

        {/* Quick Inspection Side Drawer (ADR-013 & A2-D02) */}
        <ResourceQuickDrawer
          drawerResource={drawerResource}
          onClose={() => setDrawerResource(null)}
          onOpenDetail={handleOpenDetail}
        />

        {/* Unified Risk Confirmation Modal (ADR-021) */}
        <RiskConfirmationModal
          request={confirmRequest}
          onCancel={() => setConfirmRequest(null)}
        />

        {/* ADR-060: Operator Authentication Modal */}
        <OperatorAuthModal
          isOpen={isAuthModalOpen}
          onClose={() => setIsAuthModalOpen(false)}
          onTokenChanged={(hasToken) => setHasOperatorToken(hasToken)}
        />
      </div>
    </div>
  );
}

