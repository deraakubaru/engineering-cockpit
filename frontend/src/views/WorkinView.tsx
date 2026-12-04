import React, { useState } from 'react';
import type { NavDomain } from '../shell/types';
import { WorkTasksPanel } from '../components/WorkTasksPanel';
import { WorkTaskDetail } from '../components/WorkTaskDetail';

export interface WorkinViewProps {
  overview: any | null;
  onNavigate: (domain: NavDomain) => void;
}

/**
 * Mockup of the "start work" page. Numbers and lists come from the overview data that is
 * already loaded; dashed panels are placeholders for data that does not exist yet.
 */
const Panel: React.FC<{ title: string; hint?: string; placeholder?: boolean; children: React.ReactNode }> = ({
  title,
  hint,
  placeholder,
  children,
}) => (
  <section
    className={`rounded-xl p-4 space-y-3 min-w-0 ${placeholder ? 'border border-dashed border-slate-700 bg-slate-900/20' : 'border border-slate-800 bg-slate-900/50'}`}
  >
    <div className="flex items-center justify-between gap-2">
      <h2 className="text-sm font-semibold text-slate-200">{title}</h2>
      {placeholder && <span className="text-[10px] uppercase tracking-wider text-slate-500">belum ada data</span>}
    </div>
    {hint && <p className="text-[11px] text-slate-500">{hint}</p>}
    {children}
  </section>
);

const Go: React.FC<{ label: string; onClick: () => void }> = ({ label, onClick }) => (
  <button onClick={onClick} className="text-[11px] px-2.5 py-1 rounded-md bg-slate-800 hover:bg-slate-700 text-slate-200">
    {label}
  </button>
);

export const WorkinView: React.FC<WorkinViewProps> = ({ overview, onNavigate }) => {
  const [openTaskId, setOpenTaskId] = useState<string | null>(null);
  const counts = overview?.counts ?? {};
  const attention: any[] = overview?.attention_repositories ?? [];
  const events: any[] = (overview?.recent_events ?? []).slice(0, 5);

  if (openTaskId) {
    return <WorkTaskDetail key={openTaskId} taskId={openTaskId} onBack={() => setOpenTaskId(null)} />;
  }

  return (
    <div className="space-y-5" data-testid="workin">
      <div>
        <h1 className="text-xl font-bold text-slate-100">Workin&apos;</h1>
        <p className="text-xs text-slate-400 mt-1">
          Mockup layout untuk mulai kerja. Angka di sini sudah real; bagian bergaris putus-putus belum punya data.
        </p>
      </div>

      <WorkTasksPanel onOpen={setOpenTaskId} />

      <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">

        <Panel title="Service">
          <div className="text-2xl font-bold text-slate-100">
            {counts.running_services ?? 0}
            <span className="text-sm font-normal text-slate-500"> / {counts.total_services ?? 0} jalan</span>
          </div>
          <Go label="Buka Runtime" onClick={() => onNavigate('RUNTIME')} />
        </Panel>

        <Panel title="Perlu perhatian" hint="Repo yang punya perubahan belum di-commit.">
          {attention.length === 0 ? (
            <div className="text-xs text-slate-500">Semua repo bersih.</div>
          ) : (
            <ul className="space-y-1.5">
              {attention.slice(0, 6).map((r) => (
                <li key={r.id ?? r.canonical_name} className="flex items-center justify-between gap-2 text-xs">
                  <span className="text-slate-200 truncate">{r.canonical_name}</span>
                  <span className="text-amber-300 shrink-0">
                    {r.state_summary?.branch ?? '—'} · {(r.state_summary?.counts?.modified ?? 0) + (r.state_summary?.counts?.untracked ?? 0)}
                  </span>
                </li>
              ))}
            </ul>
          )}
          <Go label="Buka Repositories" onClick={() => onNavigate('REPOS')} />
        </Panel>

        <Panel title="Kejadian terakhir">
          {events.length === 0 ? (
            <div className="text-xs text-slate-500">Belum ada kejadian.</div>
          ) : (
            <ul className="space-y-1.5">
              {events.map((e, i) => (
                <li key={e.id ?? i} className="text-xs text-slate-300 truncate" title={e.summary}>
                  {e.summary}
                </li>
              ))}
            </ul>
          )}
        </Panel>

        <Panel title="Dokumen dan drift" hint="Tugas dari Harness & Baselines. Butuh audit, jadi belum ditampilkan di sini." placeholder>
          <div className="text-xs text-slate-500">Jumlah tugas terbuka akan muncul di sini.</div>
          <Go label="Buka Harness & Baselines" onClick={() => onNavigate('GOVERNANCE')} />
        </Panel>

        <Panel title="Mulai cepat" hint="Lompat ke tempat yang paling sering dipakai.">
          <div className="flex flex-wrap gap-2">
            <Go label="Repositories" onClick={() => onNavigate('REPOS')} />
            <Go label="Runtime & Services" onClick={() => onNavigate('RUNTIME')} />
            <Go label="AI Agents" onClick={() => onNavigate('AGENTS')} />
            <Go label="Harness & Baselines" onClick={() => onNavigate('GOVERNANCE')} />
          </div>
        </Panel>
      </div>
    </div>
  );
};
