import React, { createContext, useContext, useMemo, useState } from 'react';

/**
 * A request from one page to open another with a preset (for example "open Logs filtered to this repo").
 * It lives beside the app, not in App's own state, so App stays free of page-specific hints.
 */
export type NavIntent =
  | { type: 'logs'; source?: string | null; level?: string | null; subTab?: 'LOGS' | 'EVENTS' }
  | { type: 'quality'; repo: string }
  | null;

interface NavIntentValue {
  intent: NavIntent;
  setIntent: (intent: NavIntent) => void;
}

const NavIntentContext = createContext<NavIntentValue | null>(null);

export const NavIntentProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [intent, setIntent] = useState<NavIntent>(null);
  const value = useMemo(() => ({ intent, setIntent }), [intent]);
  return <NavIntentContext.Provider value={value}>{children}</NavIntentContext.Provider>;
};

export function useNavIntent(): NavIntentValue {
  const ctx = useContext(NavIntentContext);
  if (!ctx) throw new Error('useNavIntent must be used inside NavIntentProvider');
  return ctx;
}
