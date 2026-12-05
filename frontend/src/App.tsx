import { useCallback, useEffect, useRef, useState } from 'react';
import { NavIntentProvider, useNavIntent } from './shell/navIntent';
import { RepoControlView } from './views/RepoControlView';
import { WorkinView } from './views/WorkinView';
import { apiGet, apiPost } from './lib/api';
import { OperatorAuthModal } from './components/OperatorAuthModal';
import { RuntimeControlCenter } from './components/RuntimeControlCenter';
import { QualityTestingCenter } from './components/QualityTestingCenter';
import { AgentSessionHub } from './components/AgentSessionHub';
import { RiskConfirmationModal, type RiskConfirmRequest } from './components/RiskConfirmationModal';
import {
  AiAgentsDomainPanel,
  LogsAndEventsPanel,
  SettingsConfigPanel,
  SystemObservabilityPanel,
  WorkspacesDomainPanel,
} from './components/NavigationDomainPanels';
import { type AllowedActionItem, ResourceQuickDrawer } from './components/ResourceDetailPanels';
import { AppHeader } from './shell/AppHeader';
import { DomainSidebar } from './shell/DomainSidebar';
import {
  applyTelemetryToOverview,
  getInitialUrlState,
  useGlobalSearch,
  useKeyboardShortcuts,
  useOperatorAuth,
  useTelemetryStream,
  useUrlSync,
} from './shell/hooks';
import type { NavDomain, ResourceItem, WorkspaceItem } from './shell/types';
import { ToastBanner, useToast } from './shell/useToast';
import { AuditPage } from './views/AuditPage';
import { ObservabilityPage } from './views/ObservabilityPage';
import { SettingsPage } from './views/SettingsPage';
import { GovernanceView } from './views/GovernanceView';
import { OverviewView } from './views/OverviewView';
import { RegistryView } from './views/RegistryView';
import { ResourceDetailView } from './views/ResourceDetailView';

const DEFAULT_DETAIL_TABS = ['Overview', 'Relationships', 'Configuration', 'Activity'];

function AppShell() {
  const [initialUrl] = useState(getInitialUrlState);
  const { intent, setIntent } = useNavIntent();
  const logsIntent = intent?.type === 'logs' ? intent : null;
  const qualityIntent = intent?.type === 'quality' ? intent : null;
  const logSourceHint = logsIntent?.source ?? null;
  const logLevelHint = logsIntent?.level ?? null;
  const logsSubTab = logsIntent?.subTab ?? 'LOGS';
  const qualityRepoHint = qualityIntent?.repo ?? null;

  // ADR-002 & ADR-004: Hybrid Workspace Context & Navigation State (synced to URL)
  const [activeDomain, setActiveDomain] = useState<NavDomain>(initialUrl.domain);
  const [selectedWorkspaceId, setSelectedWorkspaceId] = useState<string | null>(initialUrl.ws);
  const [workspaces, setWorkspaces] = useState<WorkspaceItem[]>([]);

  // Registry
  const [overview, setOverview] = useState<any | null>(null);
  // Bumped to ask the Projects & Workspaces page to open its guided setup wizard.
  const [openWizardSignal, setOpenWizardSignal] = useState(0);
  const goCreateWorkspace = useCallback(() => {
    setActiveDomain('WORKSPACES');
    setOpenWizardSignal((n) => n + 1);
  }, []);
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
  const [sessions, setSessions] = useState<any[]>([]);
  // Bumped after a change so the pages that own their data (Observability, Audit, Settings) reload.
  const [refreshToken, setRefreshToken] = useState(0);

  // Cross-domain navigation hints

  const [loading, setLoading] = useState<boolean>(false);
  const [confirmRequest, setConfirmRequest] = useState<RiskConfirmRequest | null>(null);
  const searchInputRef = useRef<HTMLInputElement>(null);

  const { toast, showToast } = useToast();
  const auth = useOperatorAuth(showToast);
  const search = useGlobalSearch(selectedWorkspaceId);
  const sseConnected = useTelemetryStream((data) => setOverview((prev: any) => applyTelemetryToOverview(prev, data)));

  useUrlSync(activeDomain, selectedWorkspaceId, activeCategory);
  useKeyboardShortcuts(searchInputRef, () => {
    if (confirmRequest) return;
    if (search.results) search.dismissResults();
    else if (drawerResource) setDrawerResource(null);
  });

  // ---------------------------------------------------------------------------
  // Navigation helpers
  // ---------------------------------------------------------------------------

  const openRegistry = (category: string) => {
    setActiveCategory(category);
    setRegistryViewMode('TABLE');
    setActiveDomain('REGISTRY');
  };

  const openQuality = (repoName: string) => {
    setIntent({ type: 'quality', repo: repoName });
    setActiveDomain('QUALITY');
  };

  const openLogs = (opts: { source?: string | null; level?: string | null; subTab?: 'LOGS' | 'EVENTS' } = {}) => {
    // Keep the previous source and level when the caller does not pass them, as before.
    setIntent({
      type: 'logs',
      source: opts.source !== undefined ? opts.source : (logsIntent?.source ?? null),
      level: opts.level !== undefined ? opts.level : (logsIntent?.level ?? null),
      subTab: opts.subTab ?? 'LOGS',
    });
    setActiveDomain('LOGS');
  };

  // ---------------------------------------------------------------------------
  // Data loading
  // ---------------------------------------------------------------------------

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
  }, [selectedWorkspaceId, showToast]);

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
  }, [selectedWorkspaceId, activeCategory, statusFilter, searchQuery, showToast]);

  const loadDomainData = useCallback(async () => {
    setLoading(true);
    try {
      await loadContextAndOverview();
      const wsQuery = selectedWorkspaceId ? `?workspace_id=${encodeURIComponent(selectedWorkspaceId)}` : '';
      if (activeDomain === 'REGISTRY') {
        await loadRegistry();
        if (registryViewMode === 'GRAPH') {
          setGraphData(await apiGet<any>(`/graph${wsQuery}`));
        }
      } else if (activeDomain === 'REPOS') {
        // Always fetch repositories itself: the Registry's category filter must not hide them.
        const wsParam = selectedWorkspaceId ? `workspace_id=${encodeURIComponent(selectedWorkspaceId)}&` : '';
        setResources(await apiGet<ResourceItem[]>(`/registry/resources?${wsParam}category=REPOSITORY`));
      } else if (activeDomain === 'SESSIONS') {
        setSessions(await apiGet<any[]>(`/sessions${wsQuery}`));
      }
    } finally {
      setLoading(false);
    }
  }, [activeDomain, registryViewMode, selectedWorkspaceId, loadContextAndOverview, loadRegistry]);

  // Pages that own their data reload on refreshToken; this is for changes made by an action.
  const reloadAfterChange = useCallback(() => {
    setRefreshToken((n) => n + 1);
    return loadDomainData();
  }, [loadDomainData]);

  useEffect(() => {
    loadDomainData();
  }, [loadDomainData]);

  // ---------------------------------------------------------------------------
  // Handlers
  // ---------------------------------------------------------------------------

  // ADR-004: Hybrid Context-Preserving Workspace Switching
  const handleWorkspaceSwitch = (newWsId: string | null) => {
    setSelectedWorkspaceId(newWsId);
    if (activeDomain === 'RESOURCE_DETAIL' && detailData && newWsId) {
      const belongs = (detailData.shared_shell?.associations || []).some((a: any) => a.workspace_id === newWsId);
      if (!belongs) {
        setActiveDomain('OVERVIEW');
        showToast('Resource not associated with target workspace; redirected to Global Overview (ADR-004)', 'info');
      }
    }
  };

  // ADR-013: Open Side Drawer Quick Inspection
  const handleQuickInspect = async (resourceId: string) => {
    try {
      setDrawerResource(await apiGet<any>(`/resources/${resourceId}/quick-inspect`));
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
      const availableTabs: string[] = data.specialized?.tabs || DEFAULT_DETAIL_TABS;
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
        setDetailData(await apiGet<any>(`/resources/${detailData.shared_shell.id}/detail`));
      }
      await reloadAfterChange();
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
      await reloadAfterChange();
    } catch (err: any) {
      showToast(err.message, 'error');
    } finally {
      setLoading(false);
    }
  };

  // Execute Action via Action Orchestrator (ADR-021, ADR-022)
  const handleExecuteAction = async (actionName: string, resourceId?: string, confirmed: boolean = false) => {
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
      showToast(res.message, res.status === 'BLOCKED' ? 'warn' : 'info');
      await reloadAfterChange();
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

  // ---------------------------------------------------------------------------
  // Render
  // ---------------------------------------------------------------------------

  return (
    <div className="h-screen flex flex-col overflow-hidden bg-slate-950 text-slate-100">
      <AppHeader
        workspaces={workspaces}
        selectedWorkspaceId={selectedWorkspaceId}
        onWorkspaceSwitch={handleWorkspaceSwitch}
        onGoHome={() => setActiveDomain('OVERVIEW')}
        searchInputRef={searchInputRef}
        searchText={search.text}
        onSearchTextChange={search.setText}
        searchResults={search.results}
        onClearSearch={search.clear}
        onOpenSearchResource={(id) => {
          search.clear();
          handleOpenDetail(id);
        }}
        onOpenSearchAlerts={() => {
          search.clear();
          setActiveDomain('OBSERVABILITY');
        }}
        onOpenSearchEvents={() => {
          search.clear();
          openLogs({ subTab: 'EVENTS' });
        }}
        onOpenSearchSessions={() => {
          search.clear();
          setActiveDomain('SESSIONS');
        }}
        sseConnected={sseConnected}
        hasOperatorToken={auth.hasOperatorToken}
        onOpenAuth={auth.openAuthModal}
        loading={loading}
        onRescan={() => handleRescanWorkspace()}
        onBackup={handleBackupDatabase}
        openAlertsCount={overview?.counts?.open_alerts ?? 0}
        onOpenAlerts={() => setActiveDomain('OBSERVABILITY')}
      />

      <ToastBanner toast={toast} />

      <div className="flex flex-1 min-h-0">
        <DomainSidebar
          activeDomain={activeDomain}
          activeCategory={activeCategory}
          counts={overview?.counts}
          workspaceCount={workspaces.length}
          onNavigate={setActiveDomain}
          onOpenRegistry={openRegistry}
          onOpenLogs={() => openLogs({ source: null })}
        />

        <main className="flex-1 min-h-0 p-6 overflow-y-auto space-y-6">
          {activeDomain === 'OVERVIEW' && overview && (
            <OverviewView
              overview={overview}
              sessions={sessions}
              onOpenDetail={handleOpenDetail}
              onQuickInspect={handleQuickInspect}
              onNavigate={setActiveDomain}
              onOpenRegistry={openRegistry}
            />
          )}

          {activeDomain === 'REGISTRY' && (
            <RegistryView
              registrySummary={registrySummary}
              resources={resources}
              graphData={graphData}
              viewMode={registryViewMode}
              onViewModeChange={setRegistryViewMode}
              activeCategory={activeCategory}
              onCategoryChange={setActiveCategory}
              statusFilter={statusFilter}
              onStatusFilterChange={setStatusFilter}
              searchQuery={searchQuery}
              onSearchQueryChange={setSearchQuery}
              onConfirmAllCandidates={handleConfirmAllCandidates}
              onApproveCandidate={(id) => handleExecuteAction('registry.confirm_candidate', id)}
              onQuickInspect={handleQuickInspect}
              onOpenDetail={handleOpenDetail}
              onOpenQuality={openQuality}
            />
          )}

          {activeDomain === 'RESOURCE_DETAIL' && detailData && (
            <ResourceDetailView
              detailData={detailData}
              activeTab={activeDetailTab}
              onSelectTab={setActiveDetailTab}
              selectedWorkspaceId={selectedWorkspaceId}
              onBackToRegistry={() => setActiveDomain('REGISTRY')}
              onExecuteActionItem={handleExecuteActionItem}
              onOpenDetail={handleOpenDetail}
              onOpenQuality={openQuality}
              onRequestConfirm={setConfirmRequest}
              showToast={showToast}
            />
          )}

          {/* Projects & Workspaces (ADR-002..007) */}
          {activeDomain === 'WORKSPACES' && (
            <WorkspacesDomainPanel
              openWizardSignal={openWizardSignal}
              selectedWorkspaceId={selectedWorkspaceId}
              candidateCount={registrySummary?.by_status?.CANDIDATE ?? 0}
              onSelectWorkspace={handleWorkspaceSwitch}
              onSelectWorkspaceAndNavigate={(wsId: string) => {
                handleWorkspaceSwitch(wsId);
                setActiveDomain('OVERVIEW');
              }}
              onOpenRegistry={() => openRegistry('ALL')}
              onRescanWorkspace={handleRescanWorkspace}
              onWorkspaceMutated={loadContextAndOverview}
              onRequestConfirm={setConfirmRequest}
              showToast={showToast}
            />
          )}

          {/* Sandbox runtime & selective profile orchestration (ADR-021, ADR-029, ADR-049, ADR-052) */}
          {activeDomain === 'RUNTIME' && (
            <RuntimeControlCenter
              onSelectResource={handleOpenDetail}
              onOpenLogsForResource={(canonicalName) => openLogs({ source: canonicalName, level: null })}
              showToast={showToast}
            />
          )}

          {/* System observability: alert inbox + monitoring snapshots (ADR-017..020) */}
          {activeDomain === 'OBSERVABILITY' && (
            <ObservabilityPage
              selectedWorkspaceId={selectedWorkspaceId}
              refreshToken={refreshToken}
              onRefresh={reloadAfterChange}
              onOpenDetail={handleOpenDetail}
              onInspectLogsForResource={(sourceHint, levelHint) =>
                openLogs({ source: sourceHint, level: levelHint || 'ERROR' })
              }
              showToast={showToast}
            />
          )}

          {/* Logs & engineering events (ADR-031, ADR-034, ADR-047) */}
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

          {/* Quality, testing & validation center (ADR-030, ADR-036, ADR-037, ADR-049) */}
          {activeDomain === 'QUALITY' && (
            <QualityTestingCenter
              selectedWorkspaceId={selectedWorkspaceId}
              initialRepoHint={qualityRepoHint}
              onSelectResource={handleOpenDetail}
              showToast={showToast}
            />
          )}

          {/* AI agents & MCP server bridge (ADR-032 & ADR-033) */}
          {activeDomain === 'AGENTS' && (
            <AiAgentsDomainPanel
              selectedWorkspaceId={selectedWorkspaceId}
              onOpenDetail={handleOpenDetail}
              onQuickInspect={handleQuickInspect}
              showToast={showToast}
            />
          )}

          {/* Knowledge base, sessions & task briefs (ADR-032) */}
          {activeDomain === 'SESSIONS' && (
            <AgentSessionHub
              selectedWorkspaceId={selectedWorkspaceId}
              onSelectResource={handleOpenDetail}
              showToast={showToast}
              initialTab="SESSIONS"
            />
          )}

          {activeDomain === 'WORKIN' && <WorkinView overview={overview} onNavigate={setActiveDomain} />}

          {activeDomain === 'REPOS' && (
            <RepoControlView
              repos={resources.filter((r) => r.resource_type === 'REPOSITORY')}
              hasOperatorToken={auth.hasOperatorToken}
              onRequestAuth={auth.openAuthModal}
              onReposChanged={() => reloadAfterChange()}
              onCreateWorkspace={goCreateWorkspace}
            />
          )}

          {/* Domain G: harness mapping, drift & baseline lifecycle (ADR-059, ADR-060) */}
          {activeDomain === 'GOVERNANCE' && (
            <GovernanceView
              workspaceId={selectedWorkspaceId}
              workspaces={workspaces}
              onSelectWorkspace={handleWorkspaceSwitch}
              hasOperatorToken={auth.hasOperatorToken}
              onRequestAuth={auth.openAuthModal}
              showToast={showToast}
            />
          )}

          {activeDomain === 'AUDIT' && (
            <AuditPage
              selectedWorkspaceId={selectedWorkspaceId}
              refreshToken={refreshToken}
              onTestRestrictedAction={() => handleExecuteAction('script.execute_arbitrary')}
              showToast={showToast}
            />
          )}

          {/* Settings & configuration: self-health, backups & platform policy */}
          {activeDomain === 'SETTINGS' && (
            <SettingsPage
              overview={overview}
              refreshToken={refreshToken}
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
        <RiskConfirmationModal request={confirmRequest} onCancel={() => setConfirmRequest(null)} />

        {/* ADR-060: Operator Authentication Modal */}
        <OperatorAuthModal
          isOpen={auth.isAuthModalOpen}
          onClose={auth.closeAuthModal}
          onTokenChanged={auth.setHasOperatorToken}
        />
      </div>
    </div>
  );
}

export default function App() {
  return (
    <NavIntentProvider>
      <AppShell />
    </NavIntentProvider>
  );
}
