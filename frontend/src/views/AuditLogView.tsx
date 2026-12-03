import React from 'react';

export interface AuditLogViewProps {
  auditLogs: any[];
  onTestRestrictedAction: () => void;
}

/** Immutable audit log & 5-tier risk ledger (ADR-021, ADR-022, ADR-044). */
export const AuditLogView: React.FC<AuditLogViewProps> = ({ auditLogs, onTestRestrictedAction }) => (
  <div className="space-y-6">
    <div>
      <h1 className="text-xl font-bold text-slate-100">
        Action Execution & Security Audit Trail (ADR-021, ADR-022 & ADR-044)
      </h1>
      <p className="text-xs text-slate-400 mt-1">
        Every management action is validated against the 5-Tier Risk Classification (`READ_ONLY`, `SAFE`, `CONTROLLED`,
        `CONFIRMED`, `RESTRICTED`) and recorded append-only.
      </p>
    </div>

    <div className="flex gap-2">
      <button
        onClick={onTestRestrictedAction}
        className="px-3 py-1.5 rounded-lg bg-rose-500/15 hover:bg-rose-500/25 text-rose-300 border border-rose-500/30 text-xs font-medium"
      >
        Test Restricted Action Block (ADR-021 Demo)
      </button>
    </div>

    <div className="rounded-xl border border-slate-800 bg-slate-900/50 overflow-hidden">
      <table className="w-full text-left border-collapse text-xs">
        <thead>
          <tr className="border-b border-slate-800 text-[11px] uppercase text-slate-400 bg-slate-900">
            <th className="py-3 px-4">Time</th>
            <th className="py-3 px-4">Action</th>
            <th className="py-3 px-4">Risk Tier (ADR-021)</th>
            <th className="py-3 px-4">Status</th>
            <th className="py-3 px-4">Outcome Summary</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-800/70">
          {auditLogs.map((log) => (
            <tr key={log.id}>
              <td className="py-2.5 px-4 text-slate-400">{new Date(log.executed_at).toLocaleTimeString()}</td>
              <td className="py-2.5 px-4 font-mono text-slate-200">{log.action_name}</td>
              <td className="py-2.5 px-4">
                <span className="px-2 py-0.5 rounded bg-slate-800 text-slate-300 font-mono text-[11px]">
                  {log.risk_level}
                </span>
              </td>
              <td className="py-2.5 px-4">
                <span
                  className={`px-2 py-0.5 rounded font-semibold ${
                    log.execution_status === 'SUCCEEDED'
                      ? 'bg-emerald-500/15 text-emerald-300'
                      : 'bg-rose-500/15 text-rose-300'
                  }`}
                >
                  {log.execution_status}
                </span>
              </td>
              <td className="py-2.5 px-4 text-slate-300">{log.outcome_summary}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  </div>
);
