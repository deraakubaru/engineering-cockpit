import React, { useEffect, useState, useCallback, useRef } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  FileText,
  Filter,
  Pause,
  Play,
  RefreshCw,
  Search,
  ShieldCheck,
  Terminal,
} from 'lucide-react';
import { apiGet, apiStream } from '../lib/api';

interface LogSourceItem {
  source_id: string;
  resource_id?: string | null;
  name: string;
  category: 'MANAGED_PROCESS' | 'APPLICATION_LOG' | 'UNBOUND' | string;
  source_type?: string;
  ownership_status?: 'BOUND' | 'AMBIGUOUS_UNBOUND' | string;
  workspace_ids?: string[];
  file_path: string;
  log_path?: string;
  size_kb: number;
  updated_at: string;
}

interface LogEntryItem {
  line_no: number;
  severity: 'INFO' | 'WARNING' | 'ERROR' | string;
  text: string;
}

interface LogTailResponse {
  found: boolean;
  error?: string;
  source?: LogSourceItem;
  level_filter?: string;
  search_query?: string | null;
  counts?: { INFO?: number; WARNING?: number; ERROR?: number };
  total_matched?: number;
  entries?: LogEntryItem[];
  read_at?: string;
}

interface LiveLogViewerProps {
  selectedWorkspaceId?: string | null;
  initialSourceHint?: string | null;
  initialLevelHint?: string | null;
  showToast: (text: string, kind?: 'info' | 'warn' | 'error') => void;
}

export const LiveLogViewer: React.FC<LiveLogViewerProps> = ({
  selectedWorkspaceId = null,
  initialSourceHint,
  initialLevelHint,
  showToast,
}) => {
  const [sources, setSources] = useState<LogSourceItem[]>([]);
  const [selectedSourceId, setSelectedSourceId] = useState<string>('');
  const [levelFilter, setLevelFilter] = useState<string>(initialLevelHint || 'ALL');
  const [searchQuery, setSearchQuery] = useState<string>('');
  const [maxLines, setMaxLines] = useState<number>(150);
  const [tailData, setTailData] = useState<LogTailResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(false);
  const [liveStreamEnabled, setLiveStreamEnabled] = useState<boolean>(true);
  const logContainerRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (initialLevelHint) {
      setLevelFilter(initialLevelHint);
    }
  }, [initialLevelHint]);

  const loadSources = useCallback(async () => {
    try {
      const wsQuery = selectedWorkspaceId
        ? `?workspace_id=${encodeURIComponent(selectedWorkspaceId)}`
        : '';
      const list = await apiGet<LogSourceItem[]>(`/logs/sources${wsQuery}`);
      setSources(list || []);
      if (list && list.length > 0) {
        if (initialSourceHint) {
          const hints = initialSourceHint
            .split('|')
            .map((h) => h.toLowerCase().replace(/\s*\(:\d+\)$/, '').trim())
            .filter(Boolean);
          for (const hint of hints) {
            const matched = list.find(
              (s) =>
                (s.resource_id || '').toLowerCase() === hint ||
                s.source_id.toLowerCase().includes(hint) ||
                (s.name || '').toLowerCase().includes(hint) ||
                (s.file_path || '').toLowerCase().includes(hint)
            );
            if (matched) {
              setSelectedSourceId(matched.source_id);
              return;
            }
          }
        }
        setSelectedSourceId((prev) =>
          prev && list.some((s) => s.source_id === prev) ? prev : list[0].source_id
        );
      } else {
        setSelectedSourceId('');
        setTailData(null);
      }
    } catch (err: any) {
      showToast(`Failed to discover log sources: ${err.message}`, 'error');
    }
  }, [selectedWorkspaceId, initialSourceHint, showToast]);

  useEffect(() => {
    loadSources();
  }, [loadSources]);

  const fetchLogTail = useCallback(async () => {
    if (!selectedSourceId) return;
    setLoading(true);
    try {
      const params = new URLSearchParams({
        source_id: selectedSourceId,
        max_lines: String(maxLines),
      });
      if (selectedWorkspaceId) {
        params.set('workspace_id', selectedWorkspaceId);
      }
      if (levelFilter && levelFilter !== 'ALL') {
        params.set('level_filter', levelFilter);
      }
      if (searchQuery.trim()) {
        params.set('search_query', searchQuery.trim());
      }
      const res = await apiGet<LogTailResponse>(`/logs/tail?${params.toString()}`);
      setTailData(res);
    } catch (err: any) {
      showToast(`Failed to read log tail: ${err.message}`, 'error');
    } finally {
      setLoading(false);
    }
  }, [selectedSourceId, selectedWorkspaceId, maxLines, levelFilter, searchQuery, showToast]);

  useEffect(() => {
    fetchLogTail();
  }, [fetchLogTail]);

  // ADR-031 & ADR-047: Live SSE Log Stream
  useEffect(() => {
    if (!liveStreamEnabled || !selectedSourceId || searchQuery.trim()) return;
    const params = new URLSearchParams({
      source_id: selectedSourceId,
      max_lines: String(maxLines),
    });
    if (selectedWorkspaceId) {
      params.set('workspace_id', selectedWorkspaceId);
    }
    if (levelFilter && levelFilter !== 'ALL') {
      params.set('level_filter', levelFilter);
    }
    // fetch-based SSE so the operator Bearer token is sent (EventSource cannot send headers).
    const controller = new AbortController();
    apiStream(
      `/stream/logs?${params.toString()}`,
      (data) => {
        try {
          const parsed: LogTailResponse = JSON.parse(data);
          if (parsed && parsed.found) {
            setTailData(parsed);
          }
        } catch {
          // ignore parse errors
        }
      },
      controller.signal,
    ).catch((err: unknown) => {
      if (!controller.signal.aborted) {
        showToast(`Live log stream stopped: ${err instanceof Error ? err.message : String(err)}`, 'error');
      }
    });
    return () => {
      controller.abort();
    };
  }, [liveStreamEnabled, selectedSourceId, selectedWorkspaceId, maxLines, levelFilter, searchQuery, showToast]);

  const entries = tailData?.entries || [];

  return (
    <div className="space-y-5">
      {/* Header Banner */}
      <div className="bg-slate-900/90 border border-slate-800 rounded-xl p-5 flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2.5">
            <Terminal className="w-5 h-5 text-emerald-400" />
            <h2 className="text-lg font-bold text-white">
              Centralized Log Collection & Live Stream
            </h2>
            <span className="px-2 py-0.5 text-[11px] font-mono rounded bg-emerald-500/10 text-emerald-300 border border-emerald-500/30">
              ADR-031 · ADR-034 · ADR-047
            </span>
          </div>
          <p className="text-xs text-slate-400 mt-1">
            Bounded 64 KB tail reader across Cockpit-Managed Service logs and Laravel application logs with automatic secret & token redaction.
          </p>
        </div>

        <div className="flex items-center gap-2.5">
          <span className="flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-emerald-500/10 border border-emerald-500/30 text-[11px] font-medium text-emerald-300">
            <ShieldCheck className="w-3.5 h-3.5" />
            ADR-034 Secret Redaction Active
          </span>
          <button
            onClick={() => setLiveStreamEnabled((v) => !v)}
            className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium border transition ${
              liveStreamEnabled
                ? 'bg-cyan-500/15 text-cyan-300 border-cyan-500/30'
                : 'bg-slate-800 text-slate-300 border-slate-700'
            }`}
          >
            {liveStreamEnabled ? (
              <>
                <Pause className="w-3.5 h-3.5" />
                SSE Live Stream: ON
              </>
            ) : (
              <>
                <Play className="w-3.5 h-3.5" />
                SSE Live Stream: PAUSED
              </>
            )}
          </button>
          <button
            onClick={fetchLogTail}
            disabled={loading}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs font-medium text-slate-200 border border-slate-700 transition"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin text-cyan-400' : ''}`} />
            Refresh
          </button>
        </div>
      </div>

      {/* Main Split Layout: Source Sidebar + Terminal Log View */}
      <div className="grid grid-cols-1 lg:grid-cols-4 gap-4">
        {/* Left: Discovered Log Sources */}
        <div className="bg-slate-900/85 border border-slate-800 rounded-xl p-3 space-y-2 max-h-[70vh] overflow-y-auto">
          <div className="text-[11px] font-bold uppercase tracking-wider text-slate-400 px-2 py-1 flex items-center justify-between">
            <span>Log Sources ({sources.length})</span>
            <button
              onClick={loadSources}
              className="text-cyan-400 hover:underline text-[10px] font-normal"
            >
              Rescan
            </button>
          </div>
          {sources.map((src) => {
            const active = src.source_id === selectedSourceId;
            const isManaged = src.category === 'MANAGED_PROCESS';
            const isUnbound = src.ownership_status === 'AMBIGUOUS_UNBOUND';
            return (
              <button
                key={src.source_id}
                onClick={() => setSelectedSourceId(src.source_id)}
                className={`w-full text-left p-2.5 rounded-lg border transition ${
                  active
                    ? 'bg-cyan-500/15 border-cyan-500/40 text-white'
                    : 'bg-slate-950/50 border-slate-800/80 text-slate-300 hover:bg-slate-800/50'
                }`}
              >
                <div className="flex items-center justify-between gap-1">
                  <span className="text-xs font-semibold truncate" title={src.name}>
                    {src.name}
                  </span>
                  <span
                    className={`px-1.5 py-0.5 text-[9px] font-mono rounded shrink-0 ${
                      isUnbound
                        ? 'bg-amber-500/20 text-amber-300'
                        : isManaged
                        ? 'bg-cyan-500/20 text-cyan-300'
                        : 'bg-purple-500/20 text-purple-300'
                    }`}
                  >
                    {isUnbound ? 'UNBOUND' : isManaged ? 'MANAGED' : 'APP LOG'}
                  </span>
                </div>
                <div className="flex items-center justify-between text-[10px] text-slate-400 mt-1 font-mono">
                  <span>{src.size_kb} KB</span>
                  <span>
                    {src.updated_at ? new Date(src.updated_at).toLocaleTimeString() : '—'}
                  </span>
                </div>
              </button>
            );
          })}
        </div>

        {/* Right: Log Filter Bar + Terminal Output */}
        <div className="lg:col-span-3 bg-slate-900/90 border border-slate-800 rounded-xl flex flex-col overflow-hidden">
          {/* Controls Bar */}
          <div className="p-3 bg-slate-950/70 border-b border-slate-800 flex flex-wrap items-center justify-between gap-3">
            {/* Severity Filter Pills */}
            <div className="flex items-center gap-1.5">
              <Filter className="w-3.5 h-3.5 text-slate-400 mr-1" />
              {['ALL', 'INFO', 'WARNING', 'ERROR'].map((lvl) => (
                <button
                  key={lvl}
                  onClick={() => setLevelFilter(lvl)}
                  className={`px-2.5 py-1 rounded text-[11px] font-mono font-semibold border transition ${
                    levelFilter === lvl
                      ? lvl === 'ERROR'
                        ? 'bg-rose-500/20 text-rose-300 border-rose-500/40'
                        : lvl === 'WARNING'
                        ? 'bg-amber-500/20 text-amber-300 border-amber-500/40'
                        : 'bg-cyan-500/20 text-cyan-300 border-cyan-500/40'
                      : 'bg-slate-900 text-slate-400 border-slate-800 hover:text-slate-200'
                  }`}
                >
                  {lvl}
                </button>
              ))}
            </div>

            {/* Search & Line Limit */}
            <div className="flex items-center gap-2 flex-1 max-w-md">
              <div className="relative flex-1">
                <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-2" />
                <input
                  type="text"
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  placeholder="Filter log lines (e.g. Exception, SQLSTATE, 8090)..."
                  className="w-full pl-8 pr-3 py-1 bg-slate-900 border border-slate-700 rounded-lg text-xs text-slate-200 placeholder-slate-500 focus:outline-none focus:border-cyan-500"
                />
              </div>
              <select
                value={maxLines}
                onChange={(e) => setMaxLines(Number(e.target.value))}
                className="bg-slate-900 border border-slate-700 rounded-lg px-2 py-1 text-xs text-slate-200"
              >
                <option value={80}>80 lines</option>
                <option value={150}>150 lines</option>
                <option value={300}>300 lines</option>
                <option value={500}>500 lines</option>
              </select>
            </div>
          </div>

          {/* File Metadata Subbar */}
          {tailData && tailData.found && (
            <div className="px-4 py-1.5 bg-slate-950/90 border-b border-slate-800/80 flex flex-wrap items-center justify-between gap-2 text-[11px] font-mono text-slate-400">
              <span className="truncate max-w-xl" title={tailData.source?.file_path || ''}>
                File: <span className="text-slate-300">{tailData.source?.file_path || 'N/A'}</span>
              </span>
              <div className="flex items-center gap-4">
                <span>Size: {tailData.source?.size_kb ?? 0} KB</span>
                <span>
                  Tail Counts: {tailData.counts?.INFO ?? 0} INFO ·{' '}
                  <span className="text-amber-300">{tailData.counts?.WARNING ?? 0} WARN</span> ·{' '}
                  <span className="text-rose-300">{tailData.counts?.ERROR ?? 0} ERR</span>
                </span>
                <span>Showing: {entries.length} lines</span>
              </div>
            </div>
          )}

          {/* Log Lines Terminal Window */}
          <div
            ref={logContainerRef}
            className="p-4 bg-slate-950 font-mono text-xs overflow-y-auto max-h-[58vh] min-h-[380px] space-y-1"
          >
            {entries.length === 0 ? (
              <div className="text-slate-500 py-12 text-center">
                No matching log lines found for current filter criteria.
              </div>
            ) : (
              entries.map((entry) => (
                <div
                  key={entry.line_no}
                  className={`flex items-start gap-2.5 px-2 py-0.5 rounded leading-relaxed hover:bg-slate-900/90 ${
                    entry.severity === 'ERROR'
                      ? 'bg-rose-950/30 text-rose-200 border-l-2 border-rose-500'
                      : entry.severity === 'WARNING'
                      ? 'bg-amber-950/20 text-amber-200 border-l-2 border-amber-500'
                      : 'text-slate-300'
                  }`}
                >
                  <span className="text-[10px] text-slate-600 select-none w-8 shrink-0 text-right">
                    {entry.line_no}
                  </span>
                  <span
                    className={`text-[10px] font-bold px-1.5 rounded shrink-0 ${
                      entry.severity === 'ERROR'
                        ? 'bg-rose-500/20 text-rose-300'
                        : entry.severity === 'WARNING'
                        ? 'bg-amber-500/20 text-amber-300'
                        : 'bg-slate-800 text-slate-400'
                    }`}
                  >
                    {entry.severity}
                  </span>
                  <span className="break-all whitespace-pre-wrap">{entry.text}</span>
                </div>
              ))
            )}
          </div>
        </div>
      </div>
    </div>
  );
};

