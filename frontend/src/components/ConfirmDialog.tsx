import React, { useCallback, useState } from 'react';

export interface ConfirmOptions {
  title: string;
  message: string;
  confirmLabel?: string;
  danger?: boolean;
}

interface PendingConfirm extends ConfirmOptions {
  resolve: (answer: boolean) => void;
}

/**
 * In-app confirmation dialog, used instead of window.confirm.
 * `const { confirm, dialog } = useConfirm()`; `await confirm({...})` resolves to true or false.
 * Render `dialog` somewhere in the component's JSX.
 */
export function useConfirm() {
  const [pending, setPending] = useState<PendingConfirm | null>(null);

  const confirm = useCallback(
    (options: ConfirmOptions) => new Promise<boolean>((resolve) => setPending({ ...options, resolve })),
    [],
  );

  const answer = (value: boolean) => {
    pending?.resolve(value);
    setPending(null);
  };

  const dialog = pending ? (
    <div
      className="fixed inset-0 z-[60] flex items-center justify-center bg-black/60 p-4"
      role="alertdialog"
      aria-modal="true"
      aria-label={pending.title}
      onKeyDown={(e) => {
        if (e.key === 'Escape') answer(false);
      }}
    >
      <div className="w-full max-w-sm rounded-xl border border-slate-700 bg-slate-950 p-5 space-y-4 shadow-2xl">
        <h2 className="text-sm font-semibold text-slate-100">{pending.title}</h2>
        <p className="text-xs text-slate-300">{pending.message}</p>
        <div className="flex justify-end gap-2">
          <button onClick={() => answer(false)} className="px-3 py-1.5 rounded-md text-xs bg-slate-800 text-slate-300 hover:bg-slate-700">
            Cancel
          </button>
          <button
            onClick={() => answer(true)}
            autoFocus
            className={`px-3 py-1.5 rounded-md text-xs font-semibold text-white ${pending.danger ? 'bg-rose-600 hover:bg-rose-500' : 'bg-blue-600 hover:bg-blue-500'}`}
          >
            {pending.confirmLabel ?? 'Confirm'}
          </button>
        </div>
      </div>
    </div>
  ) : null;

  return { confirm, dialog };
}
