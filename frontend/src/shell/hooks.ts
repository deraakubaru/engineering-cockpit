import { useEffect, useRef, useState, type RefObject } from 'react';
import { API_BASE, apiGet, getStoredAuthToken } from '../lib/api';
import type { NavDomain, ShowToast } from './types';

// ---------------------------------------------------------------------------
// URL state (ADR-004): domain / workspace / registry category survive reloads
// ---------------------------------------------------------------------------

const ALLOWED_URL_DOMAINS: NavDomain[] = [
  'OVERVIEW',
  'WORKSPACES',
  'REGISTRY',
  'RUNTIME',
  'OBSERVABILITY',
  'LOGS',
  'QUALITY',
  'AGENTS',
  'SESSIONS',
  'GOVERNANCE',
  'AUDIT',
  'SETTINGS',
];

export function getInitialUrlState(): { domain: NavDomain; ws: string | null; cat: string } {
  if (typeof window === 'undefined') {
    return { domain: 'OVERVIEW', ws: null, cat: 'ALL' };
  }
  const params = new URLSearchParams(window.location.search);
  const rawDom = (params.get('domain') || 'OVERVIEW').toUpperCase() as NavDomain;
  const domain = ALLOWED_URL_DOMAINS.includes(rawDom) ? rawDom : 'OVERVIEW';
  const ws = params.get('ws') || null;
  const cat = params.get('cat') || 'ALL';
  return { domain, ws, cat };
}

export function useUrlSync(activeDomain: NavDomain, selectedWorkspaceId: string | null, activeCategory: string): void {
  useEffect(() => {
    const params = new URLSearchParams();
    if (activeDomain !== 'OVERVIEW' && activeDomain !== 'RESOURCE_DETAIL') {
      params.set('domain', activeDomain);
    }
    if (selectedWorkspaceId) {
      params.set('ws', selectedWorkspaceId);
    }
    if (activeDomain === 'REGISTRY' && activeCategory !== 'ALL') {
      params.set('cat', activeCategory);
    }
    const qs = params.toString();
    window.history.replaceState(null, '', `${window.location.pathname}${qs ? `?${qs}` : ''}`);
  }, [activeDomain, selectedWorkspaceId, activeCategory]);
}

// ---------------------------------------------------------------------------
// Operator auth (ADR-060): dialog state + reaction to api.ts auth events
// ---------------------------------------------------------------------------

export function useOperatorAuth(showToast: ShowToast) {
  const [isAuthModalOpen, setIsAuthModalOpen] = useState<boolean>(false);
  const [hasOperatorToken, setHasOperatorToken] = useState<boolean>(() => !!getStoredAuthToken());

  useEffect(() => {
    const handleAuthRequired = () => {
      setIsAuthModalOpen(true);
      showToast('Operator key required for mutative operations.', 'warn');
    };
    const handleAuthChanged = (e: Event) => {
      setHasOperatorToken(!!(e as CustomEvent<{ hasToken?: boolean }>).detail?.hasToken);
    };
    window.addEventListener('cockpit:auth_required', handleAuthRequired);
    window.addEventListener('cockpit:auth_changed', handleAuthChanged);
    return () => {
      window.removeEventListener('cockpit:auth_required', handleAuthRequired);
      window.removeEventListener('cockpit:auth_changed', handleAuthChanged);
    };
  }, [showToast]);

  return {
    isAuthModalOpen,
    openAuthModal: () => setIsAuthModalOpen(true),
    closeAuthModal: () => setIsAuthModalOpen(false),
    hasOperatorToken,
    setHasOperatorToken,
  };
}

// ---------------------------------------------------------------------------
// Unified global search (ADR-046), debounced
// ---------------------------------------------------------------------------

export function useGlobalSearch(selectedWorkspaceId: string | null) {
  const [text, setText] = useState<string>('');
  const [results, setResults] = useState<any | null>(null);

  useEffect(() => {
    if (!text.trim()) {
      setResults(null);
      return;
    }
    const timer = setTimeout(async () => {
      try {
        const wsParam = selectedWorkspaceId ? `&workspace_id=${selectedWorkspaceId}` : '';
        setResults(await apiGet<any>(`/search?q=${encodeURIComponent(text)}${wsParam}`));
      } catch {
        // Search is best-effort; keep the previous results.
      }
    }, 220);
    return () => clearTimeout(timer);
  }, [text, selectedWorkspaceId]);

  return {
    text,
    setText,
    results,
    /** Close the dropdown but keep the typed text (Escape). */
    dismissResults: () => setResults(null),
    /** Clear the input and the dropdown (after picking a result). */
    clear: () => {
      setText('');
      setResults(null);
    },
  };
}

// ---------------------------------------------------------------------------
// Telemetry SSE (ADR-047): patches overview counters in place
// ---------------------------------------------------------------------------

export function useTelemetryStream(onTelemetry: (data: any) => void): boolean {
  const [connected, setConnected] = useState<boolean>(false);
  const handler = useRef(onTelemetry);
  handler.current = onTelemetry;

  useEffect(() => {
    let es: EventSource | null = null;
    try {
      es = new EventSource(`${API_BASE}/stream/events`);
      es.onopen = () => setConnected(true);
      es.onmessage = (evt) => {
        setConnected(true);
        try {
          handler.current(JSON.parse(evt.data));
        } catch {
          // ignore malformed frames
        }
      };
      es.onerror = () => setConnected(false);
    } catch {
      setConnected(false);
    }
    return () => {
      if (es) es.close();
    };
  }, []);

  return connected;
}

/** Merge a telemetry frame into the overview payload (no-op until overview has loaded). */
export function applyTelemetryToOverview(prev: any, data: any): any {
  if (!prev) return prev;
  return {
    ...prev,
    counts: {
      ...prev.counts,
      open_alerts: data.open_alerts ?? prev.counts.open_alerts,
    },
    host_resources: {
      ...prev.host_resources,
      cpu: { ...prev.host_resources.cpu, percent: data.cpu_percent ?? prev.host_resources.cpu.percent },
      memory: {
        ...prev.host_resources.memory,
        percent: data.memory_percent ?? prev.host_resources.memory.percent,
        available_gb: data.available_gb ?? prev.host_resources.memory.available_gb,
      },
    },
  };
}

// ---------------------------------------------------------------------------
// Keyboard shortcuts: Ctrl/Cmd+K focuses search, Escape dismisses overlays
// ---------------------------------------------------------------------------

export function useKeyboardShortcuts(
  searchInputRef: RefObject<HTMLInputElement>,
  onEscape: () => void,
): void {
  const escape = useRef(onEscape);
  escape.current = onEscape;

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        searchInputRef.current?.focus();
        searchInputRef.current?.select();
      } else if (e.key === 'Escape') {
        escape.current();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [searchInputRef]);
}
