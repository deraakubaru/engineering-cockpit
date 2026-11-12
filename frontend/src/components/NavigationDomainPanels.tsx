import React, { useCallback, useEffect, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  Archive,
  ArrowRight,
  Bot,
  CheckCircle2,
  Cpu,
  Edit3,
  Eye,
  FolderGit2,
  Globe,
  HeartPulse,
  Lock,
  MessageSquarePlus,
  Network,
  Plus,
  RefreshCw,
  Settings,
  ShieldCheck,
  Stethoscope,
  Terminal,
  Trash2,
  Users,
  Wrench,
  X,
} from 'lucide-react';
import { apiDelete, apiGet, apiPatch, apiPost } from '../lib/api';
import { LiveLogViewer } from './LiveLogViewer';
import { ObservabilityBackupPanel } from './ObservabilityBackupPanel';
import { AgentSessionHub } from './AgentSessionHub';
import { RiskConfirmRequest } from './RiskConfirmationModal';

export const WorkspacesDomainPanel: React.FC<{
  selectedWorkspaceId: string | null;
  candidateCount: number;
  onSelectWorkspace: (workspaceId: string | null) => void;
  onOpenRegistry: () => void;
  onRescanWorkspace: (workspaceId?: string) => Promise<void>;
  onWorkspaceMutated: () => Promise<void>;
  onRequestConfirm: (req: RiskConfirmRequest) => void;
  showToast: (text: string, kind?: 'info' | 'warn' | 'error') => void;
}> = ({
  selectedWorkspaceId,
  candidateCount,
  onSelectWorkspace,
  onOpenRegistry,
  onRescanWorkspace,
  onWorkspaceMutated,
  onRequestConfirm,
  showToast,
}) => {
  const [workspaces, setWorkspaces] = useState<any[]>([]);
  const [loading, setLoading] = useState<boolean>(false);

  // Create form state
  const [showCreateForm, setShowCreateForm] = useState<boolean>(false);
  const [newName, setNewName] = useState<string>('');
  const [newSlug, setNewSlug] = useState<string>('');
  const [newDesc, setNewDesc] = useState<string>('');
  const [newRoots, setNewRoots] = useState<string>('C:\\laragon\\www');
  const [newAutoRegister, setNewAutoRegister] = useState<boolean>(false);

  // Edit form state
  const [editingWsId, setEditingWsId] = useState<string | null>(null);
  const [editName, setEditName] = useState<string>('');
  const [editDesc, setEditDesc] = useState<string>('');
  const [editRoots, setEditRoots] = useState<string>('');

  // Membership editor state (ADR-008 & ADR-009)
  const [memberWsId, setMemberWsId] = useState<string | null>(null);
  const [memberData, setMemberData] = useState<{ members: any[]; available_resources: any[] } | null>(null);
  const [selectedAddResId, setSelectedAddResId] = useState<string>('');
  const [selectedAddType, setSelectedAddType] = useState<'PRIMARY' | 'SHARED'>('PRIMARY');
  const [memberBusy, setMemberBusy] = useState<boolean>(false);

  const loadWorkspaces = useCallback(async () => {
    setLoading(true);
    try {
      const list = await apiGet<any[]>('/workspaces');
      setWorkspaces(list || []);
    } catch (err: any) {
      showToast(`Failed to load workspaces: ${err.message}`, 'error');
    } finally {
      setLoading(false);
    }
  }, [showToast]);

  useEffect(() => {
    loadWorkspaces();
  }, [loadWorkspaces]);

  const loadMembers = async (wsId: string) => {
    setMemberBusy(true);
    try {
      const res = await apiGet<{ workspace_id: string; members: any[]; available_resources: any[] }>(
        `/workspaces/${wsId}/resources`
      );
      setMemberWsId(wsId);
      setMemberData({ members: res.members || [], available_resources: res.available_resources || [] });
      if (res.available_resources && res.available_resources.length > 0) {
        setSelectedAddResId(res.available_resources[0].id);
      } else {
        setSelectedAddResId('');
      }
    } catch (err: any) {
      showToast(`Failed to load workspace members: ${err.message}`, 'error');
    } finally {
      setMemberBusy(false);
    }
  };

  const handleCreateSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const slug = (newSlug || newName).trim().toLowerCase().replace(/[^a-z0-9-]+/g, '-').replace(/^-|-$/g, '');
    if (!newName.trim() || !slug) {
      showToast('Workspace name and valid slug are required.', 'warn');
      return;
    }
    try {
      const rootPaths = newRoots
        .split(/[\n,]+/)
        .map((s) => s.trim())
        .filter(Boolean);
      const res = await apiPost<any>('/workspaces', {
        name: newName.trim(),
        slug,
        description: newDesc.trim(),
        root_paths: rootPaths,
        auto_register: newAutoRegister,
      });
      showToast(`Created workspace '${res.workspace?.name || slug}'.`, 'info');
      setShowCreateForm(false);
      setNewName('');
      setNewSlug('');
      setNewDesc('');
      await Promise.all([loadWorkspaces(), onWorkspaceMutated()]);
    } catch (err: any) {
      showToast(`Create workspace failed: ${err.message}`, 'error');
    }
  };

  const startEditWorkspace = (ws: any) => {
    setEditingWsId(ws.id);
    setEditName(ws.name || '');
    setEditDesc(ws.description || '');
    setEditRoots((ws.root_paths || []).join('\n'));
  };

  const handleSaveEdit = async (wsId: string) => {
    try {
      const rootPaths = editRoots
        .split(/[\n,]+/)
        .map((s) => s.trim())
        .filter(Boolean);
      await apiPatch<any>(`/workspaces/${wsId}`, {
        name: editName.trim(),
        description: editDesc.trim(),
        root_paths: rootPaths,
      });
      showToast('Updated workspace settings.', 'info');
      setEditingWsId(null);
      await Promise.all([loadWorkspaces(), onWorkspaceMutated()]);
    } catch (err: any) {
      showToast(`Update workspace failed: ${err.message}`, 'error');
    }
  };

  const handleArchiveToggle = (ws: any) => {
    if (ws.lifecycle_status === 'ARCHIVED') {
      void (async () => {
        try {
          await apiPatch<any>(`/workspaces/${ws.id}`, { lifecycle_status: 'ACTIVE' });
          showToast(`Restored workspace '${ws.name}' to ACTIVE.`, 'info');
          await Promise.all([loadWorkspaces(), onWorkspaceMutated()]);
        } catch (err: any) {
          showToast(err.message, 'error');
        }
      })();
      return;
    }

    onRequestConfirm({
      title: 'Archive Workspace (Non-Destructive)',
      actionName: 'workspace.archive',
      riskLevel: 'CONFIRMED',
      targetLabel: `${ws.name} (${ws.slug})`,
      description:
        'Archiving marks this workspace ARCHIVED without deleting repositories, resource identities, or audit history (ADR-007).',
      confirmLabel: 'Archive Workspace',
      onConfirm: async () => {
        try {
          await apiPatch<any>(`/workspaces/${ws.id}`, {
            lifecycle_status: 'ARCHIVED',
            confirmed: true,
          });
          if (selectedWorkspaceId === ws.id) {
            onSelectWorkspace(null);
          }
          showToast(`Archived workspace '${ws.name}'.`, 'info');
          await Promise.all([loadWorkspaces(), onWorkspaceMutated()]);
        } catch (err: any) {
          showToast(err.message || `Failed to archive workspace '${ws.name}'.`, 'error');
          throw err;
        }
      },
    });
  };

  const handleAssignMember = async (wsId: string, resourceId: string, associationType: 'PRIMARY' | 'SHARED') => {
    if (!resourceId) return;
    setMemberBusy(true);
    try {
      await apiPost<any>(`/workspaces/${wsId}/resources`, {
        resource_id: resourceId,
        association_type: associationType,
      });
      showToast(`Assigned resource as ${associationType}.`, 'info');
      await Promise.all([loadMembers(wsId), loadWorkspaces(), onWorkspaceMutated()]);
    } catch (err: any) {
      showToast(`Assignment failed: ${err.message}`, 'error');
    } finally {
      setMemberBusy(false);
    }
  };

  const handleRemoveMember = async (wsId: string, resourceId: string) => {
    setMemberBusy(true);
    try {
      await apiDelete<any>(`/workspaces/${wsId}/resources/${resourceId}`);
      showToast('Unlinked resource from workspace (Global identity preserved).', 'info');
      await Promise.all([loadMembers(wsId), loadWorkspaces(), onWorkspaceMutated()]);
    } catch (err: any) {
      showToast(`Remove failed: ${err.message}`, 'error');
    } finally {
      setMemberBusy(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-bold text-slate-100">
            Projects & Workspaces (ADR-002 .. ADR-009)
          </h1>
          <p className="text-xs text-slate-400 mt-1">
            Create, edit, archive workspaces, manage PRIMARY/SHARED resource memberships, and switch active boundaries.
          </p>
        </div>

        <div className="flex items-center gap-2 flex-wrap">
          <button
            onClick={() => setShowCreateForm((v) => !v)}
            className="px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-semibold inline-flex items-center gap-1.5"
          >
            <Plus className="w-3.5 h-3.5" />
            New Workspace
          </button>
          <button
            onClick={() => onSelectWorkspace(null)}
            className={`px-3 py-1.5 rounded-lg text-xs font-medium border transition ${
              selectedWorkspaceId === null
                ? 'bg-blue-600/20 text-blue-300 border-blue-500/40'
                : 'bg-slate-900 text-slate-300 border-slate-700 hover:bg-slate-800'
            }`}
          >
            <Globe className="w-3.5 h-3.5 inline mr-1.5" />
            Global Context
          </button>
          <button
            onClick={loadWorkspaces}
            disabled={loading}
            className="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 text-xs inline-flex items-center gap-1.5"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
            Refresh
          </button>
        </div>
      </div>

      {candidateCount > 0 && (
        <div className="p-3.5 rounded-xl bg-purple-950/30 border border-purple-500/30 text-xs text-purple-200 flex items-center justify-between gap-3 flex-wrap">
          <span>
            <strong>ADR-016 Candidate Queue:</strong> {candidateCount} discovered candidate resource(s) pending review in Global Resource Registry.
          </span>
          <button
            onClick={onOpenRegistry}
            className="px-2.5 py-1 rounded bg-purple-600 hover:bg-purple-500 text-white font-semibold shrink-0"
          >
            Review Candidates →
          </button>
        </div>
      )}

      {/* Create Workspace Form (ADR-005 & ADR-016) */}
      {showCreateForm && (
        <form
          onSubmit={handleCreateSubmit}
          className="p-5 rounded-xl bg-slate-900/90 border border-emerald-500/40 space-y-3 text-xs"
        >
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-bold text-white">Register New Engineering Workspace (ADR-005)</h2>
            <button type="button" onClick={() => setShowCreateForm(false)} className="text-slate-400 hover:text-white">
              <X className="w-4 h-4" />
            </button>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            <div>
              <label className="block text-slate-400 mb-1">Workspace Name</label>
              <input
                type="text"
                required
                value={newName}
                onChange={(e) => setNewName(e.target.value)}
                placeholder="e.g. WMS Sandbox Slice"
                className="w-full px-3 py-1.5 rounded-lg bg-slate-950 border border-slate-700 text-slate-100"
              />
            </div>
            <div>
              <label className="block text-slate-400 mb-1">Slug (unique identifier)</label>
              <input
                type="text"
                value={newSlug}
                onChange={(e) => setNewSlug(e.target.value)}
                placeholder="auto-generated if empty"
                className="w-full px-3 py-1.5 rounded-lg bg-slate-950 border border-slate-700 font-mono text-slate-100"
              />
            </div>
          </div>
          <div>
            <label className="block text-slate-400 mb-1">Description</label>
            <input
              type="text"
              value={newDesc}
              onChange={(e) => setNewDesc(e.target.value)}
              placeholder="Purpose and engineering scope of this workspace..."
              className="w-full px-3 py-1.5 rounded-lg bg-slate-950 border border-slate-700 text-slate-100"
            />
          </div>
          <div>
            <label className="block text-slate-400 mb-1">Root Paths (comma or newline separated)</label>
            <textarea
              rows={2}
              value={newRoots}
              onChange={(e) => setNewRoots(e.target.value)}
              className="w-full px-3 py-1.5 rounded-lg bg-slate-950 border border-slate-700 font-mono text-slate-100"
            />
          </div>
          <div className="flex items-center justify-between pt-1 flex-wrap gap-3">
            <label className="inline-flex items-center gap-2 text-slate-300 cursor-pointer">
              <input
                type="checkbox"
                checked={newAutoRegister}
                onChange={(e) => setNewAutoRegister(e.target.checked)}
              />
              Auto-register scanned resources immediately (unchecked = stage as CANDIDATE per ADR-016)
            </label>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => setShowCreateForm(false)}
                className="px-3 py-1.5 rounded-lg bg-slate-800 text-slate-300"
              >
                Cancel
              </button>
              <button
                type="submit"
                className="px-3.5 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white font-semibold"
              >
                Create & Scan Workspace
              </button>
            </div>
          </div>
        </form>
      )}

      {/* Workspace Cards */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        {workspaces.map((ws) => {
          const isActive = selectedWorkspaceId === ws.id;
          const isEditing = editingWsId === ws.id;
          const isArchived = ws.lifecycle_status === 'ARCHIVED';
          return (
            <div
              key={ws.id}
              className={`p-5 rounded-xl border space-y-4 transition ${
                isArchived
                  ? 'bg-slate-900/40 border-slate-800/60 opacity-75'
                  : isActive
                  ? 'bg-blue-950/20 border-blue-500/40'
                  : 'bg-slate-900/70 border-slate-800'
              }`}
            >
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <div className="flex items-center gap-2 flex-wrap">
                    <h2 className="text-base font-bold text-slate-100">{ws.name}</h2>
                    <span
                      className={`px-2 py-0.5 rounded text-[10px] font-mono border ${
                        isArchived
                          ? 'bg-slate-800 text-slate-400 border-slate-700'
                          : 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30'
                      }`}
                    >
                      {ws.lifecycle_status}
                    </span>
                    {isActive && (
                      <span className="px-2 py-0.5 rounded bg-blue-500/20 text-blue-300 border border-blue-500/40 text-[10px] font-semibold">
                        ACTIVE CONTEXT
                      </span>
                    )}
                    {ws.candidate_count > 0 && (
                      <span className="px-2 py-0.5 rounded bg-purple-500/20 text-purple-300 text-[10px] font-mono">
                        {ws.candidate_count} CANDIDATE
                      </span>
                    )}
                  </div>
                  <div className="text-[11px] font-mono text-slate-400 mt-0.5">slug: {ws.slug}</div>
                </div>
                <div className="text-right shrink-0">
                  <div className="text-xl font-bold text-slate-100">{ws.resource_count ?? 0}</div>
                  <div className="text-[10px] text-slate-400">resources</div>
                </div>
              </div>

              {isEditing ? (
                <div className="p-3 rounded-lg bg-slate-950 border border-blue-500/30 space-y-2.5 text-xs">
                  <input
                    type="text"
                    value={editName}
                    onChange={(e) => setEditName(e.target.value)}
                    placeholder="Workspace Name"
                    className="w-full px-2.5 py-1 rounded bg-slate-900 border border-slate-700 text-slate-100"
                  />
                  <input
                    type="text"
                    value={editDesc}
                    onChange={(e) => setEditDesc(e.target.value)}
                    placeholder="Description"
                    className="w-full px-2.5 py-1 rounded bg-slate-900 border border-slate-700 text-slate-100"
                  />
                  <textarea
                    rows={2}
                    value={editRoots}
                    onChange={(e) => setEditRoots(e.target.value)}
                    className="w-full px-2.5 py-1 rounded bg-slate-900 border border-slate-700 font-mono text-slate-100"
                  />
                  <div className="flex justify-end gap-2">
                    <button
                      onClick={() => setEditingWsId(null)}
                      className="px-2.5 py-1 rounded bg-slate-800 text-slate-300"
                    >
                      Cancel
                    </button>
                    <button
                      onClick={() => handleSaveEdit(ws.id)}
                      className="px-3 py-1 rounded bg-blue-600 hover:bg-blue-500 text-white font-semibold"
                    >
                      Save Changes
                    </button>
                  </div>
                </div>
              ) : (
                <>
                  <p className="text-xs text-slate-300 leading-relaxed">{ws.description || 'No description provided.'}</p>
                  <div className="space-y-1 text-xs">
                    <div className="text-[11px] uppercase tracking-wider text-slate-500 font-semibold">
                      Monitored Root Paths
                    </div>
                    {(ws.root_paths || []).length === 0 ? (
                      <div className="text-slate-500 text-[11px]">No filesystem root paths bound (Virtual/Shared workspace).</div>
                    ) : (
                      (ws.root_paths || []).map((rp: string) => (
                        <div key={rp} className="p-2 rounded bg-slate-950 border border-slate-800 font-mono text-[11px] text-slate-300 break-all">
                          {rp}
                        </div>
                      ))
                    )}
                  </div>
                </>
              )}

              <div className="flex flex-wrap items-center gap-2 pt-2 border-t border-slate-800">
                <button
                  onClick={() => onSelectWorkspace(isActive ? null : ws.id)}
                  className={`px-3 py-1.5 rounded-lg text-xs font-medium ${
                    isActive
                      ? 'bg-slate-800 hover:bg-slate-700 text-slate-200'
                      : 'bg-blue-600 hover:bg-blue-500 text-white'
                  }`}
                >
                  {isActive ? 'Switch Back to Global' : 'Activate Context'}
                </button>
                <button
                  onClick={() => loadMembers(ws.id)}
                  className="px-2.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-purple-300 text-xs inline-flex items-center gap-1"
                >
                  <Users className="w-3.5 h-3.5" />
                  Members
                </button>
                <button
                  onClick={() => onRescanWorkspace(ws.id)}
                  className="px-2.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 text-xs inline-flex items-center gap-1"
                >
                  <RefreshCw className="w-3.5 h-3.5" />
                  Rescan
                </button>
                <button
                  onClick={() => startEditWorkspace(ws)}
                  className="px-2.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 text-xs inline-flex items-center gap-1"
                >
                  <Edit3 className="w-3.5 h-3.5" />
                  Edit
                </button>
                <button
                  onClick={() => handleArchiveToggle(ws)}
                  className="px-2.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-amber-300 text-xs inline-flex items-center gap-1"
                >
                  <Archive className="w-3.5 h-3.5" />
                  {isArchived ? 'Restore' : 'Archive'}
                </button>
                <button
                  onClick={() => {
                    onSelectWorkspace(ws.id);
                    onOpenRegistry();
                  }}
                  className="px-2.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-cyan-300 text-xs inline-flex items-center gap-1 ml-auto"
                >
                  Registry <ArrowRight className="w-3 h-3" />
                </button>
              </div>
            </div>
          );
        })}
      </div>

      {/* Membership Editor Modal / Panel (ADR-008 & ADR-009) */}
      {memberWsId && memberData && (
        <div className="p-5 rounded-xl bg-slate-900 border border-purple-500/40 space-y-4 text-xs">
          <div className="flex items-center justify-between border-b border-slate-800 pb-3">
            <div>
              <h3 className="text-sm font-bold text-white flex items-center gap-2">
                <Users className="w-4 h-4 text-purple-400" />
                Workspace Resource Membership (PRIMARY / SHARED · ADR-008 & ADR-009)
              </h3>
              <p className="text-[11px] text-slate-400 mt-0.5">
                Target: {workspaces.find((w) => w.id === memberWsId)?.name || memberWsId} ({memberData.members.length} linked resources)
              </p>
            </div>
            <button onClick={() => setMemberWsId(null)} className="text-slate-400 hover:text-white">
              <X className="w-4 h-4" />
            </button>
          </div>

          {memberData.available_resources.length > 0 && (
            <div className="flex flex-wrap items-center gap-2 p-3 rounded-lg bg-slate-950 border border-slate-800">
              <select
                value={selectedAddResId}
                onChange={(e) => setSelectedAddResId(e.target.value)}
                className="flex-1 min-w-[220px] px-2.5 py-1.5 rounded bg-slate-900 border border-slate-700 text-slate-100"
              >
                {memberData.available_resources.map((ar) => (
                  <option key={ar.id} value={ar.id}>
                    [{ar.resource_type}] {ar.canonical_name} ({ar.registry_status})
                  </option>
                ))}
              </select>
              <select
                value={selectedAddType}
                onChange={(e) => setSelectedAddType(e.target.value as 'PRIMARY' | 'SHARED')}
                className="px-2.5 py-1.5 rounded bg-slate-900 border border-slate-700 text-slate-100"
              >
                <option value="PRIMARY">PRIMARY</option>
                <option value="SHARED">SHARED</option>
              </select>
              <button
                disabled={memberBusy || !selectedAddResId}
                onClick={() => handleAssignMember(memberWsId, selectedAddResId, selectedAddType)}
                className="px-3 py-1.5 rounded bg-purple-600 hover:bg-purple-500 text-white font-semibold"
              >
                Assign Resource
              </button>
            </div>
          )}

          <div className="max-h-72 overflow-y-auto divide-y divide-slate-800/80 border border-slate-800 rounded-lg bg-slate-950/70">
            {memberData.members.length === 0 ? (
              <div className="p-3 text-slate-500">No resources currently associated with this workspace.</div>
            ) : (
              memberData.members.map((m) => (
                <div key={m.id} className="p-2.5 flex items-center justify-between gap-3">
                  <div className="flex items-center gap-2 min-w-0">
                    <span className="px-1.5 py-0.5 rounded bg-slate-800 text-blue-300 font-mono text-[10px]">
                      {m.resource_type}
                    </span>
                    <span className="font-semibold text-slate-100 truncate">{m.canonical_name}</span>
                    <span className="text-[10px] font-mono text-slate-500">{m.health_status}</span>
                  </div>
                  <div className="flex items-center gap-2 shrink-0">
                    <select
                      disabled={memberBusy}
                      value={m.association_type}
                      onChange={(e) =>
                        handleAssignMember(memberWsId, m.id, e.target.value as 'PRIMARY' | 'SHARED')
                      }
                      className="px-2 py-1 rounded bg-slate-900 border border-slate-700 text-[11px] font-mono text-slate-200"
                    >
                      <option value="PRIMARY">PRIMARY</option>
                      <option value="SHARED">SHARED</option>
                    </select>
                    <button
                      disabled={memberBusy}
                      onClick={() => handleRemoveMember(memberWsId, m.id)}
                      className="p-1 rounded bg-slate-800 hover:bg-rose-500/20 text-slate-400 hover:text-rose-300"
                      title="Unlink from workspace"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                </div>
              ))
            )}
          </div>
        </div>
      )}
    </div>
  );
};

export const SystemObservabilityPanel: React.FC<{
  alerts: any[];
  selectedWorkspaceId?: string | null;
  onRefresh: () => Promise<void>;
  onOpenDetail: (resourceId: string) => void;
  onInspectLogsForResource?: (sourceHint: string, levelHint?: string) => void;
  showToast: (text: string, kind?: 'info' | 'warn' | 'error') => void;
}> = ({
  alerts,
  selectedWorkspaceId,
  onRefresh,
  onOpenDetail,
  onInspectLogsForResource,
  showToast,
}) => {
  const [subTab, setSubTab] = useState<'INBOX' | 'TELEMETRY'>('INBOX');
  const [snapshots, setSnapshots] = useState<any[]>([]);
  const [reconciling, setReconciling] = useState<boolean>(false);

  // ADR-052 Foundation Investigation Workbench State
  const [investigation, setInvestigation] = useState<any | null>(null);
  const [invLoading, setInvLoading] = useState<boolean>(false);
  const [noteInput, setNoteInput] = useState<string>('');
  const [noteBusy, setNoteBusy] = useState<boolean>(false);

  const loadSnapshots = useCallback(async () => {
    try {
      const list = await apiGet<any[]>('/monitoring/snapshots?limit=25');
      setSnapshots(list || []);
    } catch (err: any) {
      showToast(`Failed to load monitoring snapshots: ${err.message}`, 'error');
    }
  }, [showToast]);

  useEffect(() => {
    if (subTab === 'TELEMETRY') {
      loadSnapshots();
    }
  }, [subTab, loadSnapshots]);

  const openInvestigation = async (alertId: string) => {
    setInvLoading(true);
    try {
      const wsQuery = selectedWorkspaceId
        ? `?workspace_id=${encodeURIComponent(selectedWorkspaceId)}`
        : '';
      const data = await apiGet<any>(`/alerts/${alertId}/investigation${wsQuery}`);
      setInvestigation(data);
    } catch (err: any) {
      showToast(`Failed to load alert investigation: ${err.message}`, 'error');
    } finally {
      setInvLoading(false);
    }
  };

  const handleSaveNote = async (alertId: string) => {
    if (!noteInput.trim()) {
      showToast('Enter an investigation note first.', 'warn');
      return;
    }
    setNoteBusy(true);
    try {
      await apiPost<any>(`/alerts/${alertId}/notes`, { note: noteInput.trim() });
      setNoteInput('');
      showToast('Saved investigation note to HistoricalEvent timeline.', 'info');
      await Promise.all([openInvestigation(alertId), onRefresh()]);
    } catch (err: any) {
      showToast(err.message, 'error');
    } finally {
      setNoteBusy(false);
    }
  };

  const handleTransitionWithNote = async (alertId: string, nextStatus: 'ACKNOWLEDGED' | 'RESOLVED') => {
    setNoteBusy(true);
    try {
      await apiPatch(`/alerts/${alertId}`, {
        lifecycle_status: nextStatus,
        note: noteInput.trim() || null,
      });
      setNoteInput('');
      showToast(`Alert marked ${nextStatus}.`, 'info');
      await onRefresh();
      if (investigation?.alert?.id === alertId) {
        await openInvestigation(alertId);
      }
    } catch (err: any) {
      showToast(err.message, 'error');
    } finally {
      setNoteBusy(false);
    }
  };

  const handleManualReconcile = async () => {
    setReconciling(true);
    try {
      await apiPost<any>('/monitoring/reconcile?include_git=true', {});
      showToast('Completed manual monitoring & Git reconciliation cycle.', 'info');
      await Promise.all([loadSnapshots(), onRefresh()]);
    } catch (err: any) {
      showToast(`Reconcile failed: ${err.message}`, 'error');
    } finally {
      setReconciling(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-bold text-slate-100">
            System Observability (ADR-017 .. ADR-020 · ADR-052 Foundation)
          </h1>
          <p className="text-xs text-slate-400 mt-1">
            Centralized Alert Inbox with inline local investigation & resolution notes, plus rolling Telemetry Snapshots.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <button
            onClick={() => setSubTab('INBOX')}
            className={`px-3 py-1.5 rounded-lg text-xs font-semibold border transition ${
              subTab === 'INBOX'
                ? 'bg-amber-500/20 text-amber-300 border-amber-500/40'
                : 'bg-slate-900 text-slate-400 border-slate-800 hover:text-slate-200'
            }`}
          >
            <AlertTriangle className="w-3.5 h-3.5 inline mr-1.5" />
            Alert Inbox ({alerts.filter((a) => a.lifecycle_status === 'OPEN').length} Open)
          </button>
          <button
            onClick={() => setSubTab('TELEMETRY')}
            className={`px-3 py-1.5 rounded-lg text-xs font-semibold border transition ${
              subTab === 'TELEMETRY'
                ? 'bg-blue-600/20 text-blue-300 border-blue-500/40'
                : 'bg-slate-900 text-slate-400 border-slate-800 hover:text-slate-200'
            }`}
          >
            <Activity className="w-3.5 h-3.5 inline mr-1.5" />
            Telemetry & Snapshots
          </button>
        </div>
      </div>

      {subTab === 'INBOX' && (
        <div className="space-y-4">
          {/* Inline Investigation Workbench (ADR-052 Foundation + ADR-019) */}
          {(invLoading || investigation) && (
            <div className="p-5 rounded-xl bg-slate-900 border border-cyan-500/40 space-y-4 text-xs">
              <div className="flex items-start justify-between gap-3 border-b border-slate-800 pb-3">
                <div>
                  <div className="flex items-center gap-2">
                    <Stethoscope className="w-4 h-4 text-cyan-400" />
                    <h2 className="text-sm font-bold text-white">
                      Local Alert Investigation Workbench (ADR-052 Foundation)
                    </h2>
                  </div>
                  {investigation?.alert && (
                    <div className="text-slate-300 mt-1">
                      <span className="font-mono text-cyan-300 mr-2">{investigation.alert.rule_code}</span>
                      {investigation.alert.title} · Status:{' '}
                      <strong className="text-white">{investigation.alert.lifecycle_status}</strong>
                    </div>
                  )}
                </div>
                <button
                  onClick={() => setInvestigation(null)}
                  className="p-1 rounded hover:bg-slate-800 text-slate-400 hover:text-white"
                >
                  <X className="w-4 h-4" />
                </button>
              </div>

              {invLoading && <div className="text-slate-400">Loading investigation context...</div>}

              {investigation && !invLoading && (
                <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
                  <div className="space-y-3">
                    {investigation.resource && (
                      <div className="p-3 rounded-lg bg-slate-950 border border-slate-800 flex items-center justify-between gap-2">
                        <div>
                          <div className="font-semibold text-slate-100">
                            {investigation.resource.canonical_name} ({investigation.resource.resource_type})
                          </div>
                          <div className="text-[11px] text-slate-400 font-mono">
                            Health: {investigation.resource.health_status}
                            {investigation.impact_summary
                              ? ` · Blast Radius: ${investigation.impact_summary.blast_radius_total} (${investigation.impact_summary.cross_repo_risk_level})`
                              : ''}
                          </div>
                        </div>
                        <div className="flex items-center gap-2 shrink-0">
                          {onInspectLogsForResource &&
                            (investigation.resource.resource_type === 'SERVICE' ||
                              investigation.resource.resource_type === 'REPOSITORY') && (
                              <button
                                onClick={() =>
                                  onInspectLogsForResource(
                                    `${investigation.resource.id}|${investigation.resource.canonical_name}`,
                                    'ERROR'
                                  )
                                }
                                className="px-2.5 py-1 rounded bg-emerald-600/20 hover:bg-emerald-600/30 text-emerald-300 border border-emerald-500/30 font-medium shrink-0"
                                title="Inspect ERROR log tail for this resource (read-only navigation)"
                              >
                                Inspect Logs →
                              </button>
                            )}
                          <button
                            onClick={() => onOpenDetail(investigation.resource.id)}
                            className="px-2.5 py-1 rounded bg-blue-600 hover:bg-blue-500 text-white font-medium shrink-0"
                          >
                            Open Detail →
                          </button>
                        </div>
                      </div>
                    )}

                    {investigation.triage?.checklist && (
                      <div className="p-3 rounded-lg bg-slate-950 border border-slate-800 space-y-1.5">
                        <div className="font-semibold text-cyan-300 flex items-center gap-1.5">
                          <Network className="w-3.5 h-3.5" />
                          Service Crash Triage Summary
                        </div>
                        {investigation.triage.checklist.map((item: any, idx: number) => (
                          <div key={idx} className="flex items-center justify-between text-[11px] text-slate-300">
                            <span>{item.step}</span>
                            <span
                              className={`font-mono font-bold ${
                                item.status === 'PASS'
                                  ? 'text-emerald-300'
                                  : item.status === 'WARNING'
                                  ? 'text-amber-300'
                                  : 'text-rose-300'
                              }`}
                            >
                              {item.status}
                            </span>
                          </div>
                        ))}
                      </div>
                    )}

                    <div className="p-3 rounded-lg bg-slate-950 border border-slate-800 space-y-2">
                      <label className="font-semibold text-slate-300 flex items-center gap-1.5">
                        <MessageSquarePlus className="w-3.5 h-3.5 text-blue-400" />
                        Investigation / Resolution Note (Persisted to HistoricalEvents)
                      </label>
                      <textarea
                        rows={2}
                        value={noteInput}
                        onChange={(e) => setNoteInput(e.target.value)}
                        placeholder="Document root cause, log observation, or resolution verification..."
                        className="w-full px-2.5 py-1.5 rounded bg-slate-900 border border-slate-700 text-slate-100"
                      />
                      <div className="flex flex-wrap gap-2">
                        <button
                          disabled={noteBusy}
                          onClick={() => handleSaveNote(investigation.alert.id)}
                          className="px-3 py-1.5 rounded bg-slate-800 hover:bg-slate-700 text-slate-200 font-medium"
                        >
                          Add Note Only
                        </button>
                        {investigation.alert.lifecycle_status === 'OPEN' && (
                          <button
                            disabled={noteBusy}
                            onClick={() => handleTransitionWithNote(investigation.alert.id, 'ACKNOWLEDGED')}
                            className="px-3 py-1.5 rounded bg-blue-600/25 hover:bg-blue-600/35 text-blue-300 border border-blue-500/30 font-medium"
                          >
                            Acknowledge + Note
                          </button>
                        )}
                        {investigation.alert.lifecycle_status !== 'RESOLVED' && (
                          <button
                            disabled={noteBusy}
                            onClick={() => handleTransitionWithNote(investigation.alert.id, 'RESOLVED')}
                            className="px-3 py-1.5 rounded bg-emerald-600/25 hover:bg-emerald-600/35 text-emerald-300 border border-emerald-500/30 font-medium"
                          >
                            Resolve + Note
                          </button>
                        )}
                      </div>
                    </div>
                  </div>

                  <div className="p-3 rounded-lg bg-slate-950 border border-slate-800 space-y-2">
                    <div className="font-semibold text-slate-300">
                      Investigation & State Timeline ({(investigation.timeline || []).length})
                    </div>
                    <div className="space-y-2 max-h-64 overflow-y-auto pr-1">
                      {(investigation.timeline || []).length === 0 ? (
                        <div className="text-slate-500">No events recorded yet for this alert/resource.</div>
                      ) : (
                        investigation.timeline.map((ev: any) => (
                          <div key={ev.id} className="p-2 rounded bg-slate-900 border border-slate-800 space-y-0.5">
                            <div className="flex items-center justify-between gap-2 text-[10px] font-mono text-slate-400">
                              <div className="flex items-center gap-2">
                                <span className="text-cyan-300">{ev.event_type}</span>
                                {ev.actor && (
                                  <span className="px-1.5 py-0.5 rounded bg-slate-800 text-slate-300">
                                    {ev.actor}
                                  </span>
                                )}
                              </div>
                              <span>{new Date(ev.occurred_at).toLocaleString()}</span>
                            </div>
                            <div className="text-slate-200">{ev.note || ev.summary}</div>
                          </div>
                        ))
                      )}
                    </div>
                  </div>
                </div>
              )}
            </div>
          )}

          <div className="space-y-3">
            {alerts.length === 0 ? (
              <div className="p-4 rounded-xl bg-slate-900/70 border border-slate-800 text-xs text-slate-400">
                No alerts recorded for the active context.
              </div>
            ) : (
              alerts.map((a) => (
                <div
                  key={a.id}
                  className="p-4 rounded-xl bg-slate-900/70 border border-slate-800 flex flex-col sm:flex-row sm:items-center justify-between gap-4 text-xs"
                >
                  <div className="space-y-1">
                    <div className="flex items-center gap-2 flex-wrap">
                      <span
                        className={`px-2 py-0.5 rounded font-semibold ${
                          a.severity === 'CRITICAL'
                            ? 'bg-rose-500/20 text-rose-300'
                            : a.severity === 'WARNING'
                            ? 'bg-amber-500/20 text-amber-300'
                            : 'bg-blue-500/20 text-blue-300'
                        }`}
                      >
                        {a.severity}
                      </span>
                      <span className="font-semibold text-slate-100 text-sm">{a.title}</span>
                      <span className="px-2 py-0.5 rounded bg-slate-800 text-slate-400">
                        {a.lifecycle_status} (x{a.occurrence_count})
                      </span>
                    </div>
                    <div className="text-slate-400">{a.message}</div>
                  </div>

                  <div className="flex items-center gap-2 shrink-0 flex-wrap">
                    <button
                      onClick={() => openInvestigation(a.id)}
                      className="px-2.5 py-1.5 rounded bg-cyan-600/20 hover:bg-cyan-600/30 text-cyan-300 border border-cyan-500/30 inline-flex items-center gap-1"
                    >
                      <Stethoscope className="w-3.5 h-3.5" />
                      Investigate
                    </button>
                    {a.resource_id && (
                      <button
                        onClick={() => onOpenDetail(a.resource_id)}
                        className="px-2.5 py-1.5 rounded bg-slate-800 hover:bg-slate-700 text-slate-200"
                      >
                        Inspect Resource
                      </button>
                    )}
                    {a.lifecycle_status === 'OPEN' && (
                      <button
                        onClick={() => handleTransitionWithNote(a.id, 'ACKNOWLEDGED')}
                        className="px-2.5 py-1.5 rounded bg-blue-600/20 hover:bg-blue-600/30 text-blue-300 border border-blue-500/30"
                      >
                        Acknowledge
                      </button>
                    )}
                    {a.lifecycle_status !== 'RESOLVED' && (
                      <button
                        onClick={() => handleTransitionWithNote(a.id, 'RESOLVED')}
                        className="px-2.5 py-1.5 rounded bg-emerald-600/20 hover:bg-emerald-600/30 text-emerald-300 border border-emerald-500/30"
                      >
                        Resolve
                      </button>
                    )}
                  </div>
                </div>
              ))
            )}
          </div>
        </div>
      )}

      {subTab === 'TELEMETRY' && (
        <div className="space-y-4">
          <div className="p-4 rounded-xl bg-slate-900/70 border border-slate-800 flex items-center justify-between flex-wrap gap-3">
            <div className="text-xs text-slate-300">
              Showing latest bounded rolling telemetry snapshots ({snapshots.length} entries).
            </div>
            <button
              onClick={handleManualReconcile}
              disabled={reconciling}
              className="px-3.5 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 text-white text-xs font-medium inline-flex items-center gap-1.5"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${reconciling ? 'animate-spin' : ''}`} />
              {reconciling ? 'Reconciling...' : 'Reconcile Telemetry Now'}
            </button>
          </div>

          <div className="rounded-xl border border-slate-800 bg-slate-900/50 overflow-hidden">
            <table className="w-full text-left border-collapse text-xs">
              <thead>
                <tr className="border-b border-slate-800 text-[11px] uppercase text-slate-400 bg-slate-900">
                  <th className="py-3 px-4">Captured At</th>
                  <th className="py-3 px-4">Host CPU %</th>
                  <th className="py-3 px-4">Memory Usage</th>
                  <th className="py-3 px-4">Available RAM</th>
                  <th className="py-3 px-4">Disk Free</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {[...snapshots].reverse().map((s) => (
                  <tr key={s.id}>
                    <td className="py-2.5 px-4 font-mono text-slate-400">
                      {new Date(s.captured_at).toLocaleString()}
                    </td>
                    <td className="py-2.5 px-4 font-mono text-blue-300">{s.cpu_percent}%</td>
                    <td className="py-2.5 px-4 font-mono text-slate-200">
                      {s.memory_mb} MB ({s.custom_metrics?.memory_percent ?? '-'}%)
                    </td>
                    <td className="py-2.5 px-4 font-mono text-emerald-300">
                      {s.custom_metrics?.available_gb ?? '-'} GB
                    </td>
                    <td className="py-2.5 px-4 font-mono text-slate-300">
                      {s.custom_metrics?.disk_free_gb ?? '-'} GB
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
};

export const LogsAndEventsPanel: React.FC<{
  selectedWorkspaceId?: string | null;
  logSourceHint: string | null;
  initialLevelHint?: string | null;
  recentEvents: any[];
  initialSubTab?: 'LOGS' | 'EVENTS';
  onRefreshEvents: () => Promise<void>;
  showToast: (text: string, kind?: 'info' | 'warn' | 'error') => void;
}> = ({
  selectedWorkspaceId = null,
  logSourceHint,
  initialLevelHint = null,
  recentEvents,
  initialSubTab = 'LOGS',
  onRefreshEvents,
  showToast,
}) => {
  const [tab, setTab] = useState<'LOGS' | 'EVENTS'>(initialSubTab);
  const [sevFilter, setSevFilter] = useState<string>('ALL');

  useEffect(() => {
    setTab(initialSubTab);
  }, [initialSubTab]);

  const filteredEvents = recentEvents.filter(
    (ev) => sevFilter === 'ALL' || ev.severity === sevFilter
  );

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between flex-wrap gap-3">
        <div>
          <h1 className="text-xl font-bold text-slate-100">Logs & Engineering Events</h1>
          <p className="text-xs text-slate-400 mt-1">
            Real-time SSE log tailing (ADR-031, ADR-034, ADR-047) and state transition events (ADR-019).
          </p>
        </div>

        <div className="flex items-center gap-2">
          <button
            onClick={() => setTab('LOGS')}
            className={`px-3 py-1.5 rounded-lg text-xs font-semibold border ${
              tab === 'LOGS'
                ? 'bg-emerald-600/20 text-emerald-300 border-emerald-500/40'
                : 'bg-slate-900 text-slate-400 border-slate-800 hover:text-slate-200'
            }`}
          >
            <Terminal className="w-3.5 h-3.5 inline mr-1.5" />
            Live Log Stream
          </button>
          <button
            onClick={() => setTab('EVENTS')}
            className={`px-3 py-1.5 rounded-lg text-xs font-semibold border ${
              tab === 'EVENTS'
                ? 'bg-blue-600/20 text-blue-300 border-blue-500/40'
                : 'bg-slate-900 text-slate-400 border-slate-800 hover:text-slate-200'
            }`}
          >
            <Activity className="w-3.5 h-3.5 inline mr-1.5" />
            Engineering Events ({recentEvents.length})
          </button>
        </div>
      </div>

      {tab === 'LOGS' ? (
        <LiveLogViewer
          selectedWorkspaceId={selectedWorkspaceId}
          initialSourceHint={logSourceHint}
          initialLevelHint={initialLevelHint}
          showToast={showToast}
        />
      ) : (
        <div className="p-5 rounded-xl bg-slate-900/60 border border-slate-800 space-y-4">
          <div className="flex items-center justify-between flex-wrap gap-2">
            <div className="flex items-center gap-1.5 text-xs">
              {['ALL', 'INFO', 'WARNING', 'CRITICAL'].map((s) => (
                <button
                  key={s}
                  onClick={() => setSevFilter(s)}
                  className={`px-2.5 py-1 rounded border ${
                    sevFilter === s
                      ? 'bg-blue-600/20 text-blue-300 border-blue-500/40'
                      : 'bg-slate-950 text-slate-400 border-slate-800'
                  }`}
                >
                  {s}
                </button>
              ))}
            </div>
            <button
              onClick={onRefreshEvents}
              className="px-3 py-1 rounded bg-slate-800 hover:bg-slate-700 text-xs text-slate-200 inline-flex items-center gap-1.5"
            >
              <RefreshCw className="w-3 h-3" />
              Refresh Events
            </button>
          </div>

          <div className="space-y-2 text-xs">
            {filteredEvents.map((ev) => (
              <div
                key={ev.id}
                className="p-3 rounded-lg bg-slate-950 border border-slate-800 flex items-center justify-between gap-4"
              >
                <div className="space-y-0.5 min-w-0">
                  <div className="font-medium text-slate-100">{ev.summary}</div>
                  <div className="text-[11px] font-mono text-slate-500">
                    {ev.event_type} · {new Date(ev.occurred_at).toLocaleString()}
                  </div>
                </div>
                <span
                  className={`px-2 py-0.5 rounded text-[10px] font-bold shrink-0 ${
                    ev.severity === 'CRITICAL'
                      ? 'bg-rose-500/20 text-rose-300'
                      : ev.severity === 'WARNING'
                      ? 'bg-amber-500/20 text-amber-300'
                      : 'bg-blue-500/20 text-blue-300'
                  }`}
                >
                  {ev.severity}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
};

export const AiAgentsDomainPanel: React.FC<{
  selectedWorkspaceId: string | null;
  onOpenDetail: (resourceId: string) => void;
  onQuickInspect: (resourceId: string) => void;
  showToast: (text: string, kind?: 'info' | 'warn' | 'error') => void;
}> = ({ selectedWorkspaceId, onOpenDetail, onQuickInspect, showToast }) => {
  const [agents, setAgents] = useState<any[]>([]);
  const [loading, setLoading] = useState<boolean>(false);

  const loadAgents = useCallback(async () => {
    setLoading(true);
    try {
      const wsParam = selectedWorkspaceId ? `&workspace_id=${selectedWorkspaceId}` : '';
      const list = await apiGet<any[]>(`/registry/resources?category=AI_AGENT${wsParam}`);
      setAgents(list || []);
    } catch (err: any) {
      showToast(`Failed to load AI Agent registry: ${err.message}`, 'error');
    } finally {
      setLoading(false);
    }
  }, [selectedWorkspaceId, showToast]);

  useEffect(() => {
    loadAgents();
  }, [loadAgents]);

  return (
    <div className="space-y-6">
      <div className="p-5 rounded-xl bg-slate-900/70 border border-slate-800 space-y-4">
        <div className="flex items-center justify-between flex-wrap gap-3">
          <div>
            <h1 className="text-xl font-bold text-slate-100 flex items-center gap-2">
              <Bot className="w-5 h-5 text-cyan-400" />
              Registered AI Agent Contexts ({agents.length})
            </h1>
            <p className="text-xs text-slate-400 mt-1">
              Discovered AGENTS.md, CLAUDE.md, and INDEX.md governance profiles across repositories (ADR-032 & ADR-033).
            </p>
          </div>
          <button
            onClick={loadAgents}
            disabled={loading}
            className="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs text-slate-200 inline-flex items-center gap-1.5"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
            Refresh
          </button>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3 text-xs">
          {agents.map((ag) => (
            <div
              key={ag.id}
              className="p-3.5 rounded-lg bg-slate-950 border border-slate-800 flex flex-col justify-between gap-2.5"
            >
              <div>
                <div className="flex items-center justify-between gap-2">
                  <button
                    onClick={() => onOpenDetail(ag.id)}
                    className="font-semibold text-slate-100 hover:text-blue-400 truncate text-left"
                  >
                    {ag.canonical_name}
                  </button>
                  <span
                    className={`px-1.5 py-0.5 rounded text-[10px] font-semibold shrink-0 ${
                      ag.state_summary?.ready_for_brief
                        ? 'bg-emerald-500/15 text-emerald-300'
                        : 'bg-amber-500/15 text-amber-300'
                    }`}
                  >
                    {ag.state_summary?.ready_for_brief ? 'READY' : 'PARTIAL'}
                  </span>
                </div>
                <div className="text-[11px] font-mono text-slate-400 mt-1">
                  Repo: {ag.metadata?.source_repo || 'standalone'} · Index:{' '}
                  {ag.metadata?.has_codebase_index ? 'INDEX.md' : 'None'}
                </div>
              </div>

              <div className="flex items-center justify-between pt-2 border-t border-slate-800/80">
                <div className="flex flex-wrap gap-1">
                  {(ag.metadata?.governance_files || []).map((f: string) => (
                    <span key={f} className="px-1.5 py-0.5 rounded bg-slate-900 text-slate-300 font-mono text-[10px]">
                      {f}
                    </span>
                  ))}
                </div>
                <div className="flex items-center gap-1 shrink-0">
                  <button
                    onClick={() => onQuickInspect(ag.id)}
                    className="p-1 rounded bg-slate-800 hover:bg-slate-700 text-slate-300"
                    title="Quick Drawer"
                  >
                    <Eye className="w-3.5 h-3.5" />
                  </button>
                  <button
                    onClick={() => onOpenDetail(ag.id)}
                    className="px-2 py-1 rounded bg-blue-600/20 hover:bg-blue-600/30 text-blue-300 text-[11px]"
                  >
                    Detail
                  </button>
                </div>
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* Embedded MCP Bridge & Playground (ADR-033) */}
      <AgentSessionHub
        selectedWorkspaceId={selectedWorkspaceId}
        onSelectResource={onOpenDetail}
        showToast={showToast}
        initialTab="MCP_BRIDGE"
      />
    </div>
  );
};

export const SettingsConfigPanel: React.FC<{
  selfHealth: any;
  overview: any;
  onRefreshSelfHealth: () => Promise<void>;
  onRequestConfirm?: (req: RiskConfirmRequest) => void;
  showToast: (text: string, kind?: 'info' | 'warn' | 'error') => void;
}> = ({ selfHealth, overview, onRefreshSelfHealth, onRequestConfirm, showToast }) => {
  const [subTab, setSubTab] = useState<'SELF_HEALTH' | 'POLICY'>('SELF_HEALTH');
  const tc = overview?.toolchains || {};

  return (
    <div className="space-y-6">
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-bold text-slate-100 flex items-center gap-2">
            <Settings className="w-5 h-5 text-blue-400" />
            Settings & Configuration (ADR-038 · ADR-039 · ADR-049)
          </h1>
          <p className="text-xs text-slate-400 mt-1">
            Cockpit Self-Health & Verified SQLite WAL Backups alongside Read-Only Platform & Toolchain Policy defaults.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <button
            onClick={() => setSubTab('SELF_HEALTH')}
            className={`px-3 py-1.5 rounded-lg text-xs font-semibold border ${
              subTab === 'SELF_HEALTH'
                ? 'bg-emerald-600/20 text-emerald-300 border-emerald-500/40'
                : 'bg-slate-900 text-slate-400 border-slate-800 hover:text-slate-200'
            }`}
          >
            <HeartPulse className="w-3.5 h-3.5 inline mr-1.5" />
            Self-Health & Backups
          </button>
          <button
            onClick={() => setSubTab('POLICY')}
            className={`px-3 py-1.5 rounded-lg text-xs font-semibold border ${
              subTab === 'POLICY'
                ? 'bg-blue-600/20 text-blue-300 border-blue-500/40'
                : 'bg-slate-900 text-slate-400 border-slate-800 hover:text-slate-200'
            }`}
          >
            <Wrench className="w-3.5 h-3.5 inline mr-1.5" />
            Platform & Toolchain Policy
          </button>
        </div>
      </div>

      {subTab === 'SELF_HEALTH' &&
        (selfHealth ? (
          <ObservabilityBackupPanel
            selfHealth={selfHealth}
            onRefreshSelfHealth={onRefreshSelfHealth}
            onRequestConfirm={onRequestConfirm}
            showToast={showToast}
          />
        ) : (
          <div className="p-5 rounded-xl bg-slate-900/60 border border-slate-800 text-xs text-slate-400">
            Loading Cockpit Self-Health diagnostics...
          </div>
        ))}

      {subTab === 'POLICY' && (
        <div className="space-y-4">
          <div className="p-3.5 rounded-xl bg-slate-900/80 border border-slate-800 text-xs text-slate-300 flex items-center justify-between gap-3 flex-wrap">
            <span className="flex items-center gap-2">
              <Lock className="w-4 h-4 text-amber-400 shrink-0" />
              Read-Only Policy View: Interactive L1..L6 Configuration Hierarchy editing (ADR-049) is deferred to Phase C/D.
            </span>
            <span className="px-2 py-0.5 rounded bg-emerald-500/15 text-emerald-300 font-mono text-[10px]">
              PROFILE: {selfHealth?.deployment_profile || 'LOCAL'}
            </span>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-4 text-xs">
            <div className="p-4 rounded-xl bg-slate-950 border border-slate-800 space-y-1">
              <div className="text-slate-400 flex items-center gap-1.5">
                <ShieldCheck className="w-3.5 h-3.5 text-emerald-400" /> Storage & Journal
              </div>
              <div className="font-semibold text-slate-100">{selfHealth?.storage?.engine || 'SQLite (WAL Mode)'}</div>
              <div className="font-mono text-[11px] text-slate-400 break-all">{selfHealth?.storage?.db_path}</div>
            </div>
            <div className="p-4 rounded-xl bg-slate-950 border border-slate-800 space-y-1">
              <div className="text-slate-400 flex items-center gap-1.5">
                <Cpu className="w-3.5 h-3.5 text-blue-400" /> Safety Boundaries
              </div>
              <div className="font-semibold text-slate-100">Zero Git Mutation · ADR-029 External Guard</div>
              <div className="text-[11px] text-slate-400">ADR-034 Redaction & ADR-021 5-Tier Risk Enforcement</div>
            </div>
            <div className="p-4 rounded-xl bg-slate-950 border border-slate-800 space-y-1">
              <div className="text-slate-400 flex items-center gap-1.5">
                <FolderGit2 className="w-3.5 h-3.5 text-cyan-400" /> Process Footprint
              </div>
              <div className="font-semibold text-slate-100">
                {selfHealth?.cockpit_process?.rss_memory_mb ?? '-'} MB RSS · PID {selfHealth?.cockpit_process?.pid ?? '-'}
              </div>
              <div className="text-[11px] text-slate-400">
                WAL: {selfHealth?.components?.database_wal || '-'} · Scheduler: {selfHealth?.components?.monitoring_scheduler || '-'}
              </div>
            </div>
          </div>

          <div className="p-5 rounded-xl bg-slate-900/60 border border-slate-800 space-y-3 text-xs">
            <h2 className="text-sm font-semibold text-slate-200">Resolved Toolchain Paths (ADR-049)</h2>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5 font-mono text-[11px]">
              <div className="p-2.5 rounded bg-slate-950 border border-slate-800">
                <span className="text-slate-400 block mb-0.5">PHP Preferred Binary</span>
                <span className="text-emerald-300 break-all">{tc.php?.preferred_binary || 'Not detected'}</span>
              </div>
              <div className="p-2.5 rounded bg-slate-950 border border-slate-800">
                <span className="text-slate-400 block mb-0.5">PHP System PATH</span>
                <span className="text-amber-300 break-all">{tc.php?.system_path_binary || 'Not detected'}</span>
              </div>
              <div className="p-2.5 rounded bg-slate-950 border border-slate-800">
                <span className="text-slate-400 block mb-0.5">MySQL & Redis</span>
                <span className="text-slate-200 break-all">
                  {tc.mysql?.binary || '-'} | {tc.redis?.binary || '-'}
                </span>
              </div>
              <div className="p-2.5 rounded bg-slate-950 border border-slate-800">
                <span className="text-slate-400 block mb-0.5">Node / Go / Python</span>
                <span className="text-slate-200 break-all">
                  {tc.node?.binary || '-'} | {tc.go?.binary || '-'} | {tc.python?.binary || '-'}
                </span>
              </div>
            </div>
            <div className="text-[11px] text-slate-500 flex items-center gap-1.5">
              <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400" />
              All paths are read-only host detections aligned cleanly across Quality Runner & Service Adapters.
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
