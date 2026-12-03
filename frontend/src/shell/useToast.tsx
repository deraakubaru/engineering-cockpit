import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Sparkles } from 'lucide-react';
import type { ShowToast, ToastKind } from './types';

const TOAST_MS = 4500;

/**
 * Single toast slot. `showToast` is referentially stable, so children may list it
 * in effect dependencies without re-running those effects on every App render.
 * A newer toast replaces the current one and restarts the hide timer.
 */
export function useToast(): { toast: { text: string; kind: ToastKind } | null; showToast: ShowToast } {
  const [toast, setToast] = useState<{ text: string; kind: ToastKind } | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const showToast = useCallback<ShowToast>((text, kind = 'info') => {
    setToast({ text, kind });
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => setToast(null), TOAST_MS);
  }, []);

  useEffect(
    () => () => {
      if (timer.current) clearTimeout(timer.current);
    },
    [],
  );

  return { toast, showToast };
}

export const ToastBanner: React.FC<{ toast: { text: string; kind: ToastKind } | null }> = ({ toast }) => {
  if (!toast) return null;
  return (
    <div
      role="status"
      className={`fixed bottom-5 right-5 z-[70] px-4 py-3 rounded-xl border shadow-xl text-xs font-medium flex items-center gap-2.5 max-w-md ${
        toast.kind === 'error'
          ? 'bg-rose-950/95 border-rose-500/50 text-rose-200'
          : toast.kind === 'warn'
          ? 'bg-amber-950/95 border-amber-500/50 text-amber-200'
          : 'bg-slate-900/95 border-blue-500/50 text-blue-100'
      }`}
    >
      <Sparkles className="w-4 h-4 shrink-0 text-blue-400" />
      <span>{toast.text}</span>
    </div>
  );
};
