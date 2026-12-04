import React from 'react';
import { Activity, AlertTriangle, Bot, Boxes, CheckCircle2, FileCode2, FolderGit2, LayoutDashboard, Layers, Server, Settings, ShieldCheck, Terminal, Play } from 'lucide-react';
import type { NavDomain } from './types';

type Accent = 'blue' | 'cyan' | 'emerald' | 'purple';

const ACTIVE_CLASS: Record<Accent, string> = {
  blue: 'bg-blue-600/20 text-blue-300 border border-blue-500/30',
  cyan: 'bg-cyan-600/20 text-cyan-300 border border-cyan-500/30',
  emerald: 'bg-emerald-600/20 text-emerald-300 border border-emerald-500/30',
  purple: 'bg-purple-600/20 text-purple-300 border border-purple-500/30',
};
const IDLE_CLASS = 'text-slate-400 hover:bg-slate-800/60 hover:text-slate-200';

interface NavItemProps {
  label: string;
  icon: React.ReactNode;
  active: boolean;
  accent?: Accent;
  badge?: React.ReactNode;
  badgeClass?: string;
  onClick: () => void;
}

const NavItem: React.FC<NavItemProps> = ({ label, icon, active, accent = 'blue', badge, badgeClass, onClick }) => {
  const state = active ? ACTIVE_CLASS[accent] : IDLE_CLASS;
  if (badge === undefined) {
    return (
      <button
        onClick={onClick}
        className={`w-full flex items-center gap-2.5 px-3 py-2 rounded-lg text-xs font-medium transition ${state}`}
      >
        {icon}
        {label}
      </button>
    );
  }
  return (
    <button
      onClick={onClick}
      className={`w-full flex items-center justify-between px-3 py-2 rounded-lg text-xs font-medium transition ${state}`}
    >
      <span className="flex items-center gap-2.5">
        {icon}
        {label}
      </span>
      <span className={`text-[10px] px-1.5 py-0.5 rounded ${badgeClass ?? 'bg-slate-800 text-slate-300'}`}>{badge}</span>
    </button>
  );
};

const NavGroup: React.FC<{ title: string; children: React.ReactNode }> = ({ title, children }) => (
  <div>
    <div className="px-2.5 pb-1 text-[10px] font-semibold uppercase tracking-wider text-slate-500">{title}</div>
    <div className="space-y-1">{children}</div>
  </div>
);

export interface DomainSidebarProps {
  activeDomain: NavDomain;
  activeCategory: string;
  counts: Record<string, number> | undefined;
  workspaceCount: number;
  onNavigate: (domain: NavDomain) => void;
  onOpenRegistry: (category: string) => void;
  onOpenLogs: () => void;
}

/** Left navigation: canonical 5-group / 12-destination architecture (ADR-001). */
export const DomainSidebar: React.FC<DomainSidebarProps> = ({
  activeDomain,
  activeCategory,
  counts,
  workspaceCount,
  onNavigate,
  onOpenRegistry,
  onOpenLogs,
}) => {
  const c = counts ?? {};
  const is = (d: NavDomain) => activeDomain === d;

  return (
    <aside className="w-60 border-r border-slate-800/80 bg-slate-900/40 p-3 flex flex-col justify-between shrink-0 min-h-0 overflow-y-auto">
      <div className="space-y-4">
        <NavGroup title="Mulai">
          <NavItem
            label="Workin'"
            icon={<Play className="w-4 h-4 text-emerald-400" />}
            active={is('WORKIN')}
            accent="emerald"
            onClick={() => onNavigate('WORKIN')}
          />
        </NavGroup>

        <NavGroup title="Workspace">
          <NavItem
            label="Repositories"
            icon={<FolderGit2 className="w-4 h-4" />}
            active={is('REPOS')}
            badge={c.total_repositories ?? 0}
            onClick={() => onNavigate('REPOS')}
          />
          <NavItem
            label="Projects & Workspaces"
            icon={<Layers className="w-4 h-4" />}
            active={is('WORKSPACES')}
            badge={workspaceCount}
            onClick={() => onNavigate('WORKSPACES')}
          />
        </NavGroup>

        <NavGroup title="Operations">
          <NavItem
            label="Runtime & Services"
            icon={<Server className="w-4 h-4 text-emerald-400" />}
            active={is('RUNTIME')}
            accent="cyan"
            badge={`${c.running_services ?? 0}/${c.total_services ?? 0}`}
            badgeClass="bg-slate-800 text-emerald-300"
            onClick={() => onNavigate('RUNTIME')}
          />
        </NavGroup>

        <NavGroup title="Engineering">
          <NavItem
            label="AI Agents"
            icon={<Bot className="w-4 h-4 text-cyan-400" />}
            active={is('AGENTS')}
            accent="purple"
            onClick={() => onNavigate('AGENTS')}
          />
          <NavItem
            label="Harness & Baselines"
            icon={<ShieldCheck className="w-4 h-4 text-emerald-400" />}
            active={is('GOVERNANCE')}
            accent="emerald"
            onClick={() => onNavigate('GOVERNANCE')}
          />
        </NavGroup>

        {/* Kept reachable, collapsed by default: nothing is removed, just out of the way. */}
        <details className="group">
          <summary className="cursor-pointer list-none px-2.5 pb-1 text-[10px] font-semibold uppercase tracking-wider text-slate-500 hover:text-slate-300 flex items-center justify-between">
            <span>Lanjutan</span>
            <span className="normal-case font-normal">klik untuk buka</span>
          </summary>
          <div className="mt-2 space-y-1">
            <NavItem
              label="Overview"
              icon={<LayoutDashboard className="w-4 h-4" />}
              active={is('OVERVIEW')}
              badge="Global"
              badgeClass="bg-slate-800 text-slate-400"
              onClick={() => onNavigate('OVERVIEW')}
            />
            <NavItem
              label="Resource Registry"
              icon={<Boxes className="w-4 h-4" />}
              active={is('REGISTRY') && activeCategory !== 'REPOSITORY'}
              badge={c.total_resources ?? 0}
              onClick={() => onOpenRegistry('ALL')}
            />
            <NavItem
              label="System Observability"
              icon={<AlertTriangle className="w-4 h-4 text-amber-400" />}
              active={is('OBSERVABILITY')}
              badge={c.open_alerts ?? 0}
              badgeClass="bg-amber-500/20 text-amber-300"
              onClick={() => onNavigate('OBSERVABILITY')}
            />
            <NavItem
              label="Logs & Events"
              icon={<Terminal className="w-4 h-4 text-cyan-400" />}
              active={is('LOGS')}
              accent="emerald"
              badge="SSE"
              badgeClass="bg-slate-800 text-cyan-300"
              onClick={onOpenLogs}
            />
            <NavItem
              label="Quality & Testing"
              icon={<CheckCircle2 className="w-4 h-4 text-emerald-400" />}
              active={is('QUALITY')}
              accent="emerald"
              onClick={() => onNavigate('QUALITY')}
            />
            <NavItem
              label="Knowledge Base & Sessions"
              icon={<FileCode2 className="w-4 h-4 text-purple-400" />}
              active={is('SESSIONS')}
              onClick={() => onNavigate('SESSIONS')}
            />
            <NavItem
              label="Activity History & Audit"
              icon={<Activity className="w-4 h-4" />}
              active={is('AUDIT')}
              onClick={() => onNavigate('AUDIT')}
            />
            <NavItem
              label="Settings & Configuration"
              icon={<Settings className="w-4 h-4 text-emerald-400" />}
              active={is('SETTINGS')}
              onClick={() => onNavigate('SETTINGS')}
            />
          </div>
        </details>
      </div>

      <div className="p-3 rounded-xl bg-slate-900 border border-slate-800 text-[11px] text-slate-400 space-y-1">
        <div className="font-semibold text-slate-200 flex items-center justify-between">
          <span>ADR-001..056 Active</span>
          <span className="w-2 h-2 rounded-full bg-emerald-400" />
        </div>
        <div>SQLite WAL</div>
        <div className="text-[10px] text-slate-500 truncate">Root: C:\laragon\www</div>
      </div>
    </aside>
  );
};
