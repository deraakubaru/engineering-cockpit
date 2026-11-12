import React, { useEffect, useState } from 'react';
import { AlertTriangle, ArrowRight, Database, FolderGit2, Layers, Network, Server, ShieldAlert } from 'lucide-react';
import { apiGet } from '../lib/api';

interface ImpactGraphPanelProps {
  nodes: any[];
  edges: any[];
  onOpenDetail: (resourceId: string) => void;
  onOpenQuality?: (repoName: string) => void;
}

export const ImpactGraphPanel: React.FC<ImpactGraphPanelProps> = ({
  nodes,
  edges,
  onOpenDetail,
  onOpenQuality,
}) => {
  const [selectedNodeId, setSelectedNodeId] = useState<string>('');
  const [relFilter, setRelFilter] = useState<string>('ALL');
  const [impactData, setImpactData] = useState<any | null>(null);
  const [loading, setLoading] = useState<boolean>(false);

  // Pick a high-value default focal resource (like sandbox_daily_pos, local-sandbox-gateway, or web-daily)
  useEffect(() => {
    if (!selectedNodeId && nodes.length > 0) {
      const preferred =
        nodes.find((n) => n.name === 'sandbox_daily_pos') ||
        nodes.find((n) => n.name.includes('local-sandbox-gateway')) ||
        nodes.find((n) => n.name === 'web-daily') ||
        nodes[0];
      if (preferred) {
        setSelectedNodeId(preferred.id);
      }
    }
  }, [nodes, selectedNodeId]);

  useEffect(() => {
    if (!selectedNodeId) return;
    let active = true;
    setLoading(true);
    apiGet<any>(`/graph/impact/${selectedNodeId}`)
      .then((res) => {
        if (active) setImpactData(res);
      })
      .catch((err) => console.error('Impact analysis error:', err))
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [selectedNodeId]);

  const filteredEdges = edges.filter(
    (e) => relFilter === 'ALL' || e.relationship_type === relFilter
  );

  const typeCounts = nodes.reduce((acc: Record<string, number>, n: any) => {
    acc[n.type] = (acc[n.type] || 0) + 1;
    return acc;
  }, {});

  return (
    <div className="space-y-6">
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-bold text-slate-100 flex items-center gap-2.5">
            <Network className="w-5 h-5 text-blue-400" />
            Resource Relationship Graph & Cross-Repo Impact Analyzer (ADR-015)
          </h1>
          <p className="text-xs text-slate-400 mt-1">
            Maps {nodes.length} resources ({typeCounts.REPOSITORY || 0} Repos, {typeCounts.SERVICE || 0} Services,{' '}
            {typeCounts.DATABASE || 0} Sandbox Databases, {typeCounts.ENVIRONMENT || 0} Environments) across{' '}
            {edges.length} directed edges.
          </p>
        </div>
      </div>

      {/* Interactive Cross-Repository Impact & Blast Radius Analyzer */}
      <div className="p-5 rounded-xl bg-slate-900/80 border border-blue-500/30 space-y-4">
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-3 border-b border-slate-800 pb-4">
          <div>
            <div className="text-[11px] uppercase tracking-wider text-blue-400 font-semibold">
              Cross-Repository Blast Radius Simulator (ADR-015)
            </div>
            <h2 className="text-sm font-bold text-slate-100 mt-0.5">
              Select any Database Schema, Gateway, Service, or Repository to inspect upstream/downstream impact:
            </h2>
          </div>

          <select
            value={selectedNodeId}
            onChange={(e) => setSelectedNodeId(e.target.value)}
            className="px-3 py-2 rounded-lg bg-slate-950 border border-slate-700 text-xs font-medium text-slate-100 focus:outline-none focus:border-blue-500 min-w-[280px]"
          >
            {nodes.map((n) => (
              <option key={n.id} value={n.id}>
                [{n.type}] {n.name}
              </option>
            ))}
          </select>
        </div>

        {loading && <div className="text-xs text-slate-400">Calculating transitive blast radius...</div>}

        {!loading && impactData && (
          <div className="space-y-4">
            {/* Impact Summary Metric Strip */}
            <div className="grid grid-cols-2 sm:grid-cols-5 gap-3 text-xs">
              <div className="p-3 rounded-lg bg-slate-950 border border-slate-800">
                <div className="text-slate-400 text-[11px]">Cross-Repo Risk</div>
                <div
                  className={`text-lg font-bold mt-1 ${
                    impactData.impact_summary.cross_repo_risk_level === 'HIGH'
                      ? 'text-rose-400'
                      : impactData.impact_summary.cross_repo_risk_level === 'MEDIUM'
                      ? 'text-amber-300'
                      : 'text-emerald-400'
                  }`}
                >
                  {impactData.impact_summary.cross_repo_risk_level}
                </div>
              </div>
              <div className="p-3 rounded-lg bg-slate-950 border border-slate-800">
                <div className="text-slate-400 text-[11px]">Total Blast Radius</div>
                <div className="text-lg font-bold mt-1 text-slate-100">
                  {impactData.impact_summary.blast_radius_total} resources
                </div>
              </div>
              <div className="p-3 rounded-lg bg-slate-950 border border-slate-800">
                <div className="text-slate-400 text-[11px]">Impacted Repos</div>
                <div className="text-lg font-bold mt-1 text-blue-300">
                  {impactData.impact_summary.impacted_repositories_count}
                </div>
              </div>
              <div className="p-3 rounded-lg bg-slate-950 border border-slate-800">
                <div className="text-slate-400 text-[11px]">Impacted Services</div>
                <div className="text-lg font-bold mt-1 text-purple-300">
                  {impactData.impact_summary.impacted_services_count}
                </div>
              </div>
              <div className="p-3 rounded-lg bg-slate-950 border border-slate-800">
                <div className="text-slate-400 text-[11px]">Dirty Repos in Radius</div>
                <div className="text-lg font-bold mt-1 text-amber-300">
                  {impactData.impact_summary.dirty_repositories_in_radius}
                </div>
              </div>
            </div>

            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 text-xs">
              {/* Upstream Impact / Transitive Blast Radius */}
              <div className="p-4 rounded-lg bg-slate-950 border border-slate-800 space-y-2.5">
                <div className="font-semibold text-amber-300 flex items-center justify-between">
                  <span className="flex items-center gap-1.5">
                    <ShieldAlert className="w-4 h-4" />
                    Transitive Blast Radius (Who is Affected if {impactData.focal_resource.canonical_name} Changes)
                  </span>
                  <span className="text-[11px] text-slate-400">
                    {impactData.blast_radius.length} nodes
                  </span>
                </div>

                {impactData.blast_radius.length === 0 ? (
                  <div className="text-slate-500 py-2">
                    No upstream dependents are impacted by changes to this resource.
                  </div>
                ) : (
                  <div className="space-y-1.5 max-h-64 overflow-y-auto pr-1">
                    {impactData.blast_radius.map((node: any) => (
                      <div
                        key={node.id}
                        className="p-2.5 rounded-lg bg-slate-900 border border-slate-800 flex items-center justify-between gap-2"
                      >
                        <div className="flex items-center gap-2 min-w-0">
                          <span className="px-1.5 py-0.5 rounded bg-blue-500/15 text-blue-300 font-mono text-[10px]">
                            Hop {node.hop_distance}
                          </span>
                          <button
                            onClick={() => onOpenDetail(node.id)}
                            className="font-semibold text-slate-100 hover:text-blue-400 truncate"
                          >
                            {node.canonical_name}
                          </button>
                          <span className="text-[10px] px-1.5 py-0.5 rounded bg-slate-800 text-slate-400 font-mono">
                            {node.resource_type}
                          </span>
                        </div>
                        <div className="flex items-center gap-1.5 shrink-0">
                          {onOpenQuality && node.resource_type === 'REPOSITORY' && (
                            <button
                              onClick={() => onOpenQuality(node.canonical_name)}
                              className="px-1.5 py-0.5 rounded bg-cyan-500/15 hover:bg-cyan-500/25 text-cyan-300 text-[10px] font-medium"
                              title="Inspect in Quality & Testing Center (read-only navigation)"
                            >
                              Quality →
                            </button>
                          )}
                          {node.is_dirty && (
                            <span className="px-1.5 py-0.5 rounded bg-amber-500/15 text-amber-300 text-[10px]">
                              Dirty Git
                            </span>
                          )}
                          {node.active_port && (
                            <span className="font-mono text-[10px] text-emerald-400">
                              :{node.active_port}
                            </span>
                          )}
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {/* Direct Downstream Dependencies */}
              <div className="p-4 rounded-lg bg-slate-950 border border-slate-800 space-y-2.5">
                <div className="font-semibold text-emerald-300 flex items-center justify-between">
                  <span className="flex items-center gap-1.5">
                    <Layers className="w-4 h-4" />
                    Direct Outgoing Edges (What {impactData.focal_resource.canonical_name} Relies On / Produces)
                  </span>
                  <span className="text-[11px] text-slate-400">
                    {impactData.direct_outgoing.length} edges
                  </span>
                </div>

                {impactData.direct_outgoing.length === 0 ? (
                  <div className="text-slate-500 py-2">
                    Leaf resource (no outgoing dependencies).
                  </div>
                ) : (
                  <div className="space-y-1.5 max-h-64 overflow-y-auto pr-1">
                    {impactData.direct_outgoing.map((node: any, idx: number) => (
                      <div
                        key={`${node.id}-${idx}`}
                        className="p-2.5 rounded-lg bg-slate-900 border border-slate-800 flex items-center justify-between gap-2"
                      >
                        <span className="px-2 py-0.5 rounded bg-emerald-500/15 text-emerald-300 font-mono text-[10px]">
                          {node.relationship} →
                        </span>
                        <div className="flex items-center gap-2 truncate">
                          <button
                            onClick={() => onOpenDetail(node.id)}
                            className="font-semibold text-slate-100 hover:text-blue-400 truncate"
                          >
                            {node.canonical_name}
                          </button>
                          <span className="text-[10px] px-1.5 py-0.5 rounded bg-slate-800 text-slate-400 font-mono">
                            {node.resource_type}
                          </span>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          </div>
        )}
      </div>

      {/* Full Directed Edge Inventory with Relationship Filter */}
      <div className="rounded-xl bg-slate-900/60 border border-slate-800 p-4 space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <h3 className="text-sm font-semibold text-slate-200">
            Directed Relationship Edges ({filteredEdges.length})
          </h3>
          <div className="flex items-center gap-1.5 flex-wrap">
            {['ALL', 'DEPENDS_ON', 'PRODUCES', 'DEPLOYED_TO', 'TESTS', 'DOCUMENTS'].map((rel) => (
              <button
                key={rel}
                onClick={() => setRelFilter(rel)}
                className={`px-2.5 py-1 rounded-lg text-xs font-mono transition ${
                  relFilter === rel
                    ? 'bg-blue-600 text-white'
                    : 'bg-slate-950 text-slate-400 hover:text-slate-200 border border-slate-800'
                }`}
              >
                {rel}
              </button>
            ))}
          </div>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3 text-xs">
          {filteredEdges.map((edge: any) => {
            const src = nodes.find((n) => n.id === edge.source);
            const tgt = nodes.find((n) => n.id === edge.target);
            return (
              <div
                key={edge.id}
                className="p-3 rounded-lg bg-slate-950 border border-slate-800 flex items-center justify-between gap-2"
              >
                <button
                  onClick={() => src && onOpenDetail(src.id)}
                  className="font-semibold text-slate-200 hover:text-blue-400 truncate"
                >
                  {src?.name || edge.source}
                </button>
                <span className="px-2 py-0.5 rounded bg-blue-500/15 text-blue-300 font-mono text-[10px] shrink-0">
                  {edge.relationship_type} →
                </span>
                <button
                  onClick={() => tgt && onOpenDetail(tgt.id)}
                  className="font-semibold text-emerald-300 hover:text-blue-400 truncate"
                >
                  {tgt?.name || edge.target}
                </button>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
};

