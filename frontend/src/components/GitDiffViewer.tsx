import React, { useEffect, useState, useCallback } from 'react';
import { FileDiff, GitBranch, GitCommit, Lock, RefreshCw, ShieldAlert } from 'lucide-react';
import { apiGet } from '../lib/api';

interface GitDiffViewerProps {
  resourceId: string;
  repoName?: string;
  branches: { name: string; last_activity: string; is_current: boolean }[];
  currentBranch: string;
  onOpenQuality?: (repoName: string) => void;
}

export const GitDiffViewer: React.FC<GitDiffViewerProps> = ({
  resourceId,
  repoName,
  branches,
  currentBranch,
  onOpenQuality,
}) => {
  const [mode, setMode] = useState<'working_tree' | 'staged' | 'branch_compare'>('working_tree');
  const [baseRef, setBaseRef] = useState<string>(currentBranch || 'main');
  const [targetRef, setTargetRef] = useState<string>(
    branches.find((b) => !b.is_current)?.name || currentBranch || 'main'
  );
  const [selectedFile, setSelectedFile] = useState<string | null>(null);
  const [diffData, setDiffData] = useState<any | null>(null);
  const [loading, setLoading] = useState<boolean>(false);

  const loadDiff = useCallback(async () => {
    setLoading(true);
    try {
      const params = new URLSearchParams({ mode });
      if (mode === 'branch_compare') {
        params.set('base_ref', baseRef);
        params.set('target_ref', targetRef);
      }
      if (selectedFile) {
        params.set('file_path', selectedFile);
      }
      const res = await apiGet<any>(`/resources/${resourceId}/git-diff?${params.toString()}`);
      setDiffData(res);
    } catch (err) {
      console.error('Failed to load git diff:', err);
    } finally {
      setLoading(false);
    }
  }, [resourceId, mode, baseRef, targetRef, selectedFile]);

  useEffect(() => {
    loadDiff();
  }, [loadDiff]);

  const renderDiffLines = (patch: string) => {
    const lines = patch.split('\n');
    return lines.map((line, idx) => {
      let cls = 'text-slate-300';
      if (line.startsWith('+++') || line.startsWith('---') || line.startsWith('diff --git')) {
        cls = 'text-blue-300 font-semibold bg-blue-950/30';
      } else if (line.startsWith('@@')) {
        cls = 'text-cyan-300 bg-cyan-950/30';
      } else if (line.startsWith('+')) {
        cls = 'text-emerald-300 bg-emerald-950/30';
      } else if (line.startsWith('-')) {
        cls = 'text-rose-300 bg-rose-950/30';
      } else if (line.includes('REDACTED')) {
        cls = 'text-amber-300 bg-amber-950/40 font-semibold';
      }
      return (
        <div key={idx} className={`px-3 py-0.5 font-mono text-[11px] whitespace-pre ${cls}`}>
          {line || ' '}
        </div>
      );
    });
  };

  return (
    <div className="p-5 rounded-xl bg-slate-900/60 border border-slate-800 space-y-4">
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-3">
        <div>
          <h3 className="text-sm font-semibold text-slate-200 flex items-center gap-2">
            <FileDiff className="w-4 h-4 text-blue-400" />
            Read-Only Visual Diff & Branch Comparison Viewer (ADR-028 & ADR-034)
          </h3>
          <p className="text-xs text-slate-400 mt-0.5">
            Executed with <code className="text-emerald-300">git --no-optional-locks diff</code>. Sensitive{' '}
            <code className="text-amber-300">.env*</code> files are automatically redacted.
          </p>
        </div>

        <div className="flex items-center gap-2 flex-wrap">
          {[
            { id: 'working_tree', label: 'Working Tree (HEAD)' },
            { id: 'staged', label: 'Staged (--cached)' },
            { id: 'branch_compare', label: 'Branch Compare' },
          ].map((m) => (
            <button
              key={m.id}
              onClick={() => {
                setSelectedFile(null);
                setMode(m.id as any);
              }}
              className={`px-3 py-1.5 rounded-lg text-xs font-medium transition ${
                mode === m.id
                  ? 'bg-blue-600 text-white'
                  : 'bg-slate-950 text-slate-400 hover:text-slate-200 border border-slate-800'
              }`}
            >
              {m.label}
            </button>
          ))}

          <button
            onClick={loadDiff}
            disabled={loading}
            className="p-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300"
            title="Refresh Diff"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin text-blue-400' : ''}`} />
          </button>

          {onOpenQuality && repoName && (
            <button
              onClick={() => onOpenQuality(repoName)}
              className="px-2.5 py-1.5 rounded-lg bg-cyan-500/15 hover:bg-cyan-500/25 text-cyan-300 border border-cyan-500/30 text-xs font-medium transition"
              title="Open in Quality & Testing Center (read-only navigation)"
            >
              Open in Quality Center →
            </button>
          )}
        </div>
      </div>

      {/* Branch Selector Bar when in Branch Compare mode */}
      {mode === 'branch_compare' && (
        <div className="p-3 rounded-lg bg-slate-950 border border-slate-800 flex flex-wrap items-center gap-3 text-xs">
          <div className="flex items-center gap-2">
            <GitBranch className="w-3.5 h-3.5 text-slate-400" />
            <span className="text-slate-400">Base Branch:</span>
            <select
              value={baseRef}
              onChange={(e) => setBaseRef(e.target.value)}
              className="px-2.5 py-1 rounded bg-slate-900 border border-slate-700 text-slate-100 font-mono"
            >
              {branches.map((b) => (
                <option key={b.name} value={b.name}>
                  {b.name}
                </option>
              ))}
            </select>
          </div>

          <span className="text-slate-500 font-mono">..</span>

          <div className="flex items-center gap-2">
            <GitBranch className="w-3.5 h-3.5 text-blue-400" />
            <span className="text-slate-400">Target Branch:</span>
            <select
              value={targetRef}
              onChange={(e) => setTargetRef(e.target.value)}
              className="px-2.5 py-1 rounded bg-slate-900 border border-slate-700 text-slate-100 font-mono"
            >
              {branches.map((b) => (
                <option key={b.name} value={b.name}>
                  {b.name}
                </option>
              ))}
            </select>
          </div>

          {diffData?.commits_between?.length > 0 && (
            <span className="px-2 py-0.5 rounded bg-blue-500/15 text-blue-300 border border-blue-500/30">
              {diffData.commits_between.length} commits between {baseRef}..{targetRef}
            </span>
          )}
        </div>
      )}

      {/* Commits Between Branches (if any) */}
      {mode === 'branch_compare' && diffData?.commits_between?.length > 0 && (
        <div className="p-3 rounded-lg bg-slate-950 border border-slate-800 space-y-1.5 max-h-40 overflow-y-auto text-xs">
          <div className="font-semibold text-slate-300 flex items-center gap-1.5">
            <GitCommit className="w-3.5 h-3.5 text-blue-400" />
            Commits in {targetRef} not in {baseRef}:
          </div>
          {diffData.commits_between.map((c: any) => (
            <div key={c.hash} className="flex items-center justify-between gap-2 py-1 border-t border-slate-900">
              <div className="flex items-center gap-2 truncate">
                <span className="font-mono text-blue-400">{c.hash}</span>
                <span className="text-slate-200 truncate">{c.subject}</span>
              </div>
              <span className="text-slate-500 shrink-0">
                {c.author} · {c.relative_time}
              </span>
            </div>
          ))}
        </div>
      )}

      {diffData && (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
          {/* Left Column: Changed Files List */}
          <div className="rounded-lg bg-slate-950 border border-slate-800 p-3 space-y-2 max-h-[500px] overflow-y-auto text-xs">
            <div className="flex items-center justify-between border-b border-slate-800 pb-2">
              <span className="font-semibold text-slate-300">
                Changed Files ({diffData.changed_files?.length || 0})
              </span>
              {selectedFile && (
                <button
                  onClick={() => setSelectedFile(null)}
                  className="text-[11px] text-blue-400 hover:underline"
                >
                  Show All Files
                </button>
              )}
            </div>

            {(!diffData.changed_files || diffData.changed_files.length === 0) ? (
              <div className="text-slate-500 py-4 text-center">
                No tracked file differences in this view.
              </div>
            ) : (
              <div className="space-y-1">
                {diffData.changed_files.map((f: any) => (
                  <button
                    key={f.path}
                    onClick={() => setSelectedFile(f.path === selectedFile ? null : f.path)}
                    className={`w-full text-left px-2.5 py-2 rounded-lg flex items-center justify-between gap-2 transition ${
                      selectedFile === f.path
                        ? 'bg-blue-600/20 border border-blue-500/40 text-blue-200'
                        : 'hover:bg-slate-900 text-slate-300'
                    }`}
                  >
                    <div className="truncate font-mono text-[11px] flex items-center gap-1.5">
                      {f.sensitive && <Lock className="w-3 h-3 text-amber-400 shrink-0" />}
                      <span className="truncate">{f.path}</span>
                    </div>
                    <div className="flex items-center gap-1.5 shrink-0 font-mono text-[10px]">
                      {f.sensitive ? (
                        <span className="px-1.5 py-0.5 rounded bg-amber-500/20 text-amber-300">
                          REDACTED
                        </span>
                      ) : (
                        <>
                          <span className="text-emerald-400">+{f.additions}</span>
                          <span className="text-rose-400">-{f.deletions}</span>
                        </>
                      )}
                    </div>
                  </button>
                ))}
              </div>
            )}
          </div>

          {/* Right 2 Columns: Unified Diff Output */}
          <div className="lg:col-span-2 rounded-lg bg-slate-950 border border-slate-800 overflow-hidden flex flex-col max-h-[500px]">
            <div className="px-3.5 py-2 bg-slate-900 border-b border-slate-800 flex items-center justify-between text-xs">
              <span className="font-mono text-slate-300">
                {selectedFile ? `File: ${selectedFile}` : 'Unified Diff Patch (All Safe Files)'}
              </span>
              {diffData.redacted && (
                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-amber-500/20 text-amber-300 text-[11px]">
                  <ShieldAlert className="w-3 h-3" />
                  ADR-034 Secret Guard Active
                </span>
              )}
            </div>
            <div className="overflow-auto flex-1 py-2">
              {renderDiffLines(diffData.diff_patch || 'No diff output.')}
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

