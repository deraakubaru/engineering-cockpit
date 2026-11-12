import React, { useEffect, useState, useCallback } from 'react';
import {
  BookOpen,
  Bot,
  CheckCircle2,
  ClipboardCopy,
  Cpu,
  FileCode2,
  FileText,
  FolderGit2,
  GitBranch,
  Layers,
  Play,
  Plus,
  RefreshCw,
  Send,
  Server,
  ShieldCheck,
  Sparkles,
  Terminal,
  X,
} from 'lucide-react';
import { apiGet, apiPatch, apiPost } from '../lib/api';

interface AgentSessionHubProps {
  selectedWorkspaceId: string | null;
  onSelectResource: (resourceId: string) => void;
  showToast: (text: string, kind?: 'info' | 'warn' | 'error') => void;
  initialTab?: 'SESSIONS' | 'TASK_BRIEF' | 'KNOWLEDGE' | 'MCP_BRIDGE';
}

export const AgentSessionHub: React.FC<AgentSessionHubProps> = ({
  selectedWorkspaceId,
  onSelectResource,
  showToast,
  initialTab = 'SESSIONS',
}) => {
  const [activeTab, setActiveTab] = useState<'SESSIONS' | 'TASK_BRIEF' | 'KNOWLEDGE' | 'MCP_BRIDGE'>(
    initialTab
  );

  useEffect(() => {
    setActiveTab(initialTab);
  }, [initialTab]);
  const [sessions, setSessions] = useState<any[]>([]);
  const [resources, setResources] = useState<any[]>([]);
  const [knowledgeDocs, setKnowledgeDocs] = useState<any[]>([]);
  const [selectedDocContent, setSelectedDocContent] = useState<any | null>(null);
  const [docCategoryFilter, setDocCategoryFilter] = useState<string>('ALL');
  const [docSearch, setDocSearch] = useState<string>('');
  const [mcpManifest, setMcpManifest] = useState<any | null>(null);
  const [loading, setLoading] = useState<boolean>(false);

  // New Session Form State
  const [showNewSessionForm, setShowNewSessionForm] = useState<boolean>(false);
  const [newSessionCode, setNewSessionCode] = useState<string>('SESSION #WMS-2026-002');
  const [newSessionTitle, setNewSessionTitle] = useState<string>(
    'WMS Putaway & SQL Portability Hardening'
  );
  const [newSessionNotes, setNewSessionNotes] = useState<string>(
    'Scoped to backend-wms-daily + web-daily + local-sandbox-gateway (:8090).'
  );
  const [selectedResIds, setSelectedResIds] = useState<string[]>([]);

  // Record Agent Implementation Report Modal State
  const [interactionSessionId, setInteractionSessionId] = useState<string | null>(null);
  const [interactionAgent, setInteractionAgent] = useState<string>('Antigravity');
  const [interactionObjective, setInteractionObjective] = useState<string>(
    'Refactor SQL-03 String Concat & Verify PHPUnit Suite'
  );
  const [interactionResponse, setInteractionResponse] = useState<string>(
    'Replaced + string concatenation with driver-aware CONCAT/|| and verified 2/2 passing tests via Laragon PHP 8.3.30.'
  );
  const [interactionFiles, setInteractionFiles] = useState<string>(
    'app/Services/DailyPOSService.php, tests/Unit/ExampleTest.php'
  );

  // Handoff Modal State
  const [handoffResult, setHandoffResult] = useState<any | null>(null);

  // Task Brief Bundler State (ADR-032)
  const [briefTitle, setBriefTitle] = useState<string>(
    'Implement WMS Inbound License Plate Validation & Portable SQL'
  );
  const [briefGoal, setBriefGoal] = useState<string>(
    'Inspect backend-wms-daily inbound license plate flow and web-daily WMS UI integration. Ensure all queries pass check-sql-portability.cjs and PHPUnit in-memory SQLite tests.'
  );
  const [briefAgent, setBriefAgent] = useState<string>('Antigravity');
  const [briefSessionId, setBriefSessionId] = useState<string>('');
  const [briefOutput, setBriefOutput] = useState<any | null>(null);
  const [generatingBrief, setGeneratingBrief] = useState<boolean>(false);

  // MCP Interactive Tool Call State (ADR-033)
  const [mcpToolName, setMcpToolName] = useState<string>('cockpit_inspect_repository');
  const [mcpToolArgs, setMcpToolArgs] = useState<string>(
    JSON.stringify({ repo_name: 'backend-wms-daily' }, null, 2)
  );
  const [mcpToolResult, setMcpToolResult] = useState<any | null>(null);

  useEffect(() => {
    setSelectedResIds([]);
    setBriefSessionId('');
  }, [selectedWorkspaceId]);

  const loadHubData = useCallback(async () => {
    setLoading(true);
    try {
      const wsQuery = selectedWorkspaceId
        ? `?workspace_id=${encodeURIComponent(selectedWorkspaceId)}`
        : '';
      const [sessList, resList, docsList, mcpData] = await Promise.all([
        apiGet<any[]>(`/sessions${wsQuery}`),
        apiGet<any[]>(`/registry/resources${wsQuery}`),
        apiGet<any[]>('/knowledge/documents'),
        apiGet<any>('/mcp/manifest'),
      ]);
      setSessions(sessList || []);
      setResources(resList || []);
      setKnowledgeDocs(docsList || []);
      setMcpManifest(mcpData);

      if (sessList && sessList.length > 0) {
        setBriefSessionId((prev) => prev || sessList[0].id);
      }

      if (resList && resList.length > 0) {
        setSelectedResIds((prev) => {
          if (prev.length > 0) return prev;
          const preferred = resList.filter(
            (r) =>
              r.registry_status === 'REGISTERED' &&
              (r.resource_type === 'REPOSITORY' || r.resource_type === 'SERVICE')
          );
          return (preferred.length > 0 ? preferred : resList).slice(0, 3).map((r) => r.id);
        });
      }
    } catch (err: any) {
      showToast(`Failed to load AI Session Hub: ${err.message}`, 'error');
    } finally {
      setLoading(false);
    }
  }, [selectedWorkspaceId, showToast]);

  useEffect(() => {
    loadHubData();
  }, [loadHubData]);

  const handleCreateSession = async () => {
    try {
      const res = await apiPost<any>('/sessions', {
        session_code: newSessionCode,
        workspace_id: selectedWorkspaceId,
        title: newSessionTitle,
        active_resource_ids: selectedResIds,
        handoff_notes: newSessionNotes,
      });
      showToast(`Engineering Session '${res.session_code}' active with live Git snapshot!`, 'info');
      setShowNewSessionForm(false);
      await loadHubData();
    } catch (err: any) {
      showToast(`Failed to create session: ${err.message}`, 'error');
    }
  };

  const handleSyncSession = async (sessionId: string) => {
    try {
      const res = await apiPost<any>(`/sessions/${sessionId}/sync`, {});
      showToast(`Synced live Git branches & runtime ports for ${res.session_code}`, 'info');
      await loadHubData();
    } catch (err: any) {
      showToast(`Session sync failed: ${err.message}`, 'error');
    }
  };

  const handleCaptureEvidence = async (sessionId: string) => {
    try {
      const res = await apiPost<any>(`/sessions/${sessionId}/evidence`, {});
      showToast(`Captured bounded Git + Quality + Runtime evidence for ${res.session_code}`, 'info');
      await loadHubData();
    } catch (err: any) {
      showToast(`Capture evidence failed: ${err.message}`, 'error');
    }
  };

  const handleGenerateHandoff = async (sessionId: string) => {
    try {
      const res = await apiPost<any>(`/sessions/${sessionId}/handoff?export_to_disk=true`, {});
      setHandoffResult(res);
      showToast(
        `Session Handoff generated & exported to ${res.exported_path}`,
        'info'
      );
      await loadHubData();
    } catch (err: any) {
      showToast(`Failed to generate handoff: ${err.message}`, 'error');
    }
  };

  const handleSaveInteraction = async () => {
    if (!interactionSessionId) return;
    try {
      await apiPost(`/sessions/${interactionSessionId}/interactions`, {
        agent_name: interactionAgent,
        task_objective: interactionObjective,
        prompt_text: `Task: ${interactionObjective}`,
        agent_response: interactionResponse,
        implementation_report: {
          objective: interactionObjective,
          files_modified: interactionFiles.split(',').map((s) => s.trim()),
          validation_performed: 'PHPUnit in-memory SQLite + check-sql-portability.cjs',
          status: 'VERIFIED',
        },
      });
      showToast('Recorded AI Agent Implementation Report into session ledger', 'info');
      setInteractionSessionId(null);
      await loadHubData();
    } catch (err: any) {
      showToast(`Failed to record interaction: ${err.message}`, 'error');
    }
  };

  const handleGenerateBrief = async () => {
    setGeneratingBrief(true);
    try {
      const res = await apiPost<any>('/agents/task-brief', {
        resource_ids: selectedResIds,
        task_title: briefTitle,
        task_goal: briefGoal,
        target_agent: briefAgent,
        session_id: briefSessionId || null,
        workspace_id: selectedWorkspaceId || null,
      });
      setBriefOutput(res);
      showToast(
        `Bundled Task Brief (${res.included_governance_files?.length || 0} governance docs + live Git & dependency graph)`,
        'info'
      );
      await loadHubData();
    } catch (err: any) {
      showToast(`Task Brief generation failed: ${err.message}`, 'error');
    } finally {
      setGeneratingBrief(false);
    }
  };

  const handleOpenKnowledgeDoc = async (docId: string) => {
    try {
      const res = await apiGet<any>(`/knowledge/document?doc_id=${encodeURIComponent(docId)}`);
      setSelectedDocContent(res);
    } catch (err: any) {
      showToast(`Failed to read document: ${err.message}`, 'error');
    }
  };

  const handleCallMcpTool = async () => {
    try {
      const parsedArgs = JSON.parse(mcpToolArgs || '{}');
      const res = await apiPost<any>('/mcp/call', {
        tool_name: mcpToolName,
        arguments: parsedArgs,
      });
      setMcpToolResult(res);
      showToast(`Executed read-only MCP tool '${mcpToolName}'`, 'info');
    } catch (err: any) {
      showToast(`MCP call error: ${err.message}`, 'error');
    }
  };

  const copyText = (text: string, label: string) => {
    navigator.clipboard.writeText(text);
    showToast(`Copied ${label} to clipboard!`, 'info');
  };

  const toggleResourceSelection = (id: string) => {
    setSelectedResIds((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]
    );
  };

  const filteredDocs = knowledgeDocs.filter((d) => {
    if (docCategoryFilter !== 'ALL' && d.category !== docCategoryFilter) return false;
    if (
      docSearch.trim() &&
      !d.title.toLowerCase().includes(docSearch.toLowerCase()) &&
      !d.doc_id.toLowerCase().includes(docSearch.toLowerCase())
    ) {
      return false;
    }
    return true;
  });

  return (
    <div className="space-y-6">
      {/* Header Banner */}
      <div className="bg-slate-900/90 border border-slate-800 rounded-xl p-5 flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2.5">
            <Bot className="w-5 h-5 text-purple-400" />
            <h2 className="text-lg font-bold text-white">
              AI Agent Integration, Engineering Sessions & Knowledge Base
            </h2>
            <span className="px-2 py-0.5 text-[11px] font-mono rounded bg-purple-500/10 text-purple-300 border border-purple-500/30">
              ADR-032 · ADR-033 · ADR-034
            </span>
          </div>
          <p className="text-xs text-slate-400 mt-1">
            Contextual Engineering Sessions · 1-Click Antigravity Task Brief Bundler · 1-Click Session Handoff Exporter · Read-Only MCP Server Bridge.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {[
            { id: 'SESSIONS', label: `1. Engineering Sessions (${sessions.length})` },
            { id: 'TASK_BRIEF', label: '2. 1-Click Task Brief Bundler (ADR-032)' },
            { id: 'KNOWLEDGE', label: `3. Knowledge Base (${knowledgeDocs.length} Docs)` },
            { id: 'MCP_BRIDGE', label: '4. MCP Server Bridge (ADR-033)' },
          ].map((tab) => (
            <button
              key={tab.id}
              onClick={() => setActiveTab(tab.id as any)}
              className={`px-3 py-1.5 rounded-lg text-xs font-semibold border transition ${
                activeTab === tab.id
                  ? 'bg-purple-500/20 text-purple-200 border-purple-500/40'
                  : 'bg-slate-800/80 text-slate-400 border-slate-700 hover:text-slate-200'
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>
      </div>

      {/* TAB 1: CONTEXTUAL ENGINEERING SESSIONS & 1-CLICK HANDOFF */}
      {activeTab === 'SESSIONS' && (
        <div className="space-y-4">
          <div className="flex items-center justify-between">
            <span className="text-xs font-bold uppercase tracking-wider text-slate-400">
              Contextual Engineering Sessions (`firstofall.html` Killer Feature)
            </span>
            <button
              onClick={() => setShowNewSessionForm((v) => !v)}
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-purple-600/25 hover:bg-purple-600/35 text-purple-200 border border-purple-500/40 text-xs font-semibold transition"
            >
              <Plus className="w-3.5 h-3.5" />
              {showNewSessionForm ? 'Cancel' : 'New Engineering Session'}
            </button>
          </div>

          {showNewSessionForm && (
            <div className="p-5 rounded-xl bg-slate-900 border border-purple-500/40 space-y-4 text-xs">
              <div className="font-bold text-purple-200 text-sm">
                Create Contextual Engineering Session (Auto-Snapshots Git Branches & Active Services)
              </div>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                <div>
                  <label className="block text-slate-400 mb-1">Session Code</label>
                  <input
                    type="text"
                    value={newSessionCode}
                    onChange={(e) => setNewSessionCode(e.target.value)}
                    className="w-full px-3 py-1.5 rounded-lg bg-slate-950 border border-slate-700 font-mono text-slate-100"
                  />
                </div>
                <div>
                  <label className="block text-slate-400 mb-1">Session Title / Feature Goal</label>
                  <input
                    type="text"
                    value={newSessionTitle}
                    onChange={(e) => setNewSessionTitle(e.target.value)}
                    className="w-full px-3 py-1.5 rounded-lg bg-slate-950 border border-slate-700 text-slate-100"
                  />
                </div>
              </div>

              <div>
                <label className="block text-slate-400 mb-1.5">
                  Link Scoped Repositories & Runtime Services ({selectedResIds.length} selected)
                </label>
                <div className="flex flex-wrap gap-1.5 max-h-36 overflow-y-auto p-2.5 rounded-lg bg-slate-950 border border-slate-800">
                  {resources
                    .filter((r) => ['REPOSITORY', 'SERVICE'].includes(r.resource_type))
                    .map((r) => {
                      const active = selectedResIds.includes(r.id);
                      return (
                        <button
                          key={r.id}
                          type="button"
                          onClick={() => toggleResourceSelection(r.id)}
                          className={`px-2.5 py-1 rounded text-[11px] font-mono border transition ${
                            active
                              ? 'bg-purple-500/25 text-purple-200 border-purple-500/50'
                              : 'bg-slate-900 text-slate-400 border-slate-800 hover:text-slate-200'
                          }`}
                        >
                          {r.canonical_name}
                        </button>
                      );
                    })}
                </div>
              </div>

              <div>
                <label className="block text-slate-400 mb-1">Initial Continuity / Handoff Notes</label>
                <textarea
                  rows={2}
                  value={newSessionNotes}
                  onChange={(e) => setNewSessionNotes(e.target.value)}
                  className="w-full p-2.5 rounded-lg bg-slate-950 border border-slate-700 text-slate-200"
                />
              </div>

              <div className="flex justify-end">
                <button
                  onClick={handleCreateSession}
                  className="px-4 py-1.5 rounded-lg bg-purple-600 hover:bg-purple-500 text-white font-semibold"
                >
                  Create & Snapshot Session
                </button>
              </div>
            </div>
          )}

          {/* Session Cards List */}
          <div className="space-y-4">
            {sessions.map((s) => {
              const repoSnaps = s.git_branch_snapshot?.repositories || {};
              const interactions = s.agent_prompt_history || [];
              return (
                <div
                  key={s.id}
                  className="p-5 rounded-xl bg-slate-900/85 border border-slate-800 space-y-4"
                >
                  <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-800 pb-3">
                    <div>
                      <div className="flex items-center gap-2.5">
                        <span className="font-mono text-xs font-bold px-2.5 py-0.5 rounded bg-purple-500/20 text-purple-300 border border-purple-500/30">
                          {s.session_code}
                        </span>
                        <h3 className="text-base font-bold text-white">{s.title}</h3>
                        <span className="px-2 py-0.5 text-[10px] font-bold rounded bg-emerald-500/15 text-emerald-300 border border-emerald-500/30">
                          {s.status}
                        </span>
                      </div>
                      <p className="text-xs text-slate-400 mt-1">{s.handoff_notes}</p>
                    </div>

                    <div className="flex flex-wrap items-center gap-2">
                      <button
                        onClick={() => handleSyncSession(s.id)}
                        className="flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 text-xs transition"
                      >
                        <RefreshCw className="w-3.5 h-3.5 text-cyan-400" />
                        Sync Snapshot
                      </button>
                      <button
                        onClick={() => handleCaptureEvidence(s.id)}
                        className="flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-emerald-600/20 hover:bg-emerald-600/30 text-emerald-300 border border-emerald-500/30 text-xs font-medium transition"
                      >
                        <ShieldCheck className="w-3.5 h-3.5" />
                        Capture Evidence
                      </button>
                      <button
                        onClick={() => setInteractionSessionId(s.id)}
                        className="flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-cyan-500/15 hover:bg-cyan-500/25 text-cyan-300 border border-cyan-500/30 text-xs font-medium transition"
                      >
                        <Plus className="w-3.5 h-3.5" />
                        Log Agent Report
                      </button>
                      <button
                        onClick={() => handleGenerateHandoff(s.id)}
                        className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-purple-600/25 hover:bg-purple-600/35 text-purple-200 border border-purple-500/40 text-xs font-semibold transition"
                      >
                        <Sparkles className="w-3.5 h-3.5 text-purple-300" />
                        1-Click Export Session Handoff
                      </button>
                    </div>
                  </div>

                  {/* Linked Resources & Git Branch Snapshot Grid */}
                  <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 text-xs">
                    <div className="p-3.5 rounded-lg bg-slate-950/80 border border-slate-800 space-y-2">
                      <div className="font-semibold text-slate-300 flex items-center gap-1.5">
                        <GitBranch className="w-3.5 h-3.5 text-cyan-400" />
                        Git Branch & Uncommitted Working Tree Snapshot
                      </div>
                      {Object.keys(repoSnaps).length === 0 ? (
                        <div className="text-slate-500">
                          Click "Sync Snapshot" to capture Git working tree state.
                        </div>
                      ) : (
                        Object.entries(repoSnaps).map(([rname, rinfo]: [string, any]) => {
                          const evFresh = rinfo.latest_test_evidence?.freshness_status;
                          return (
                            <div
                              key={rname}
                              className="p-2 rounded bg-slate-900 border border-slate-800/80 flex items-center justify-between gap-2"
                            >
                              <div className="min-w-0 truncate">
                                <span className="font-semibold text-slate-100">{rname}</span>
                                <span className="font-mono text-cyan-300 ml-2">
                                  [{rinfo.branch}]
                                </span>
                              </div>
                              <div className="flex items-center gap-1.5 shrink-0">
                                {evFresh && (
                                  <span
                                    title={rinfo.latest_test_evidence?.freshness_reason}
                                    className={`px-1.5 py-0.5 text-[10px] font-mono rounded ${
                                      evFresh === 'FRESH'
                                        ? 'bg-emerald-500/15 text-emerald-300'
                                        : evFresh === 'DIRTY_AT_TEST'
                                        ? 'bg-amber-500/15 text-amber-300'
                                        : 'bg-slate-800 text-slate-300'
                                    }`}
                                  >
                                    TEST: {evFresh}
                                  </span>
                                )}
                                <span
                                  className={`px-2 py-0.5 text-[10px] font-mono rounded ${
                                    rinfo.is_dirty
                                      ? 'bg-amber-500/15 text-amber-300'
                                      : 'bg-emerald-500/15 text-emerald-300'
                                  }`}
                                >
                                  {rinfo.is_dirty
                                    ? `${rinfo.modified_count}M / ${rinfo.untracked_count}U`
                                    : 'CLEAN'}
                                </span>
                              </div>
                            </div>
                          );
                        })
                      )}
                    </div>

                    {/* Agent Prompt & Implementation Report Ledger */}
                    <div className="p-3.5 rounded-lg bg-slate-950/80 border border-slate-800 space-y-2">
                      <div className="font-semibold text-slate-300 flex items-center gap-1.5">
                        <Bot className="w-3.5 h-3.5 text-purple-400" />
                        AI Agent Prompts & Implementation Reports ({interactions.length})
                      </div>
                      {interactions.length === 0 ? (
                        <div className="text-slate-500">
                          No AI agent reports logged yet. Generate a Task Brief or click "Log Agent Report".
                        </div>
                      ) : (
                        <div className="space-y-2 max-h-40 overflow-y-auto pr-1">
                          {interactions.map((item: any, i: number) => (
                            <div
                              key={item.interaction_id || i}
                              className="p-2 rounded bg-slate-900 border border-slate-800/90 space-y-1"
                            >
                              <div className="flex items-center justify-between">
                                <span className="font-bold text-purple-300">
                                  {item.agent_name}: {item.task_objective}
                                </span>
                                <span className="text-[10px] font-mono text-slate-500">
                                  {item.recorded_at
                                    ? new Date(item.recorded_at).toLocaleTimeString()
                                    : ''}
                                </span>
                              </div>
                              {item.agent_response && (
                                <div className="text-[11px] text-slate-300 truncate">
                                  {item.agent_response}
                                </div>
                              )}
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* TAB 2: 1-CLICK ANTIGRAVITY TASK BRIEF & CONTEXT BUNDLER (ADR-032) */}
      {activeTab === 'TASK_BRIEF' && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
          {/* Left Builder Form */}
          <div className="lg:col-span-5 bg-slate-900/85 border border-slate-800 rounded-xl p-5 space-y-4 text-xs">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-bold text-white flex items-center gap-2">
                <Sparkles className="w-4 h-4 text-cyan-400" />
                Task Brief & Context Bundler (ADR-032)
              </h3>
              <span className="text-[10px] font-mono px-2 py-0.5 rounded bg-emerald-500/15 text-emerald-300">
                ADR-034 Secret-Safe
              </span>
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="block text-slate-400 mb-1">Target AI Coding Agent</label>
                <select
                  value={briefAgent}
                  onChange={(e) => setBriefAgent(e.target.value)}
                  className="w-full px-3 py-1.5 rounded-lg bg-slate-950 border border-slate-700 text-slate-100"
                >
                  <option value="Antigravity">Antigravity (Primary)</option>
                  <option value="Claude Code">Claude Code</option>
                  <option value="Cursor">Cursor Agent</option>
                </select>
              </div>
              <div>
                <label className="block text-slate-400 mb-1">Attach to Session</label>
                <select
                  value={briefSessionId}
                  onChange={(e) => setBriefSessionId(e.target.value)}
                  className="w-full px-3 py-1.5 rounded-lg bg-slate-950 border border-slate-700 text-slate-100"
                >
                  <option value="">None (Standalone Brief)</option>
                  {sessions.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.session_code} — {s.title}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <div>
              <label className="block text-slate-400 mb-1">Task Title</label>
              <input
                type="text"
                value={briefTitle}
                onChange={(e) => setBriefTitle(e.target.value)}
                className="w-full px-3 py-1.5 rounded-lg bg-slate-950 border border-slate-700 text-slate-100"
              />
            </div>

            <div>
              <label className="block text-slate-400 mb-1">Task Goal & Acceptance Criteria</label>
              <textarea
                rows={3}
                value={briefGoal}
                onChange={(e) => setBriefGoal(e.target.value)}
                className="w-full p-2.5 rounded-lg bg-slate-950 border border-slate-700 text-slate-100"
              />
            </div>

            <div>
              <label className="block text-slate-400 mb-1.5">
                Select Repositories to Bundle (`AGENTS.md` + `INDEX.md` + Git Status + Dependencies)
              </label>
              <div className="flex flex-wrap gap-1.5 max-h-44 overflow-y-auto p-2.5 rounded-lg bg-slate-950 border border-slate-800">
                {resources
                  .filter((r) => r.resource_type === 'REPOSITORY')
                  .map((r) => {
                    const active = selectedResIds.includes(r.id);
                    return (
                      <button
                        key={r.id}
                        type="button"
                        onClick={() => toggleResourceSelection(r.id)}
                        className={`px-2.5 py-1 rounded text-[11px] font-mono border transition ${
                          active
                            ? 'bg-cyan-500/20 text-cyan-200 border-cyan-500/50'
                            : 'bg-slate-900 text-slate-400 border-slate-800 hover:text-slate-200'
                        }`}
                      >
                        {r.canonical_name}
                      </button>
                    );
                  })}
              </div>
            </div>

            <button
              onClick={handleGenerateBrief}
              disabled={generatingBrief}
              className="w-full flex items-center justify-center gap-2 py-2.5 rounded-lg bg-cyan-600 hover:bg-cyan-500 text-white font-bold transition disabled:opacity-50"
            >
              <Sparkles className="w-4 h-4" />
              {generatingBrief
                ? 'Bundling AGENTS.md, Git Diff & Dependency Graph...'
                : '1-Click Generate Structured Task Brief'}
            </button>
          </div>

          {/* Right Markdown Preview */}
          <div className="lg:col-span-7 bg-slate-900/90 border border-slate-800 rounded-xl p-5 flex flex-col justify-between space-y-3">
            <div className="flex items-center justify-between border-b border-slate-800 pb-3">
              <div>
                <h4 className="text-sm font-bold text-white">
                  Generated Agent Task Brief Preview
                </h4>
                <p className="text-[11px] text-slate-400">
                  {briefOutput
                    ? `Indexed ${briefOutput.included_governance_files?.length || 0} governance files (${briefOutput.included_governance_files?.join(', ')})`
                    : 'Click "1-Click Generate Structured Task Brief" to bundle live context'}
                </p>
              </div>
              {briefOutput && (
                <button
                  onClick={() =>
                    copyText(briefOutput.brief_markdown, 'Structured Agent Task Brief')
                  }
                  className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-500/20 hover:bg-emerald-500/30 text-emerald-300 border border-emerald-500/40 text-xs font-semibold"
                >
                  <ClipboardCopy className="w-3.5 h-3.5" />
                  Copy Brief for {briefOutput.target_agent}
                </button>
              )}
            </div>

            <pre className="p-4 rounded-xl bg-slate-950 border border-slate-800 font-mono text-xs text-slate-200 overflow-y-auto max-h-[60vh] min-h-[380px] whitespace-pre-wrap leading-relaxed">
              {briefOutput?.brief_markdown ||
                '// Select one or more repositories on the left and click "1-Click Generate Structured Task Brief".\n// The bundler automatically reads AGENTS.md, docs/codebase/INDEX.md, git --no-optional-locks status,\n// cross-repo dependency graph edges, Laragon PHP 8.3.30 test commands, and recent ERROR logs.'}
            </pre>
          </div>
        </div>
      )}

      {/* TAB 3: KNOWLEDGE BASE & GOVERNANCE EXPLORER */}
      {activeTab === 'KNOWLEDGE' && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
          <div className="lg:col-span-4 bg-slate-900/85 border border-slate-800 rounded-xl p-3 space-y-3 max-h-[72vh] flex flex-col">
            <div className="space-y-2">
              <input
                type="text"
                value={docSearch}
                onChange={(e) => setDocSearch(e.target.value)}
                placeholder="Search 57 handbook, AGENTS.md, INDEX.md, ADR docs..."
                className="w-full px-3 py-1.5 rounded-lg bg-slate-950 border border-slate-700 text-xs text-slate-200"
              />
              <div className="flex flex-wrap gap-1">
                {['ALL', 'SYSTEM_HANDBOOK', 'REPO_GOVERNANCE', 'LOCAL_SANDBOX', 'COCKPIT_ARCHITECTURE'].map(
                  (cat) => (
                    <button
                      key={cat}
                      onClick={() => setDocCategoryFilter(cat)}
                      className={`px-2 py-0.5 rounded text-[10px] font-mono border ${
                        docCategoryFilter === cat
                          ? 'bg-cyan-500/20 text-cyan-300 border-cyan-500/40'
                          : 'bg-slate-950 text-slate-400 border-slate-800'
                      }`}
                    >
                      {cat}
                    </button>
                  )
                )}
              </div>
            </div>

            <div className="space-y-1.5 overflow-y-auto flex-1 pr-1">
              {filteredDocs.map((doc) => (
                <button
                  key={doc.doc_id}
                  onClick={() => handleOpenKnowledgeDoc(doc.doc_id)}
                  className={`w-full text-left p-2.5 rounded-lg border text-xs transition ${
                    selectedDocContent?.doc_id === doc.doc_id
                      ? 'bg-cyan-500/15 border-cyan-500/40 text-white'
                      : 'bg-slate-950/60 border-slate-800/80 text-slate-300 hover:bg-slate-800/40'
                  }`}
                >
                  <div className="font-semibold truncate">{doc.title}</div>
                  <div className="flex items-center justify-between text-[10px] font-mono text-slate-500 mt-1">
                    <span>{doc.category}</span>
                    <span>{doc.size_kb} KB</span>
                  </div>
                </button>
              ))}
            </div>
          </div>

          <div className="lg:col-span-8 bg-slate-900/90 border border-slate-800 rounded-xl p-5 space-y-3">
            {selectedDocContent ? (
              <>
                <div className="flex items-center justify-between border-b border-slate-800 pb-3">
                  <div>
                    <h4 className="text-sm font-bold text-white">{selectedDocContent.title}</h4>
                    <p className="text-[11px] font-mono text-slate-400">
                      {selectedDocContent.path} ({selectedDocContent.size_kb} KB)
                    </p>
                  </div>
                  <button
                    onClick={() => copyText(selectedDocContent.content, selectedDocContent.title)}
                    className="flex items-center gap-1 px-2.5 py-1 rounded bg-slate-800 hover:bg-slate-700 text-xs text-cyan-300"
                  >
                    <ClipboardCopy className="w-3.5 h-3.5" />
                    Copy Doc
                  </button>
                </div>
                <pre className="p-4 rounded-xl bg-slate-950 border border-slate-800 font-mono text-xs text-slate-200 max-h-[60vh] overflow-y-auto whitespace-pre-wrap leading-relaxed">
                  {selectedDocContent.content}
                </pre>
              </>
            ) : (
              <div className="text-xs text-slate-500 py-24 text-center">
                Select any document on the left (`system-handbook`, `AGENTS.md`, `docs/codebase/INDEX.md`, or Cockpit `ADR_Reconciliation`) to inspect its contents.
              </div>
            )}
          </div>
        </div>
      )}

      {/* TAB 4: MODEL CONTEXT PROTOCOL (MCP) SERVER BRIDGE (ADR-033) */}
      {activeTab === 'MCP_BRIDGE' && mcpManifest && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
          {/* Left: MCP Server Configuration & Tool Catalog */}
          <div className="bg-slate-900/85 border border-slate-800 rounded-xl p-5 space-y-4 text-xs">
            <div className="flex items-center justify-between">
              <div>
                <h3 className="text-sm font-bold text-white">
                  Read-Only MCP Server Bridge (`engineering-cockpit-mcp`)
                </h3>
                <p className="text-[11px] text-slate-400">
                  Protocol {mcpManifest.protocolVersion} · {mcpManifest.stats?.registered_resources}{' '}
                  Resources · {mcpManifest.stats?.knowledge_docs_indexed} Knowledge Docs
                </p>
              </div>
              <button
                onClick={() =>
                  copyText(
                    JSON.stringify(mcpManifest.client_config_snippet, null, 2),
                    'MCP Client Config'
                  )
                }
                className="flex items-center gap-1 px-2.5 py-1 rounded bg-cyan-500/20 text-cyan-300 border border-cyan-500/30 font-semibold"
              >
                <ClipboardCopy className="w-3.5 h-3.5" />
                Copy MCP Config
              </button>
            </div>

            <div>
              <div className="text-[11px] font-semibold text-slate-400 mb-1">
                Stdio JSON-RPC 2.0 Connection Snippet (`app.mcp_server`):
              </div>
              <pre className="p-3 rounded-lg bg-slate-950 border border-slate-800 font-mono text-[11px] text-cyan-300 overflow-x-auto">
                {JSON.stringify(mcpManifest.client_config_snippet, null, 2)}
              </pre>
            </div>

            <div className="space-y-2">
              <div className="text-[11px] font-semibold text-slate-300">
                Exposed Read-Only MCP Tools ({mcpManifest.tools?.length || 0}):
              </div>
              {(mcpManifest.tools || []).map((t: any) => (
                <div
                  key={t.name}
                  className="p-2.5 rounded-lg bg-slate-950 border border-slate-800 space-y-1"
                >
                  <div className="font-mono font-bold text-purple-300">{t.name}</div>
                  <div className="text-[11px] text-slate-400">{t.description}</div>
                </div>
              ))}
            </div>
          </div>

          {/* Right: Interactive MCP Tool Call Playground */}
          <div className="bg-slate-900/85 border border-slate-800 rounded-xl p-5 space-y-4 text-xs">
            <h3 className="text-sm font-bold text-white">
              Interactive MCP Tool Playground (Live Bridge Verification)
            </h3>
            <div>
              <label className="block text-slate-400 mb-1">Select MCP Tool</label>
              <select
                value={mcpToolName}
                onChange={(e) => {
                  const val = e.target.value;
                  setMcpToolName(val);
                  if (val === 'cockpit_get_ecosystem_overview') setMcpToolArgs('{}');
                  else if (val === 'cockpit_inspect_repository')
                    setMcpToolArgs(JSON.stringify({ repo_name: 'backend-wms-daily' }, null, 2));
                  else if (val === 'cockpit_analyze_impact_graph')
                    setMcpToolArgs(
                      JSON.stringify({ canonical_name: 'backend-wms-daily' }, null, 2)
                    );
                  else if (val === 'cockpit_get_test_and_sql_status')
                    setMcpToolArgs(JSON.stringify({ repo_name: 'backend-wms-daily' }, null, 2));
                  else if (val === 'cockpit_read_knowledge_doc')
                    setMcpToolArgs(
                      JSON.stringify({ doc_id: 'handbook:00-START-HERE.md' }, null, 2)
                    );
                }}
                className="w-full px-3 py-1.5 rounded-lg bg-slate-950 border border-slate-700 font-mono text-slate-100"
              >
                {(mcpManifest.tools || []).map((t: any) => (
                  <option key={t.name} value={t.name}>
                    {t.name}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="block text-slate-400 mb-1">Tool Arguments (JSON)</label>
              <textarea
                rows={4}
                value={mcpToolArgs}
                onChange={(e) => setMcpToolArgs(e.target.value)}
                className="w-full p-2.5 rounded-lg bg-slate-950 border border-slate-700 font-mono text-slate-200"
              />
            </div>

            <button
              onClick={handleCallMcpTool}
              className="w-full py-2 rounded-lg bg-purple-600 hover:bg-purple-500 text-white font-bold transition"
            >
              Execute MCP Tool Call
            </button>

            {mcpToolResult && (
              <pre className="p-3.5 rounded-lg bg-slate-950 border border-slate-800 font-mono text-[11px] text-emerald-300 max-h-80 overflow-y-auto whitespace-pre-wrap">
                {JSON.stringify(mcpToolResult, null, 2)}
              </pre>
            )}
          </div>
        </div>
      )}

      {/* Modal 1: Record Agent Implementation Report */}
      {interactionSessionId && (
        <div className="fixed inset-0 z-50 bg-black/70 flex items-center justify-center p-4">
          <div className="bg-slate-900 border border-slate-700 rounded-xl max-w-lg w-full p-5 space-y-4 text-xs shadow-2xl">
            <div className="flex items-center justify-between border-b border-slate-800 pb-2.5">
              <h4 className="text-sm font-bold text-white">
                Record AI Agent Implementation Report (ADR-032)
              </h4>
              <button
                onClick={() => setInteractionSessionId(null)}
                className="text-slate-400 hover:text-white"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <div>
              <label className="block text-slate-400 mb-1">AI Agent Name</label>
              <input
                type="text"
                value={interactionAgent}
                onChange={(e) => setInteractionAgent(e.target.value)}
                className="w-full px-3 py-1.5 rounded bg-slate-950 border border-slate-700 text-slate-100"
              />
            </div>
            <div>
              <label className="block text-slate-400 mb-1">Task Objective</label>
              <input
                type="text"
                value={interactionObjective}
                onChange={(e) => setInteractionObjective(e.target.value)}
                className="w-full px-3 py-1.5 rounded bg-slate-950 border border-slate-700 text-slate-100"
              />
            </div>
            <div>
              <label className="block text-slate-400 mb-1">Files Modified (comma-separated)</label>
              <input
                type="text"
                value={interactionFiles}
                onChange={(e) => setInteractionFiles(e.target.value)}
                className="w-full px-3 py-1.5 rounded bg-slate-950 border border-slate-700 font-mono text-slate-100"
              />
            </div>
            <div>
              <label className="block text-slate-400 mb-1">
                Validation & Implementation Summary
              </label>
              <textarea
                rows={3}
                value={interactionResponse}
                onChange={(e) => setInteractionResponse(e.target.value)}
                className="w-full p-2.5 rounded bg-slate-950 border border-slate-700 text-slate-100"
              />
            </div>
            <div className="flex justify-end gap-2">
              <button
                onClick={() => setInteractionSessionId(null)}
                className="px-3 py-1.5 rounded bg-slate-800 text-slate-300"
              >
                Cancel
              </button>
              <button
                onClick={handleSaveInteraction}
                className="px-4 py-1.5 rounded bg-emerald-600 hover:bg-emerald-500 text-white font-semibold"
              >
                Save Implementation Report
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Modal 2: Exported Session Handoff Document Preview */}
      {handoffResult && (
        <div className="fixed inset-0 z-50 bg-black/70 flex items-center justify-center p-4">
          <div className="bg-slate-900 border border-slate-700 rounded-xl max-w-3xl w-full p-5 space-y-4 shadow-2xl">
            <div className="flex items-center justify-between border-b border-slate-800 pb-3">
              <div>
                <h4 className="text-sm font-bold text-white">
                  Exported Session Handoff Walkthrough — {handoffResult.session_code}
                </h4>
                <p className="text-[11px] font-mono text-emerald-300 mt-0.5">
                  Saved to Disk: {handoffResult.exported_path}
                </p>
              </div>
              <div className="flex items-center gap-2">
                <button
                  onClick={() =>
                    copyText(handoffResult.handoff_markdown, 'Session Handoff Document')
                  }
                  className="flex items-center gap-1 px-3 py-1 rounded bg-purple-600 text-white text-xs font-semibold"
                >
                  <ClipboardCopy className="w-3.5 h-3.5" />
                  Copy Markdown
                </button>
                <button
                  onClick={() => setHandoffResult(null)}
                  className="text-slate-400 hover:text-white"
                >
                  <X className="w-4 h-4" />
                </button>
              </div>
            </div>
            <pre className="p-4 rounded-xl bg-slate-950 border border-slate-800 font-mono text-xs text-slate-200 max-h-[60vh] overflow-y-auto whitespace-pre-wrap">
              {handoffResult.handoff_markdown}
            </pre>
          </div>
        </div>
      )}
    </div>
  );
};

