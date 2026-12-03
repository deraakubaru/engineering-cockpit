import React, { type RefObject } from 'react';
import { AlertTriangle, Database, Globe, KeyRound, RefreshCw, Search, ShieldCheck, Terminal, X } from 'lucide-react';
import type { WorkspaceItem } from './types';

export interface AppHeaderProps {
  workspaces: WorkspaceItem[];
  selectedWorkspaceId: string | null;
  onWorkspaceSwitch: (workspaceId: string | null) => void;
  onGoHome: () => void;

  searchInputRef: RefObject<HTMLInputElement>;
  searchText: string;
  onSearchTextChange: (text: string) => void;
  searchResults: any | null;
  onClearSearch: () => void;
  onOpenSearchResource: (resourceId: string) => void;
  onOpenSearchAlerts: () => void;
  onOpenSearchEvents: () => void;
  onOpenSearchSessions: () => void;

  sseConnected: boolean;
  hasOperatorToken: boolean;
  onOpenAuth: () => void;
  loading: boolean;
  onRescan: () => void;
  onBackup: () => void;
  openAlertsCount: number;
  onOpenAlerts: () => void;
}

/** Top bar (ADR-002, ADR-004, ADR-027): brand, workspace context, search, status and global actions. */
export const AppHeader: React.FC<AppHeaderProps> = ({
  workspaces,
  selectedWorkspaceId,
  onWorkspaceSwitch,
  onGoHome,
  searchInputRef,
  searchText,
  onSearchTextChange,
  searchResults,
  onClearSearch,
  onOpenSearchResource,
  onOpenSearchAlerts,
  onOpenSearchEvents,
  onOpenSearchSessions,
  sseConnected,
  hasOperatorToken,
  onOpenAuth,
  loading,
  onRescan,
  onBackup,
  openAlertsCount,
  onOpenAlerts,
}) => (
  <header className="h-14 border-b border-slate-800/80 bg-slate-900/80 backdrop-blur px-4 flex items-center justify-between sticky top-0 z-30">
    <div className="flex items-center gap-4">
      <div onClick={onGoHome} className="flex items-center gap-2.5 cursor-pointer">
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
          <div className="text-[11px] text-slate-400">Observe · Understand · Manage · Coordinate</div>
        </div>
      </div>

      <div className="h-5 w-px bg-slate-800 mx-1" />

      {/* Workspace Context Switcher (ADR-002 & ADR-004) */}
      <div className="flex items-center gap-2 bg-slate-950 border border-slate-800 rounded-lg px-2.5 py-1">
        <Globe className="w-3.5 h-3.5 text-blue-400" />
        <span className="text-xs text-slate-400">Context:</span>
        <select
          value={selectedWorkspaceId || 'GLOBAL'}
          onChange={(e) => onWorkspaceSwitch(e.target.value === 'GLOBAL' ? null : e.target.value)}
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
          value={searchText}
          onChange={(e) => onSearchTextChange(e.target.value)}
          placeholder="Search (Ctrl+K) — repos, alerts, events, sessions..."
          className="w-full pl-8 pr-6 py-1 rounded-lg bg-slate-950 border border-slate-800 text-xs text-slate-100 focus:outline-none focus:border-blue-500"
        />
        {searchText && (
          <button
            onClick={onClearSearch}
            aria-label="Clear search"
            className="absolute right-2 top-1/2 -translate-y-1/2 text-slate-500 hover:text-slate-300"
          >
            <X className="w-3 h-3" />
          </button>
        )}
        {searchResults && (
          <div className="absolute right-0 mt-1.5 w-96 rounded-xl bg-slate-900 border border-slate-700 shadow-2xl p-3 z-50 text-xs space-y-2 max-h-96 overflow-y-auto">
            <div className="font-semibold text-slate-300 border-b border-slate-800 pb-1">
              Resources ({searchResults.resources?.length || 0})
            </div>
            {(searchResults.resources || []).map((r: any) => (
              <button
                key={r.id}
                onClick={() => onOpenSearchResource(r.id)}
                className="w-full text-left p-1.5 rounded hover:bg-slate-800 flex items-center justify-between"
              >
                <span className="font-medium text-slate-100 truncate">{r.canonical_name}</span>
                <span className="font-mono text-[10px] px-1.5 py-0.5 rounded bg-slate-800 text-blue-300">
                  {r.resource_type}
                </span>
              </button>
            ))}
            {searchResults.alerts?.length > 0 && (
              <>
                <div className="font-semibold text-amber-300 border-b border-slate-800 pb-1 pt-1">
                  Alerts ({searchResults.alerts.length})
                </div>
                {searchResults.alerts.map((a: any) => (
                  <button
                    key={a.id}
                    onClick={onOpenSearchAlerts}
                    className="w-full text-left p-1.5 rounded hover:bg-slate-800 text-slate-200 truncate block"
                  >
                    [{a.severity}] {a.title}
                  </button>
                ))}
              </>
            )}
            {searchResults.events?.length > 0 && (
              <>
                <div className="font-semibold text-cyan-300 border-b border-slate-800 pb-1 pt-1">
                  Events ({searchResults.events.length})
                </div>
                {searchResults.events.map((ev: any) => (
                  <button
                    key={ev.id}
                    onClick={onOpenSearchEvents}
                    className="w-full text-left p-1.5 rounded hover:bg-slate-800 text-slate-200 truncate block"
                  >
                    [{ev.event_type}] {ev.summary}
                  </button>
                ))}
              </>
            )}
            {searchResults.sessions?.length > 0 && (
              <>
                <div className="font-semibold text-purple-300 border-b border-slate-800 pb-1 pt-1">
                  Sessions ({searchResults.sessions.length})
                </div>
                {searchResults.sessions.map((s: any) => (
                  <button
                    key={s.id}
                    onClick={onOpenSearchSessions}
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
        <span className={`w-1.5 h-1.5 rounded-full ${sseConnected ? 'bg-emerald-400 animate-pulse' : 'bg-slate-500'}`} />
        {sseConnected ? 'SSE Live' : 'Read-Only'}
      </span>

      {/* ADR-060: Operator Auth Status & Unlock Button */}
      <button
        onClick={onOpenAuth}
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
        onClick={onRescan}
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
        onClick={onBackup}
        className="inline-flex items-center gap-1.5 text-xs px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 transition"
      >
        <Database className="w-3.5 h-3.5 text-blue-400" />
        Backup DB
      </button>

      <button
        onClick={onOpenAlerts}
        className="relative inline-flex items-center gap-1.5 text-xs px-3 py-1.5 rounded-lg bg-amber-500/10 hover:bg-amber-500/20 text-amber-300 border border-amber-500/30 transition"
      >
        <AlertTriangle className="w-3.5 h-3.5" />
        Alerts ({openAlertsCount})
      </button>
    </div>
  </header>
);
