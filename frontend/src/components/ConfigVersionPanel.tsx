import React, { useState } from 'react';
import {
  CheckCircle2,
  FileDiff,
  History,
  Plus,
  RotateCcw,
  ShieldCheck,
} from 'lucide-react';
import { apiGet, apiPost } from '../lib/api';
import { RiskConfirmRequest } from './RiskConfirmationModal';

interface ConfigVersionPanelProps {
  resourceId: string;
  canonicalName: string;
  configurations: any[];
  onRefreshDetail: () => void;
  onRequestConfirm?: (req: RiskConfirmRequest) => void;
  showToast: (text: string, kind?: 'info' | 'warn' | 'error') => void;
}

export const ConfigVersionPanel: React.FC<ConfigVersionPanelProps> = ({
  resourceId,
  canonicalName,
  configurations,
  onRefreshDetail,
  onRequestConfirm,
  showToast,
}) => {
  const [showNewForm, setShowNewForm] = useState<boolean>(false);
  const [pendingRollbackRev, setPendingRollbackRev] = useState<number | null>(null);
  const [jsonInput, setJsonInput] = useState<string>(
    JSON.stringify(
      configurations[0]?.config_payload || {
        env: 'sandbox',
        auto_reconcile: true,
        log_level: 'info',
      },
      null,
      2
    )
  );
  const [changeReason, setChangeReason] = useState<string>('Updated sandbox runtime configuration');
  const [revA, setRevA] = useState<number>(
    configurations.length > 1 ? configurations[1].revision_number : configurations[0]?.revision_number || 1
  );
  const [revB, setRevB] = useState<number>(configurations[0]?.revision_number || 1);
  const [diffResult, setDiffResult] = useState<any | null>(null);
  const [busy, setBusy] = useState<boolean>(false);

  const handleCreateRevision = async () => {
    setBusy(true);
    try {
      const parsed = JSON.parse(jsonInput);
      await apiPost(`/resources/${resourceId}/configs`, {
        config_payload: parsed,
        change_reason: changeReason,
      });
      showToast(`Created new configuration revision for ${canonicalName}`, 'info');
      setShowNewForm(false);
      onRefreshDetail();
    } catch (err: any) {
      showToast(`Invalid JSON or failed to save revision: ${err.message}`, 'error');
    } finally {
      setBusy(false);
    }
  };

  const handleCompareRevisions = async () => {
    try {
      const res = await apiGet<any>(
        `/resources/${resourceId}/configs/diff?rev_a=${revA}&rev_b=${revB}`
      );
      setDiffResult(res);
    } catch (err: any) {
      showToast(`Failed to diff revisions: ${err.message}`, 'error');
    }
  };

  const executeRollback = async (targetRevision: number) => {
    setBusy(true);
    try {
      const res = await apiPost<any>(
        `/resources/${resourceId}/configs/${targetRevision}/rollback?confirmed=true`,
        {}
      );
      showToast(
        `Rolled back ${canonicalName} to Revision #${targetRevision} (New Active Rev #${res.new_active_revision?.revision_number})`,
        'info'
      );
      onRefreshDetail();
    } catch (err: any) {
      showToast(`Rollback failed: ${err.message}`, 'error');
      throw err;
    } finally {
      setBusy(false);
    }
  };

  const handleRollback = (targetRevision: number) => {
    if (onRequestConfirm) {
      onRequestConfirm({
        title: 'Confirm Configuration Rollback',
        actionName: 'config.rollback',
        riskLevel: 'CONFIRMED',
        targetLabel: `${canonicalName} (Revision #${targetRevision})`,
        description: `Create a new active configuration revision copied from Revision #${targetRevision}. Existing revision history remains append-only.`,
        confirmLabel: `Rollback to Rev #${targetRevision}`,
        onConfirm: () => executeRollback(targetRevision),
      });
      return;
    }
    setPendingRollbackRev(targetRevision);
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3 bg-slate-950/60 border border-slate-800 rounded-xl p-4">
        <div>
          <div className="flex items-center gap-2">
            <History className="w-4 h-4 text-cyan-400" />
            <h4 className="text-xs font-bold uppercase tracking-wider text-slate-200">
              Revision-Based Configuration Versioning & Rollback (ADR-035)
            </h4>
          </div>
          <p className="text-[11px] text-slate-400 mt-0.5">
            Every configuration change creates an immutable revision. Sensitive keys (passwords, secrets, tokens) are automatically redacted per ADR-034.
          </p>
        </div>

        <button
          onClick={() => setShowNewForm((v) => !v)}
          className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-cyan-500/15 hover:bg-cyan-500/25 text-cyan-300 border border-cyan-500/30 text-xs font-medium transition"
        >
          <Plus className="w-3.5 h-3.5" />
          {showNewForm ? 'Cancel New Revision' : 'New Config Revision'}
        </button>
      </div>

      {/* Create New Revision Form */}
      {showNewForm && (
        <div className="p-4 rounded-xl bg-slate-900 border border-cyan-500/30 space-y-3">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-cyan-300">
              Create Sanitized Configuration Snapshot (ADR-034 + ADR-035)
            </span>
            <span className="flex items-center gap-1 text-[11px] text-emerald-300">
              <ShieldCheck className="w-3.5 h-3.5" />
              Auto-Redacts Secret Keys
            </span>
          </div>
          <div>
            <label className="block text-[11px] text-slate-400 mb-1">Change Reason</label>
            <input
              type="text"
              value={changeReason}
              onChange={(e) => setChangeReason(e.target.value)}
              className="w-full px-3 py-1.5 rounded-lg bg-slate-950 border border-slate-700 text-xs text-slate-200"
            />
          </div>
          <div>
            <label className="block text-[11px] text-slate-400 mb-1">
              Configuration Payload (JSON)
            </label>
            <textarea
              rows={5}
              value={jsonInput}
              onChange={(e) => setJsonInput(e.target.value)}
              className="w-full p-3 rounded-lg bg-slate-950 border border-slate-700 font-mono text-xs text-slate-200"
            />
          </div>
          <div className="flex justify-end">
            <button
              onClick={handleCreateRevision}
              disabled={busy}
              className="px-4 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-xs font-semibold text-white transition"
            >
              Save New Revision
            </button>
          </div>
        </div>
      )}

      {/* Compare Two Revisions Bar */}
      {configurations.length >= 2 && (
        <div className="p-3.5 rounded-xl bg-slate-950/70 border border-slate-800 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-xs font-semibold text-slate-300">
              <FileDiff className="w-4 h-4 text-purple-400" />
              Compare Configuration Revisions
            </div>
            <div className="flex items-center gap-2">
              <select
                value={revA}
                onChange={(e) => setRevA(Number(e.target.value))}
                className="bg-slate-900 border border-slate-700 rounded px-2 py-1 text-xs text-slate-200"
              >
                {configurations.map((c) => (
                  <option key={c.id} value={c.revision_number}>
                    Revision #{c.revision_number}
                  </option>
                ))}
              </select>
              <span className="text-xs text-slate-500">vs</span>
              <select
                value={revB}
                onChange={(e) => setRevB(Number(e.target.value))}
                className="bg-slate-900 border border-slate-700 rounded px-2 py-1 text-xs text-slate-200"
              >
                {configurations.map((c) => (
                  <option key={c.id} value={c.revision_number}>
                    Revision #{c.revision_number}
                  </option>
                ))}
              </select>
              <button
                onClick={handleCompareRevisions}
                className="px-3 py-1 rounded bg-purple-500/20 hover:bg-purple-500/30 text-purple-300 border border-purple-500/30 text-xs font-medium transition"
              >
                Diff Revisions
              </button>
            </div>
          </div>

          {diffResult && (
            <div className="p-3 rounded-lg bg-slate-900 border border-slate-800 font-mono text-xs space-y-1.5">
              <div className="text-[11px] text-slate-400">
                Comparing Rev #{diffResult.rev_a} → Rev #{diffResult.rev_b} ({diffResult.changed_keys_count} changed keys)
              </div>
              {diffResult.changes.length === 0 ? (
                <div className="text-emerald-400">Revisions are identical.</div>
              ) : (
                diffResult.changes.map((ch: any) => (
                  <div
                    key={ch.key}
                    className="grid grid-cols-3 gap-2 p-1.5 rounded bg-slate-950 border border-slate-800/80"
                  >
                    <span className="text-cyan-300 font-semibold">{ch.key}</span>
                    <span className="text-rose-300 truncate">
                      - {JSON.stringify(ch[`rev_${diffResult.rev_a}`])}
                    </span>
                    <span className="text-emerald-300 truncate">
                      + {JSON.stringify(ch[`rev_${diffResult.rev_b}`])}
                    </span>
                  </div>
                ))
              )}
            </div>
          )}
        </div>
      )}

      {/* Revision History List */}
      <div className="space-y-3">
        {pendingRollbackRev !== null && (
          <div className="p-3 rounded-lg bg-amber-500/10 border border-amber-500/40 flex flex-wrap items-center justify-between gap-3 text-xs">
            <div className="text-amber-200">
              Confirm rolling back <span className="font-semibold text-white">{canonicalName}</span> to Revision #{pendingRollbackRev}?
            </div>
            <div className="flex items-center gap-2">
              <button
                onClick={() => setPendingRollbackRev(null)}
                disabled={busy}
                className="px-2.5 py-1 rounded bg-slate-800 hover:bg-slate-700 text-slate-200"
              >
                Cancel
              </button>
              <button
                onClick={async () => {
                  const target = pendingRollbackRev;
                  setPendingRollbackRev(null);
                  if (target !== null) {
                    try {
                      await executeRollback(target);
                    } catch {
                      // Toast shown by executeRollback
                    }
                  }
                }}
                disabled={busy}
                className="px-2.5 py-1 rounded bg-amber-600 hover:bg-amber-500 text-white font-semibold"
              >
                Confirm Rollback
              </button>
            </div>
          </div>
        )}
        {configurations.map((cfg: any) => (
          <div
            key={cfg.id}
            className={`p-4 rounded-xl border ${
              cfg.is_active
                ? 'bg-slate-900/90 border-cyan-500/40'
                : 'bg-slate-950/60 border-slate-800'
            }`}
          >
            <div className="flex flex-wrap items-center justify-between gap-2 mb-2">
              <div className="flex items-center gap-2">
                <span className="px-2 py-0.5 text-xs font-mono font-bold rounded bg-slate-800 text-cyan-300">
                  Revision #{cfg.revision_number}
                </span>
                {cfg.is_active && (
                  <span className="flex items-center gap-1 px-2 py-0.5 text-[10px] font-bold rounded bg-emerald-500/15 text-emerald-300 border border-emerald-500/30">
                    <CheckCircle2 className="w-3 h-3" />
                    ACTIVE
                  </span>
                )}
                <span className="text-xs font-medium text-slate-200">{cfg.change_reason}</span>
              </div>
              <div className="flex items-center gap-3">
                <span className="text-[11px] font-mono text-slate-400">
                  {new Date(cfg.created_at).toLocaleString()}
                </span>
                {!cfg.is_active && (
                  <button
                    onClick={() => handleRollback(cfg.revision_number)}
                    disabled={busy}
                    className="flex items-center gap-1 px-2.5 py-1 rounded bg-amber-500/15 hover:bg-amber-500/25 text-amber-300 border border-amber-500/30 text-[11px] font-medium transition"
                  >
                    <RotateCcw className="w-3 h-3" />
                    Rollback to Rev #{cfg.revision_number}
                  </button>
                )}
              </div>
            </div>
            <pre className="p-3 rounded-lg bg-slate-950 border border-slate-800/80 font-mono text-[11px] text-slate-300 overflow-x-auto">
              {JSON.stringify(cfg.config_payload, null, 2)}
            </pre>
          </div>
        ))}
      </div>
    </div>
  );
};

