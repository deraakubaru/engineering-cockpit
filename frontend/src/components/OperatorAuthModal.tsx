import React, { useEffect, useState } from 'react';
import { KeyRound, ShieldAlert, ShieldCheck, X, Eye, EyeOff, Terminal, Trash2 } from 'lucide-react';
import { getStoredAuthToken, setStoredAuthToken, clearStoredAuthToken } from '../lib/api';

export interface OperatorAuthModalProps {
  isOpen: boolean;
  onClose: () => void;
  onTokenChanged?: (hasToken: boolean) => void;
}

export const OperatorAuthModal: React.FC<OperatorAuthModalProps> = ({
  isOpen,
  onClose,
  onTokenChanged,
}) => {
  const [tokenInput, setTokenInput] = useState('');
  const [showToken, setShowToken] = useState(false);
  const [hasExistingToken, setHasExistingToken] = useState(false);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);

  useEffect(() => {
    if (isOpen) {
      const existing = getStoredAuthToken();
      setHasExistingToken(!!existing);
      setTokenInput(existing || '');
      setStatusMessage(null);
    }
  }, [isOpen]);

  useEffect(() => {
    if (!isOpen) return;
    const handleEscape = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        onClose();
      }
    };
    window.addEventListener('keydown', handleEscape);
    return () => window.removeEventListener('keydown', handleEscape);
  }, [isOpen, onClose]);

  if (!isOpen) return null;

  const handleSave = () => {
    const trimmed = tokenInput.trim();
    if (!trimmed) {
      setStatusMessage('Token cannot be empty.');
      return;
    }
    setStoredAuthToken(trimmed);
    setHasExistingToken(true);
    setStatusMessage('Operator token saved to session storage.');
    onTokenChanged?.(true);
    setTimeout(() => {
      onClose();
    }, 500);
  };

  const handleClear = () => {
    clearStoredAuthToken();
    setTokenInput('');
    setHasExistingToken(false);
    setStatusMessage('Operator token cleared. Returned to read-only viewer mode.');
    onTokenChanged?.(false);
  };

  return (
    <div className="fixed inset-0 z-[60] flex items-center justify-center bg-black/70 backdrop-blur-sm p-4">
      <div className="w-full max-w-lg rounded-2xl bg-slate-900 border border-slate-700/80 shadow-2xl overflow-hidden animate-in fade-in zoom-in-95 duration-150">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-slate-800 px-6 py-4 bg-slate-950/60">
          <div className="flex items-center gap-3">
            <div className="w-9 h-9 rounded-xl bg-blue-600/20 border border-blue-500/40 flex items-center justify-center text-blue-400">
              <KeyRound className="w-5 h-5" />
            </div>
            <div>
              <h2 className="text-sm font-semibold text-slate-100 flex items-center gap-2">
                Operator Authentication
                {hasExistingToken ? (
                  <span className="text-[10px] px-2 py-0.5 rounded-full bg-emerald-500/15 text-emerald-300 border border-emerald-500/30 flex items-center gap-1">
                    <ShieldCheck className="w-3 h-3" /> Active
                  </span>
                ) : (
                  <span className="text-[10px] px-2 py-0.5 rounded-full bg-amber-500/15 text-amber-300 border border-amber-500/30 flex items-center gap-1">
                    <ShieldAlert className="w-3 h-3" /> Read-Only
                  </span>
                )}
              </h2>
              <p className="text-[11px] text-slate-400">
                Unlock mutative governance, sandbox actions, and baseline lifecycle operations
              </p>
            </div>
          </div>
          <button
            onClick={onClose}
            className="p-1.5 rounded-lg text-slate-400 hover:text-slate-200 hover:bg-slate-800 transition"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Body */}
        <div className="p-6 space-y-5 text-xs">
          <div className="space-y-2">
            <label className="block text-slate-300 font-medium">
              Local Operator Secret Key
            </label>
            <div className="relative">
              <input
                type={showToken ? 'text' : 'password'}
                value={tokenInput}
                onChange={(e) => {
                  setTokenInput(e.target.value);
                  setStatusMessage(null);
                }}
                placeholder="Paste operator token (from .cockpit_data/local_token)"
                className="w-full rounded-xl bg-slate-950 border border-slate-800 pl-3.5 pr-10 py-2.5 font-mono text-xs text-slate-100 focus:outline-none focus:border-blue-500 focus:ring-1 focus:ring-blue-500 transition"
              />
              <button
                type="button"
                onClick={() => setShowToken(!showToken)}
                className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-500 hover:text-slate-300"
              >
                {showToken ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
              </button>
            </div>
          </div>

          {/* Status Message */}
          {statusMessage && (
            <div className="p-2.5 rounded-lg bg-blue-500/10 border border-blue-500/20 text-blue-300 text-[11px]">
              {statusMessage}
            </div>
          )}

          {/* CLI Instructions */}
          <div className="rounded-xl bg-slate-950/80 border border-slate-800 p-3.5 space-y-2">
            <div className="flex items-center gap-2 text-slate-300 font-medium">
              <Terminal className="w-3.5 h-3.5 text-blue-400" />
              <span>How to retrieve your local operator key:</span>
            </div>
            <p className="text-[11px] text-slate-400">
              Run the following command in an interactive terminal inside your Cockpit environment:
            </p>
            <pre className="bg-slate-900 border border-slate-800 rounded-lg p-2 font-mono text-[11px] text-emerald-400 select-all overflow-x-auto">
              python -m app.cli auth show-token
            </pre>
            <p className="text-[10px] text-slate-500">
              Token is securely stored in browser <code className="text-slate-400">sessionStorage</code> and cleared when you close the tab. Never share or commit this token.
            </p>
          </div>
        </div>

        {/* Footer */}
        <div className="flex items-center justify-between border-t border-slate-800 px-6 py-4 bg-slate-950/40">
          <div>
            {hasExistingToken && (
              <button
                onClick={handleClear}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-rose-500/10 hover:bg-rose-500/20 text-rose-300 border border-rose-500/30 text-xs transition"
              >
                <Trash2 className="w-3.5 h-3.5" /> Clear Token
              </button>
            )}
          </div>
          <div className="flex items-center gap-2.5">
            <button
              onClick={onClose}
              className="px-4 py-2 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300 text-xs transition"
            >
              Cancel
            </button>
            <button
              onClick={handleSave}
              className="px-4 py-2 rounded-lg bg-blue-600 hover:bg-blue-500 text-white font-medium text-xs shadow-lg shadow-blue-500/20 transition"
            >
              Save & Unlock
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
