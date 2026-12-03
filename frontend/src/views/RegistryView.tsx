import React from 'react';
import { CheckCircle2, Eye, Network, Search } from 'lucide-react';
import { ImpactGraphPanel } from '../components/ImpactGraphPanel';
import { HealthBadge, RegistryStatusBadge } from '../shell/StatusBadges';
import type { ResourceItem } from '../shell/types';

const CATEGORY_TABS = [
  { id: 'ALL', label: 'All Resources' },
  { id: 'REPOSITORY', label: 'Repositories' },
  { id: 'SERVICE', label: 'Services' },
  { id: 'DATABASE', label: 'Databases' },
  { id: 'ENVIRONMENT', label: 'Environments' },
  { id: 'TEST_CONFIG', label: 'Testing' },
  { id: 'AI_AGENT', label: 'AI Agents' },
];

/** Layer-1 summary cards; `filter` is the registry_status they select ('' = all). */
const STATUS_CARDS = [
  { filter: '', label: 'Total Resources', labelClass: 'text-slate-400', activeClass: 'bg-blue-950/40 border-blue-500/40' },
  { filter: 'REGISTERED', label: 'Registered', labelClass: 'text-blue-300', activeClass: 'bg-blue-950/40 border-blue-500/40' },
  { filter: 'CANDIDATE', label: 'Candidates (Review)', labelClass: 'text-purple-300', activeClass: 'bg-purple-950/40 border-purple-500/40' },
  { filter: 'CHANGED', label: 'Changed', labelClass: 'text-amber-300', activeClass: 'bg-amber-950/40 border-amber-500/40' },
  { filter: 'UNAVAILABLE', label: 'Unavailable', labelClass: 'text-rose-300', activeClass: 'bg-rose-950/40 border-rose-500/40' },
];

export interface RegistryViewProps {
  registrySummary: any | null;
  resources: ResourceItem[];
  graphData: { nodes: any[]; edges: any[] };
  viewMode: 'TABLE' | 'GRAPH';
  onViewModeChange: (mode: 'TABLE' | 'GRAPH') => void;
  activeCategory: string;
  onCategoryChange: (category: string) => void;
  statusFilter: string;
  onStatusFilterChange: (status: string) => void;
  searchQuery: string;
  onSearchQueryChange: (query: string) => void;
  onConfirmAllCandidates: () => void;
  onApproveCandidate: (resourceId: string) => void;
  onQuickInspect: (resourceId: string) => void;
  onOpenDetail: (resourceId: string) => void;
  onOpenQuality: (repoName: string) => void;
}

function ResourceSummaryCell({ r }: { r: ResourceItem }) {
  switch (r.resource_type) {
    case 'REPOSITORY':
      return (
        <div className="flex items-center gap-2">
          <span className="font-mono text-[11px] text-blue-300">{r.state_summary?.branch || 'main'}</span>
          {r.state_summary?.is_dirty ? (
            <span className="text-amber-300">({r.state_summary?.counts?.total_changes || 0} uncommitted)</span>
          ) : (
            <span className="text-emerald-400">Clean working tree</span>
          )}
        </div>
      );
    case 'SERVICE':
      return (
        <div>
          {r.state_summary?.service_kind || r.metadata?.service_kind}
          {r.active_port ? ` · Port :${r.active_port}` : ''}
        </div>
      );
    case 'DATABASE':
      return (
        <div>
          {r.metadata?.engine} · {r.metadata?.role}
        </div>
      );
    case 'ENVIRONMENT':
      return (
        <div>
          {r.metadata?.profile_kind} · {r.state_summary?.isolation}
        </div>
      );
    case 'TEST_CONFIG':
      return <div>Runner: {r.metadata?.runner}</div>;
    case 'AI_AGENT':
      return (
        <div className="flex items-center gap-1 flex-wrap">
          {(r.metadata?.governance_files || []).map((g: string) => (
            <span key={g} className="px-1.5 py-0.5 rounded bg-slate-800 text-slate-300 text-[10px]">
              {g}
            </span>
          ))}
        </div>
      );
    default:
      return null;
  }
}

/** Global resource registry, 2-layer interface (ADR-011 & ADR-012). */
export const RegistryView: React.FC<RegistryViewProps> = ({
  registrySummary,
  resources,
  graphData,
  viewMode,
  onViewModeChange,
  activeCategory,
  onCategoryChange,
  statusFilter,
  onStatusFilterChange,
  searchQuery,
  onSearchQueryChange,
  onConfirmAllCandidates,
  onApproveCandidate,
  onQuickInspect,
  onOpenDetail,
  onOpenQuality,
}) => (
  <div className="space-y-6">
    <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
      <div>
        <h1 className="text-xl font-bold text-slate-100">Global Resource Registry</h1>
        <p className="text-xs text-slate-400 mt-1">
          Two-layer unified engineering inventory across Repositories, Runtime Services, Test Configs, and AI Agent
          Contexts (ADR-011 & ADR-012).
        </p>
      </div>

      <div className="flex items-center gap-2 flex-wrap">
        <div className="inline-flex rounded-lg bg-slate-900 border border-slate-800 p-0.5 text-xs">
          <button
            onClick={() => onViewModeChange('TABLE')}
            className={`px-3 py-1.5 rounded-md font-medium transition ${
              viewMode === 'TABLE' ? 'bg-blue-600 text-white' : 'text-slate-400 hover:text-slate-200'
            }`}
          >
            Table View
          </button>
          <button
            onClick={() => onViewModeChange('GRAPH')}
            className={`px-3 py-1.5 rounded-md font-medium inline-flex items-center gap-1.5 transition ${
              viewMode === 'GRAPH' ? 'bg-blue-600 text-white' : 'text-slate-400 hover:text-slate-200'
            }`}
          >
            <Network className="w-3.5 h-3.5" />
            Dependency & Impact Graph
          </button>
        </div>

        {registrySummary?.by_status?.CANDIDATE > 0 && (
          <button
            onClick={onConfirmAllCandidates}
            className="inline-flex items-center gap-2 px-3.5 py-2 rounded-xl bg-purple-600 hover:bg-purple-500 text-white text-xs font-semibold shadow-lg transition"
          >
            <CheckCircle2 className="w-4 h-4" />
            Approve All {registrySummary.by_status.CANDIDATE} Candidates (ADR-016)
          </button>
        )}
      </div>
    </div>

    {viewMode === 'GRAPH' ? (
      <ImpactGraphPanel
        nodes={graphData.nodes}
        edges={graphData.edges}
        onOpenDetail={onOpenDetail}
        onOpenQuality={onOpenQuality}
      />
    ) : (
      <>
        {/* Layer 1 — Unified Overview Summary Cards (ADR-012) */}
        {registrySummary && (
          <div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
            {STATUS_CARDS.map((card) => (
              <div
                key={card.label}
                onClick={() => onStatusFilterChange(card.filter)}
                className={`p-3.5 rounded-xl border cursor-pointer transition ${
                  statusFilter === card.filter ? card.activeClass : 'bg-slate-900/60 border-slate-800'
                }`}
              >
                <div className={`text-[11px] ${card.labelClass}`}>{card.label}</div>
                <div className="text-xl font-bold mt-1">
                  {card.filter === '' ? registrySummary.total_resources : registrySummary.by_status?.[card.filter] ?? 0}
                </div>
              </div>
            ))}
          </div>
        )}

        {/* Layer 2 — Category Tabs & Search Filter Bar (ADR-012) */}
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-slate-800 pb-3">
          <div className="flex items-center gap-1.5 flex-wrap">
            {CATEGORY_TABS.map((tab) => (
              <button
                key={tab.id}
                onClick={() => onCategoryChange(tab.id)}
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
              onChange={(e) => onSearchQueryChange(e.target.value)}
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
                      onClick={() => onOpenDetail(r.id)}
                      className="font-semibold text-slate-100 hover:text-blue-400 transition flex items-center gap-2"
                    >
                      {r.canonical_name}
                      {r.metadata?.is_ntfs_junction && (
                        <span className="text-[10px] px-1.5 py-0.5 rounded bg-cyan-500/15 text-cyan-300 border border-cyan-500/30">
                          NTFS Junction
                        </span>
                      )}
                    </button>
                    <div className="text-[11px] text-slate-500 truncate max-w-xs">{r.physical_path}</div>
                  </td>
                  <td className="py-3 px-4">
                    <span className="px-2 py-0.5 rounded bg-slate-800 text-slate-300 font-mono text-[11px]">
                      {r.resource_type}
                    </span>
                  </td>
                  <td className="py-3 px-4">
                    <RegistryStatusBadge status={r.registry_status} />
                  </td>
                  <td className="py-3 px-4">
                    <HealthBadge status={r.health_status} />
                  </td>
                  <td className="py-3 px-4 text-slate-300">
                    <ResourceSummaryCell r={r} />
                  </td>
                  <td className="py-3 px-4 text-right space-x-2 whitespace-nowrap">
                    {r.registry_status === 'CANDIDATE' && (
                      <button
                        onClick={() => onApproveCandidate(r.id)}
                        className="px-2.5 py-1 rounded bg-purple-600 hover:bg-purple-500 text-white font-medium"
                      >
                        Approve
                      </button>
                    )}
                    <button
                      onClick={() => onQuickInspect(r.id)}
                      className="px-2.5 py-1 rounded bg-slate-800 hover:bg-slate-700 text-slate-200 inline-flex items-center gap-1"
                    >
                      <Eye className="w-3.5 h-3.5" />
                      Drawer
                    </button>
                    <button
                      onClick={() => onOpenDetail(r.id)}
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
);
