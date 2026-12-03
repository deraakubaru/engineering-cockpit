import React from 'react';
import { Archive, FileCode2, ShieldAlert } from 'lucide-react';
import { GitDiffViewer } from '../components/GitDiffViewer';
import { ConfigVersionPanel } from '../components/ConfigVersionPanel';
import type { RiskConfirmRequest } from '../components/RiskConfirmationModal';
import {
  type AllowedActionItem,
  AgentProfilePanel,
  DatabaseSchemaPanel,
  EnvironmentSafeguardsPanel,
  RelationshipImpactSection,
  ResourceAlertsPanel,
  ServiceRuntimePanels,
  TestConfigSuitePanel,
} from '../components/ResourceDetailPanels';
import { HealthBadge, RegistryStatusBadge } from '../shell/StatusBadges';
import type { ShowToast } from '../shell/types';

const DEFAULT_TABS = ['Overview', 'Relationships', 'Configuration', 'Activity'];
const RUNTIME_TABS = new Set(['Runtime', 'Process', 'Health & Triage', 'Health', 'Logs']);

function actionButtonClass(act: AllowedActionItem): string {
  if (!act.enabled) return 'bg-slate-900 border-slate-800 text-slate-500 cursor-not-allowed opacity-60';
  if (act.action_name === 'registry.confirm_candidate') return 'bg-purple-600 hover:bg-purple-500 border-purple-500 text-white';
  if (act.action_name === 'service.start' || act.action_name === 'test.run')
    return 'bg-emerald-600/20 hover:bg-emerald-600/30 border-emerald-500/30 text-emerald-300';
  if (act.action_name === 'service.stop') return 'bg-rose-500/20 hover:bg-rose-500/30 border-rose-500/30 text-rose-300';
  if (act.risk_level === 'CONFIRMED' && act.action_name !== 'registry.archive_resource')
    return 'bg-amber-500/20 hover:bg-amber-500/30 border-amber-500/30 text-amber-300';
  return 'bg-slate-800 hover:bg-slate-700 border-slate-700 text-slate-300';
}

const Card: React.FC<{ title?: React.ReactNode; className?: string; children: React.ReactNode }> = ({
  title,
  className = 'space-y-4',
  children,
}) => (
  <div className={`p-5 rounded-xl bg-slate-900/60 border border-slate-800 ${className}`}>
    {title && <h3 className="text-sm font-semibold text-slate-200">{title}</h3>}
    {children}
  </div>
);

export interface ResourceDetailViewProps {
  detailData: any;
  activeTab: string;
  onSelectTab: (tab: string) => void;
  selectedWorkspaceId: string | null;
  onBackToRegistry: () => void;
  onExecuteActionItem: (action: AllowedActionItem) => Promise<void>;
  onOpenDetail: (resourceId: string) => void;
  onOpenQuality: (repoName: string) => void;
  onRequestConfirm: (request: RiskConfirmRequest) => void;
  showToast: ShowToast;
}

/** Dedicated resource detail page: shared shell + specialized tabs (ADR-013 & ADR-014). */
export const ResourceDetailView: React.FC<ResourceDetailViewProps> = ({
  detailData,
  activeTab,
  onSelectTab,
  selectedWorkspaceId,
  onBackToRegistry,
  onExecuteActionItem,
  onOpenDetail,
  onOpenQuality,
  onRequestConfirm,
  showToast,
}) => {
  const shell = detailData.shared_shell;
  const git = detailData.specialized?.git;

  return (
    <div className="space-y-6">
      {/* Breadcrumb & Shared Shell Header (ADR-014) */}
      <div className="p-5 rounded-xl bg-slate-900/80 border border-slate-800 space-y-4">
        <div className="flex items-center justify-between">
          <button onClick={onBackToRegistry} className="text-xs text-blue-400 hover:underline">
            ← Back to Global Resource Registry
          </button>
          <div className="flex items-center gap-2">
            <RegistryStatusBadge status={shell.registry_status} />
            <HealthBadge status={shell.health_status} />
          </div>
        </div>

        <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
          <div>
            <div className="flex items-center gap-3">
              <h1 className="text-xl font-bold text-slate-100">{shell.canonical_name}</h1>
              <span className="px-2 py-0.5 rounded bg-slate-800 text-slate-300 font-mono text-xs">
                {shell.resource_type}
              </span>
            </div>
            <div className="text-xs text-slate-400 mt-1 font-mono">
              Path: {shell.physical_path || 'Logical Resource'} · ID: {shell.fingerprint}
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
            {!detailData.telemetry_available && shell.resource_type === 'SERVICE' && (
              <span className="px-2.5 py-1.5 rounded-lg bg-cyan-500/15 border border-cyan-500/30 text-cyan-300 text-[11px] font-mono">
                Telemetry {shell.health_status || detailData.process_ownership?.health_status || 'UNKNOWN'}
              </span>
            )}
            {(detailData.allowed_actions || []).map((act: AllowedActionItem) => (
              <button
                key={act.action_name}
                disabled={!act.enabled}
                title={act.blocked_reason || act.label}
                onClick={() => onExecuteActionItem(act)}
                className={`px-3 py-1.5 rounded-lg text-xs font-medium flex items-center gap-1.5 border transition ${actionButtonClass(act)}`}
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
          {(detailData.specialized?.tabs || DEFAULT_TABS).map((tab: string) => (
            <button
              key={tab}
              onClick={() => onSelectTab(tab)}
              className={`px-3 py-1.5 rounded-lg text-xs font-medium transition ${
                activeTab === tab
                  ? 'bg-blue-600 text-white'
                  : 'bg-slate-950 text-slate-400 hover:text-slate-200 border border-slate-800'
              }`}
            >
              {tab}
            </button>
          ))}
        </div>
      </div>

      {/* Specialized Tab Content */}
      {activeTab === 'Overview' && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          <Card title="Resource Metadata & State Summary" className="space-y-3">
            <pre className="p-3 rounded-lg bg-slate-950 border border-slate-800 text-xs text-slate-300 overflow-x-auto">
              {JSON.stringify(
                { metadata: shell.metadata, state_summary: shell.state_summary, associations: shell.associations },
                null,
                2
              )}
            </pre>
          </Card>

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

      {activeTab === 'Git' && git && (
        <Card>
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-slate-200">
              Read-Only Git Working Tree Inspection (`git --no-optional-locks`)
            </h3>
            <span className="font-mono text-xs px-2.5 py-1 rounded bg-blue-500/15 text-blue-300">Branch: {git.branch}</span>
          </div>

          {git.sensitive_warnings?.length > 0 && (
            <div className="p-3 rounded-lg bg-amber-950/50 border border-amber-500/40 text-xs text-amber-200">
              <strong>Sensitive File Protection Alert (ADR-028 & ADR-034):</strong> {git.sensitive_warnings.join('; ')}
            </div>
          )}

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
            <div className="p-3.5 rounded-lg bg-slate-950 border border-slate-800">
              <div className="font-semibold text-amber-300 mb-2">
                Modified Tracked Files ({git.files?.modified?.length || 0})
              </div>
              <ul className="space-y-1 font-mono text-slate-300 max-h-60 overflow-y-auto">
                {(git.files?.modified || []).map((f: string) => (
                  <li key={f}>M {f}</li>
                ))}
              </ul>
            </div>
            <div className="p-3.5 rounded-lg bg-slate-950 border border-slate-800">
              <div className="font-semibold text-purple-300 mb-2">Untracked Files ({git.files?.untracked?.length || 0})</div>
              <ul className="space-y-1 font-mono text-slate-300 max-h-60 overflow-y-auto">
                {(git.files?.untracked || []).map((f: string) => (
                  <li key={f}>? {f}</li>
                ))}
              </ul>
            </div>
          </div>
        </Card>
      )}

      {activeTab === 'Diff & Compare' && git && (
        <GitDiffViewer
          resourceId={shell.id}
          repoName={shell.canonical_name}
          branches={git.branches || []}
          currentBranch={git.branch || 'main'}
          onOpenQuality={onOpenQuality}
        />
      )}

      {activeTab === 'Branches' && git && (
        <Card title="Local Git Branches" className="space-y-3">
          <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-3 text-xs">
            {(git.branches || []).map((b: any) => (
              <div
                key={b.name}
                className={`p-3 rounded-lg border flex items-center justify-between ${
                  b.is_current ? 'bg-blue-950/40 border-blue-500/40 text-blue-200' : 'bg-slate-950 border-slate-800 text-slate-300'
                }`}
              >
                <span className="font-mono font-semibold">{b.name}</span>
                <span className="text-[11px] text-slate-400">{b.last_activity}</span>
              </div>
            ))}
          </div>
        </Card>
      )}

      {activeTab === 'History' && git && (
        <Card title="Recent Commit History" className="space-y-3">
          <div className="divide-y divide-slate-800 text-xs">
            {(git.recent_commits || []).map((c: any) => (
              <div key={c.hash} className="py-2.5 flex items-center justify-between gap-4">
                <div className="flex items-center gap-3">
                  <span className="font-mono px-2 py-0.5 rounded bg-slate-800 text-blue-300">{c.hash}</span>
                  <span className="text-slate-100 font-medium">{c.subject}</span>
                </div>
                <div className="text-slate-400 shrink-0">
                  {c.author} · {c.relative_time}
                </div>
              </div>
            ))}
          </div>
        </Card>
      )}

      {activeTab === 'Relationships' && (
        <Card title="Resource Relationships & Impact Analysis (ADR-015)">
          <RelationshipImpactSection
            resourceId={shell.id}
            relationships={detailData.relationships}
            onOpenDetail={onOpenDetail}
          />
        </Card>
      )}

      {RUNTIME_TABS.has(activeTab) && (
        <Card>
          <ServiceRuntimePanels
            detailData={detailData}
            activeTab={activeTab === 'Health' ? 'Health & Triage' : activeTab}
            selectedWorkspaceId={selectedWorkspaceId}
            onExecuteActionItem={onExecuteActionItem}
            showToast={showToast}
          />
        </Card>
      )}

      {activeTab === 'Schema & Role' && (
        <Card title="Database Schema & Architectural Role Metadata (A2-D05 Read-Only)">
          <DatabaseSchemaPanel detailData={detailData} onOpenDetail={onOpenDetail} />
        </Card>
      )}

      {activeTab === 'Profile & Safeguards' && (
        <Card title="Environment Isolation & Secret Safeguards (ADR-034)">
          <EnvironmentSafeguardsPanel detailData={detailData} />
        </Card>
      )}

      {activeTab === 'Test Suite' && (
        <Card title="Quality & Test Configuration Profile (ADR-036)">
          <TestConfigSuitePanel
            detailData={detailData}
            onExecuteActionItem={onExecuteActionItem}
            onRequestConfirm={onRequestConfirm}
            showToast={showToast}
          />
        </Card>
      )}

      {activeTab === 'Agent Profile' && (
        <Card title="AI Agent Context & Governance Readiness">
          <AgentProfilePanel detailData={detailData} />
        </Card>
      )}

      {activeTab === 'Configuration' && (
        <Card className="">
          <ConfigVersionPanel
            resourceId={shell.id}
            canonicalName={shell.canonical_name}
            configurations={detailData.configurations || []}
            onRefreshDetail={() => onOpenDetail(shell.id)}
            onRequestConfirm={onRequestConfirm}
            showToast={showToast}
          />
        </Card>
      )}

      {activeTab === 'Activity' && (
        <Card title="Resource Activity History" className="space-y-3">
          <div className="space-y-2 text-xs">
            {detailData.activity_history.map((ev: any) => (
              <div
                key={ev.id}
                className="p-3 rounded-lg bg-slate-950 border border-slate-800 flex items-center justify-between"
              >
                <span>{ev.summary}</span>
                <span className="text-slate-500">{new Date(ev.occurred_at).toLocaleString()}</span>
              </div>
            ))}
          </div>
        </Card>
      )}
    </div>
  );
};
