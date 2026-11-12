import React, { useEffect, useState } from 'react';
import { ShieldAlert, ShieldCheck, X } from 'lucide-react';

export interface RiskConfirmRequest {
  title: string;
  actionName: string;
  riskLevel: 'READ_ONLY' | 'SAFE' | 'CONTROLLED' | 'CONFIRMED' | 'RESTRICTED';
  targetLabel?: string;
  description: string;
  confirmLabel?: string;
  onConfirm: () => Promise<boolean | void> | boolean | void;
}

export const RiskConfirmationModal: React.FC<{
  request: RiskConfirmRequest | null;
  onCancel: () => void;
}> = ({ request, onCancel }) => {
  const [busy, setBusy] = useState<boolean>(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    setErrorMsg(null);
  }, [request]);

  useEffect(() => {
    if (!request) return;
    const handleEscape = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        e.stopImmediatePropagation();
        if (!busy) {
          onCancel();
        }
      }
    };
    window.addEventListener('keydown', handleEscape, true);
    return () => window.removeEventListener('keydown', handleEscape, true);
  }, [request, busy, onCancel]);

  if (!request) return null;

  const isConfirmedTier = request.riskLevel === 'CONFIRMED' || request.riskLevel === 'RESTRICTED';

  const handleConfirm = async () => {
    if (busy || !request) return;
    setBusy(true);
    setErrorMsg(null);
    try {
      const result = await request.onConfirm();
      if (result !== false) {
        onCancel();
      }
    } catch (err: any) {
      const msg = err instanceof Error ? err.message : String(err || 'Action execution failed');
      setErrorMsg(msg);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-[60] bg-black/75 flex items-center justify-center p-4"
      role="dialog"
      aria-modal="true"
    >
      <div className="bg-slate-900 border border-slate-700 rounded-xl max-w-md w-full p-5 space-y-4 shadow-2xl">
        <div className="flex items-start justify-between gap-3 border-b border-slate-800 pb-3">
          <div className="flex items-center gap-2.5">
            {isConfirmedTier ? (
              <ShieldAlert className="w-5 h-5 text-amber-400 shrink-0" />
            ) : (
              <ShieldCheck className="w-5 h-5 text-emerald-400 shrink-0" />
            )}
            <div>
              <h3 className="text-sm font-bold text-white">{request.title}</h3>
              <div className="flex items-center gap-2 mt-0.5 text-[11px] font-mono">
                <span
                  className={`px-1.5 py-0.5 rounded font-bold ${
                    isConfirmedTier
                      ? 'bg-amber-500/20 text-amber-300 border border-amber-500/30'
                      : 'bg-blue-500/20 text-blue-300 border border-blue-500/30'
                  }`}
                >
                  {request.riskLevel}
                </span>
                <span className="text-slate-400">{request.actionName}</span>
              </div>
            </div>
          </div>
          <button
            onClick={onCancel}
            disabled={busy}
            className="p-1 rounded hover:bg-slate-800 text-slate-400 hover:text-white"
            aria-label="Cancel Confirmation"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="space-y-2.5 text-xs">
          {request.targetLabel && (
            <div className="p-2.5 rounded-lg bg-slate-950 border border-slate-800">
              <div className="text-[10px] uppercase text-slate-500 font-semibold">Target</div>
              <div className="font-mono text-slate-100 mt-0.5 break-all">{request.targetLabel}</div>
            </div>
          )}
          <p className="text-slate-300 leading-relaxed">{request.description}</p>
          <div className="text-[11px] text-slate-400">
            Execution is validated against ADR-021 risk policy and recorded append-only in AuditLog (ADR-044).
          </div>
          {errorMsg && (
            <div
              role="alert"
              className="p-2.5 rounded-lg bg-rose-500/15 border border-rose-500/40 text-rose-200 text-[11px] leading-relaxed"
            >
              {errorMsg}
            </div>
          )}
        </div>

        <div className="flex items-center justify-end gap-2 pt-2 border-t border-slate-800">
          <button
            onClick={onCancel}
            disabled={busy}
            className="px-3.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs font-medium text-slate-200"
          >
            Cancel
          </button>
          <button
            onClick={handleConfirm}
            disabled={busy}
            className={`px-3.5 py-1.5 rounded-lg text-xs font-semibold text-white transition ${
              isConfirmedTier
                ? 'bg-amber-600 hover:bg-amber-500'
                : 'bg-emerald-600 hover:bg-emerald-500'
            }`}
          >
            {busy ? 'Executing...' : request.confirmLabel || 'Confirm & Execute'}
          </button>
        </div>
      </div>
    </div>
  );
};

