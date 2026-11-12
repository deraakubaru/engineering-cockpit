import React, { useEffect, useState, useCallback } from 'react';
import {
  Activity,
  CheckCircle2,
  Database,
  HeartPulse,
  RefreshCw,
  RotateCcw,
  ShieldCheck,
} from 'lucide-react';
import { apiGet, apiPost } from '../lib/api';
import { RiskConfirmRequest } from './RiskConfirmationModal';

interface ObservabilityBackupPanelProps {
  selfHealth: any;
  onRefreshSelfHealth: () => Promise<void>;
  onRequestConfirm?: (req: RiskConfirmRequest) => void;
  showToast: (text: string, kind?: 'info' | 'warn' | 'error') => void;
}

export const ObservabilityBackupPanel: React.FC<ObservabilityBackupPanelProps> = ({
  selfHealth,
  onRefreshSelfHealth,
  onRequestConfirm,
  showToast,
}) => {
  const [snapshots, setSnapshots] = useState<any[]>([]);
  const [backups, setBackups] = useState<any[]>([]);
  const [busy, setBusy] = useState<boolean>(false);
  const [pendingRestoreFile, setPendingRestoreFile] = useState<string | null>(null);

  const loadObservabilityExtras = useCallback(async () => {
    try {
      const [snaps, bks] = await Promise.all([
        apiGet<any[]>('/monitoring/snapshots?limit=15'),
        apiGet<any[]>('/backups'),
      ]);
      setSnapshots(snaps || []);
      setBackups(bks || []);
    } catch (err) {
      console.error('Failed to load observability extras:', err);
    }
  }, []);

  useEffect(() => {
    loadObservabilityExtras();
  }, [loadObservabilityExtras]);

  const handleManualReconcile = async () => {
    setBusy(true);
    try {
      const res = await apiPost<any>('/monitoring/reconcile?include_git=true');
      showToast(
        `Reconciled ${res.checked_resources} resources (${res.state_transitions} transitions) in ${res.duration_ms}ms`,
        'info'
      );
      await onRefreshSelfHealth();
      await loadObservabilityExtras();
    } catch (err: any) {
      showToast(err.message, 'error');
    } finally {
      setBusy(false);
    }
  };

  const handleCreateVerifiedBackup = async () => {
    setBusy(true);
    try {
      const res = await apiPost<any>('/backup');
      showToast(
        `Verified SQLite backup created (${res.size_kb} KB, SHA-256 & PRAGMA integrity_check=${res.sqlite_integrity})`,
        'info'
      );
      await onRefreshSelfHealth();
      await loadObservabilityExtras();
    } catch (err: any) {
      showToast(err.message, 'error');
    } finally {
      setBusy(false);
    }
  };

  const handleVerifyBackup = async (filename: string) => {
    setBusy(true);
    try {
      const res = await apiPost<any>(`/backups/${encodeURIComponent(filename)}/verify`);
      if (res.valid) {
        showToast(
          `Integrity verified for ${filename}: PRAGMA integrity_check=${res.sqlite_integrity}, ${res.verified_counts?.resources} resources restorable.`,
          'info'
        );
      } else {
        showToast(`Backup verification failed for ${filename}!`, 'error');
      }
      await loadObservabilityExtras();
    } catch (err: any) {
      showToast(err.message, 'error');
    } finally {
      setBusy(false);
    }
  };

  const executeRestoreBackup = async (filename: string) => {
    setBusy(true);
    try {
      const res = await apiPost<any>(
        `/backups/${encodeURIComponent(filename)}/restore?confirmed=true`
      );
      showToast(
        `Restored from ${res.restored_from} (Pre-restore snapshot: ${res.pre_restore_snapshot})`,
        'info'
      );
      await onRefreshSelfHealth();
      await loadObservabilityExtras();
    } catch (err: any) {
      showToast(err.message, 'error');
      throw err;
    } finally {
      setBusy(false);
    }
  };

  const handleRestoreBackup = (filename: string) => {
    if (onRequestConfirm) {
      onRequestConfirm({
        title: 'Restore Database from Verified Backup',
        actionName: 'system.restore',
        riskLevel: 'CONFIRMED',
        targetLabel: filename,
        description:
          'Restore Cockpit SQLite database from this verified backup snapshot. A pre-restore safety snapshot will be created automatically before restoring.',
        confirmLabel: 'Restore Backup',
        onConfirm: () => executeRestoreBackup(filename),
      });
      return;
    }
    setPendingRestoreFile(filename);
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-bold text-slate-100 flex items-center gap-2.5">
            <HeartPulse className="w-5 h-5 text-emerald-400" />
            Cockpit Self-Observability, Telemetry & Backup Recovery (ADR-017..019, ADR-038, ADR-039)
          </h1>
          <p className="text-xs text-slate-400 mt-1">
            Internal resource budget guard, adaptive background reconciliation scheduler, rolling telemetry snapshots, and verified SQLite WAL backups.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <button
            onClick={handleManualReconcile}
            disabled={busy}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-blue-600/20 hover:bg-blue-600/30 text-blue-300 border border-blue-500/30 text-xs font-medium transition"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${busy ? 'animate-spin' : ''}`} />
            Run Reconciliation Cycle Now
          </button>

          <button
            onClick={handleCreateVerifiedBackup}
            disabled={busy}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-semibold transition"
          >
            <Database className="w-3.5 h-3.5" />
            Create & Verify Backup (ADR-039)
          </button>
        </div>
      </div>

      {/* Top Self-Health Cards */}
      {selfHealth && (
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4 text-xs">
          <div className="p-4 rounded-xl bg-slate-900/70 border border-slate-800 space-y-2">
            <div className="text-slate-400 font-medium">Cockpit Backend Process (Budget &lt; 100 MB)</div>
            <div className="text-2xl font-bold text-emerald-400">
              {selfHealth.cockpit_process.rss_memory_mb} MB RSS
            </div>
            <div className="text-slate-400">
              PID: {selfHealth.cockpit_process.pid} · Threads: {selfHealth.cockpit_process.threads} · Uptime:{' '}
              {selfHealth.uptime_seconds}s
            </div>
          </div>

          <div className="p-4 rounded-xl bg-slate-900/70 border border-slate-800 space-y-2">
            <div className="text-slate-400 font-medium">SQLite WAL Persistence (ADR-056)</div>
            <div className="text-2xl font-bold text-blue-400">
              {selfHealth.storage.db_size_kb} KB
            </div>
            <div className="text-slate-400 truncate">
              Engine: {selfHealth.storage.engine} · Snapshots: {selfHealth.components.telemetry_snapshots_stored ?? snapshots.length}
            </div>
          </div>

          <div className="p-4 rounded-xl bg-slate-900/70 border border-slate-800 space-y-2">
            <div className="text-slate-400 font-medium">Adaptive Monitoring Scheduler (ADR-018)</div>
            <div className="text-2xl font-bold text-slate-100">
              {selfHealth.components.monitored_resources} Monitored
            </div>
            <div className="text-emerald-400">
              Status: {selfHealth.components.monitoring_scheduler} · Cycles:{' '}
              {selfHealth.components.reconciliation_cycles ?? 0} ({selfHealth.components.last_cycle_duration_ms ?? 0}ms)
            </div>
          </div>
        </div>
      )}

      {/* Rolling Telemetry Snapshots (ADR-019) */}
      <div className="rounded-xl bg-slate-900/60 border border-slate-800 p-4 space-y-3">
        <div className="flex items-center justify-between">
          <h3 className="text-sm font-semibold text-slate-200 flex items-center gap-2">
            <Activity className="w-4 h-4 text-blue-400" />
            Rolling Host Telemetry Snapshots (ADR-019 Bounded Ring Buffer)
          </h3>
          <span className="text-xs text-slate-400">
            Showing latest {snapshots.length} samples (Max retention: 200)
          </span>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse text-xs">
            <thead>
              <tr className="border-b border-slate-800 text-[11px] uppercase text-slate-400">
                <th className="py-2 px-3">Captured At</th>
                <th className="py-2 px-3">Host CPU %</th>
                <th className="py-2 px-3">Host RAM Used</th>
                <th className="py-2 px-3">Host RAM %</th>
                <th className="py-2 px-3">Available RAM</th>
                <th className="py-2 px-3">Free Disk (C:\)</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/60">
              {snapshots.map((s) => (
                <tr key={s.id}>
                  <td className="py-2 px-3 font-mono text-slate-400">
                    {new Date(s.captured_at).toLocaleTimeString()}
                  </td>
                  <td className="py-2 px-3 text-slate-200 font-semibold">{s.cpu_percent}%</td>
                  <td className="py-2 px-3 text-slate-300">{s.memory_mb} MB</td>
                  <td className="py-2 px-3 text-blue-300">{s.custom_metrics?.memory_percent ?? '-'}%</td>
                  <td className="py-2 px-3 text-emerald-400">{s.custom_metrics?.available_gb ?? '-'} GB</td>
                  <td className="py-2 px-3 text-slate-300">{s.custom_metrics?.disk_free_gb ?? '-'} GB</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Hybrid Backup & Recovery Manager (ADR-039) */}
      <div className="rounded-xl bg-slate-900/60 border border-slate-800 p-4 space-y-3">
        {pendingRestoreFile && (
          <div className="p-3 rounded-lg bg-amber-500/10 border border-amber-500/40 flex flex-wrap items-center justify-between gap-3 text-xs">
            <div className="text-amber-200">
              Confirm restoring Cockpit SQLite database from{' '}
              <span className="font-mono font-semibold text-white">{pendingRestoreFile}</span>? A pre-restore safety snapshot will be created first.
            </div>
            <div className="flex items-center gap-2">
              <button
                onClick={() => setPendingRestoreFile(null)}
                disabled={busy}
                className="px-2.5 py-1 rounded bg-slate-800 hover:bg-slate-700 text-slate-200"
              >
                Cancel
              </button>
              <button
                onClick={async () => {
                  const target = pendingRestoreFile;
                  setPendingRestoreFile(null);
                  if (target) {
                    try {
                      await executeRestoreBackup(target);
                    } catch {
                      // Toast displayed by executeRestoreBackup
                    }
                  }
                }}
                disabled={busy}
                className="px-2.5 py-1 rounded bg-amber-600 hover:bg-amber-500 text-white font-semibold"
              >
                Confirm Restore
              </button>
            </div>
          </div>
        )}
        <div className="flex items-center justify-between">
          <div>
            <h3 className="text-sm font-semibold text-slate-200 flex items-center gap-2">
              <ShieldCheck className="w-4 h-4 text-emerald-400" />
              Local SQLite WAL Backup & Recovery Verification Manager (ADR-039)
            </h3>
            <p className="text-xs text-slate-400 mt-0.5">
              Every backup is validated via SHA-256 checksum and read-only{' '}
              <code className="text-emerald-300">PRAGMA integrity_check</code> to prove restorability.
            </p>
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse text-xs">
            <thead>
              <tr className="border-b border-slate-800 text-[11px] uppercase text-slate-400">
                <th className="py-2.5 px-3">Backup Filename</th>
                <th className="py-2.5 px-3">Created</th>
                <th className="py-2.5 px-3">Size</th>
                <th className="py-2.5 px-3">SHA-256 Checksum</th>
                <th className="py-2.5 px-3">Integrity Status</th>
                <th className="py-2.5 px-3 text-right">Recovery Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/60">
              {backups.length === 0 ? (
                <tr>
                  <td colSpan={6} className="py-4 text-center text-slate-500">
                    No backups created yet. Click &ldquo;Create &amp; Verify Backup&rdquo; above.
                  </td>
                </tr>
              ) : (
                backups.map((b) => (
                  <tr key={b.filename}>
                    <td className="py-2.5 px-3 font-mono font-medium text-slate-200">{b.filename}</td>
                    <td className="py-2.5 px-3 text-slate-400">
                      {new Date(b.created_at).toLocaleString()}
                    </td>
                    <td className="py-2.5 px-3 text-slate-300">{b.size_kb} KB</td>
                    <td className="py-2.5 px-3 font-mono text-[11px] text-slate-400">
                      {b.sha256 ? `${b.sha256.slice(0, 16)}...` : 'N/A'}
                    </td>
                    <td className="py-2.5 px-3">
                      {b.verified ? (
                        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-emerald-500/15 text-emerald-300 border border-emerald-500/30">
                          <CheckCircle2 className="w-3 h-3" />
                          PRAGMA {b.sqlite_integrity} ({b.verified_counts?.resources ?? '?'} res)
                        </span>
                      ) : (
                        <span className="px-2 py-0.5 rounded bg-rose-500/15 text-rose-300">
                          Unverified
                        </span>
                      )}
                    </td>
                    <td className="py-2.5 px-3 text-right space-x-2 whitespace-nowrap">
                      <button
                        onClick={() => handleVerifyBackup(b.filename)}
                        disabled={busy}
                        className="px-2.5 py-1 rounded bg-slate-800 hover:bg-slate-700 text-slate-200"
                      >
                        Verify Integrity
                      </button>
                      <button
                        onClick={() => handleRestoreBackup(b.filename)}
                        disabled={busy}
                        className="px-2.5 py-1 rounded bg-amber-500/20 hover:bg-amber-500/30 text-amber-300 border border-amber-500/30 inline-flex items-center gap-1"
                      >
                        <RotateCcw className="w-3 h-3" />
                        Restore
                      </button>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};

