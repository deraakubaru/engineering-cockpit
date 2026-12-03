import React, { useState } from 'react';
import { Crosshair, GitBranch } from 'lucide-react';
import { describeApiError } from '../../lib/api';
import { governanceApi, type BlastRadius, type HarnessComponent, type HarnessMapping } from '../../lib/governance';
import { HealthBadge } from '../../shell/StatusBadges';

const COMPONENT_GROUPS: { key: keyof HarnessMapping['graph']['harness_components']; label: string }[] = [
  { key: 'gateways', label: 'Gateways' },
  { key: 'databases', label: 'Databases' },
  { key: 'environments', label: 'Environments' },
  { key: 'test_runners', label: 'Test Runners' },
  { key: 'ai_agents', label: 'AI Agents' },
];

const Stat: React.FC<{ label: string; value: React.ReactNode; tone?: string }> = ({ label, value, tone }) => (
  <div className="p-3 rounded-xl border border-slate-800 bg-slate-900/60">
    <div className="text-[11px] text-slate-400">{label}</div>
    <div className={`text-lg font-bold mt-0.5 ${tone ?? 'text-slate-100'}`}>{value}</div>
  </div>
);

export interface HarnessMappingPanelProps {
  workspaceId: string;
  mapping: HarnessMapping;
}

/** Live consumer ↔ harness component mapping with per-component blast radius (ADR-059). */
export const HarnessMappingPanel: React.FC<HarnessMappingPanelProps> = ({ workspaceId, mapping }) => {
  const g = mapping.graph;
  const [selected, setSelected] = useState<HarnessComponent | null>(null);
  const [blast, setBlast] = useState<BlastRadius | null>(null);
  const [blastError, setBlastError] = useState<string | null>(null);
  const [blastLoading, setBlastLoading] = useState(false);

  const inspect = async (c: HarnessComponent) => {
    setSelected(c);
    setBlast(null);
    setBlastError(null);
    setBlastLoading(true);
    try {
      setBlast(await governanceApi.blastRadius(workspaceId, c.id));
    } catch (err) {
      setBlastError(describeApiError(err));
    } finally {
      setBlastLoading(false);
    }
  };

  const score = Math.round(g.integrity_score * 100);

  return (
    <div className="space-y-5">
      <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-7 gap-3">
        <Stat
          label="Mapping integrity"
          value={`${score}%`}
          tone={score >= 95 ? 'text-emerald-300' : score >= 75 ? 'text-amber-300' : 'text-rose-300'}
        />
        <Stat label="Consumers mapped" value={`${g.summary.mapped_consumers}/${g.summary.total_registered_consumers}`} />
        <Stat
          label="Unassigned"
          value={g.summary.unassigned_consumers}
          tone={g.summary.unassigned_consumers ? 'text-amber-300' : 'text-slate-100'}
        />
        <Stat label="Gateways" value={g.summary.harness_gateways} />
        <Stat label="Databases" value={g.summary.harness_databases} />
        <Stat label="Test runners" value={g.summary.harness_test_runners} />
        <Stat label="Scoped edges" value={g.summary.total_scoped_edges} />
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-5 gap-5">
        {/* Consumers */}
        <div className="xl:col-span-3 rounded-xl border border-slate-800 bg-slate-900/50 overflow-hidden">
          <div className="px-4 py-2.5 border-b border-slate-800 text-xs font-semibold text-slate-200">
            Consumer repositories ({g.consumers.length})
          </div>
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="text-[11px] uppercase text-slate-400 bg-slate-900/90 border-b border-slate-800">
                <th className="py-2 px-4">Repository</th>
                <th className="py-2 px-4">Branch</th>
                <th className="py-2 px-4">Health</th>
                <th className="py-2 px-4">Harness links</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {g.consumers.map((c) => (
                <tr key={c.id}>
                  <td className="py-2 px-4 text-slate-100 font-medium">
                    {c.canonical_name}
                    {c.is_unassigned && (
                      <span className="ml-2 text-[10px] px-1.5 py-0.5 rounded bg-amber-500/15 text-amber-300 border border-amber-500/30">
                        unassigned
                      </span>
                    )}
                  </td>
                  <td className="py-2 px-4 font-mono text-[11px] text-blue-300">
                    {c.branch ?? '—'}
                    {c.is_dirty && <span className="ml-1.5 text-amber-300">●</span>}
                  </td>
                  <td className="py-2 px-4">
                    <HealthBadge status={c.health_status} />
                  </td>
                  <td className="py-2 px-4 text-slate-300">{c.total_harness_links}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        {/* Components + blast radius */}
        <div className="xl:col-span-2 space-y-4">
          <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-4 space-y-3">
            <div className="text-xs font-semibold text-slate-200">Harness components</div>
            <p className="text-[11px] text-slate-400">Pick a component to see which consumers it would affect.</p>
            {COMPONENT_GROUPS.map(({ key, label }) => {
              const items = g.harness_components[key] ?? [];
              if (!items.length) return null;
              return (
                <div key={key}>
                  <div className="text-[10px] uppercase tracking-wider text-slate-500 mb-1">
                    {label} ({items.length})
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    {items.map((c) => (
                      <button
                        key={c.id}
                        onClick={() => inspect(c)}
                        className={`px-2 py-1 rounded-md text-[11px] border transition ${
                          selected?.id === c.id
                            ? 'bg-blue-600/25 border-blue-500/50 text-blue-200'
                            : 'bg-slate-800/70 border-slate-700 text-slate-300 hover:border-slate-500'
                        }`}
                      >
                        {c.canonical_name}
                        {c.dependent_consumer_count ? (
                          <span className="ml-1 text-slate-500">· {c.dependent_consumer_count}</span>
                        ) : null}
                      </button>
                    ))}
                  </div>
                </div>
              );
            })}
          </div>

          {selected && (
            <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-4 space-y-2" data-testid="blast-radius">
              <div className="flex items-center gap-2 text-xs font-semibold text-slate-200">
                <Crosshair className="w-4 h-4 text-rose-300" />
                Blast radius: {selected.canonical_name}
              </div>
              {blastLoading && <div className="text-[11px] text-slate-400">Computing…</div>}
              {blastError && <div className="text-[11px] text-rose-300">{blastError}</div>}
              {blast && (
                <>
                  <div className="text-[11px] text-slate-400">
                    {blast.blast_radius_score} impacted consumer{blast.blast_radius_score === 1 ? '' : 's'}
                  </div>
                  <ul className="space-y-1.5">
                    {blast.impacted_consumers.map((ic) => (
                      <li key={ic.consumer_id} className="text-[11px] text-slate-300">
                        <div className="flex items-center gap-2">
                          <GitBranch className="w-3 h-3 text-slate-500" />
                          <span className="font-medium text-slate-100">{ic.canonical_name}</span>
                          <span className="text-slate-500">{ic.distance} hop{ic.distance === 1 ? '' : 's'}</span>
                        </div>
                        <div className="pl-5 font-mono text-[10px] text-slate-500 truncate">{ic.path.join(' → ')}</div>
                      </li>
                    ))}
                  </ul>
                </>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
