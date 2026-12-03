import React from 'react';

const HEALTH_COLORS: Record<string, string> = {
  HEALTHY: 'bg-emerald-500/15 text-emerald-400 border-emerald-500/30',
  WARNING: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
  CRITICAL: 'bg-rose-500/15 text-rose-400 border-rose-500/30',
  STOPPED: 'bg-slate-800 text-slate-400 border-slate-700',
  UNAVAILABLE: 'bg-rose-500/15 text-rose-400 border-rose-500/30',
  UNKNOWN: 'bg-slate-800 text-slate-400 border-slate-700',
};

function healthDotClass(status: string): string {
  if (status === 'HEALTHY') return 'bg-emerald-400';
  if (status === 'WARNING') return 'bg-amber-400';
  if (status === 'CRITICAL') return 'bg-rose-400';
  return 'bg-slate-400';
}

export const HealthBadge: React.FC<{ status: string }> = ({ status }) => (
  <span
    className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-medium border ${
      HEALTH_COLORS[status] || HEALTH_COLORS.UNKNOWN
    }`}
  >
    <span className={`w-1.5 h-1.5 rounded-full ${healthDotClass(status)}`} />
    {status}
  </span>
);

const REGISTRY_STATUS_COLORS: Record<string, string> = {
  REGISTERED: 'bg-blue-500/15 text-blue-300 border-blue-500/30',
  CANDIDATE: 'bg-purple-500/15 text-purple-300 border-purple-500/30',
  CHANGED: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
  UNAVAILABLE: 'bg-rose-500/15 text-rose-300 border-rose-500/30',
  ARCHIVED: 'bg-slate-800 text-slate-400 border-slate-700',
};

export const RegistryStatusBadge: React.FC<{ status: string }> = ({ status }) => (
  <span
    className={`px-2 py-0.5 rounded text-xs font-medium border ${
      REGISTRY_STATUS_COLORS[status] || REGISTRY_STATUS_COLORS.REGISTERED
    }`}
  >
    {status}
  </span>
);
