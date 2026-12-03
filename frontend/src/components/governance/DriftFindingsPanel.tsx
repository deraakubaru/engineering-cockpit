import React, { useMemo, useState } from 'react';
import { ChevronDown, ChevronRight } from 'lucide-react';
import { SEVERITIES, type DriftFinding, type Severity, type UnifiedDrift } from '../../lib/governance';

export const PAGE_SIZE = 50;

export const SEVERITY_CLASS: Record<Severity, string> = {
  CRITICAL: 'bg-rose-600/25 text-rose-200 border-rose-500/40',
  HIGH: 'bg-orange-500/15 text-orange-300 border-orange-500/30',
  MEDIUM: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
  LOW: 'bg-sky-500/15 text-sky-300 border-sky-500/30',
  INFO: 'bg-slate-800 text-slate-400 border-slate-700',
};

const STATUS_TONE: Record<string, string> = {
  IN_SYNC: 'text-emerald-300',
  NO_CONFIRMED_DRIFT: 'text-emerald-300',
  DRIFT_DETECTED: 'text-amber-300',
  COMPLETE: 'text-emerald-300',
  SUCCESS: 'text-emerald-300',
  PARTIAL: 'text-amber-300',
  PARTIAL_SUCCESS: 'text-amber-300',
  DEGRADED: 'text-rose-300',
  FAILED: 'text-rose-300',
};

const Select: React.FC<{
  label: string;
  value: string;
  options: string[];
  onChange: (v: string) => void;
}> = ({ label, value, options, onChange }) => (
  <label className="flex items-center gap-1.5 text-[11px] text-slate-400">
    {label}
    <select
      aria-label={label}
      value={value}
      onChange={(e) => onChange(e.target.value)}
      className="bg-slate-900 border border-slate-700 rounded-md px-2 py-1 text-xs text-slate-200"
    >
      <option value="">All</option>
      {options.map((o) => (
        <option key={o} value={o}>
          {o}
        </option>
      ))}
    </select>
  </label>
);

const FindingRow: React.FC<{ f: DriftFinding }> = ({ f }) => {
  const [open, setOpen] = useState(false);
  const src = f.provenance?.source_file_rel;
  return (
    <>
      <tr className="hover:bg-slate-800/40 cursor-pointer" onClick={() => setOpen(!open)}>
        <td className="py-2 px-3 text-slate-500">
          {open ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronRight className="w-3.5 h-3.5" />}
        </td>
        <td className="py-2 px-3">
          <span className={`px-1.5 py-0.5 rounded border text-[10px] font-semibold ${SEVERITY_CLASS[f.severity]}`}>
            {f.severity}
          </span>
        </td>
        <td className="py-2 px-3 text-slate-400 text-[11px]">{f.domain}</td>
        <td className="py-2 px-3 text-slate-200">{f.title}</td>
        <td className="py-2 px-3 text-slate-400 text-[11px]">{f.resource_canonical_name ?? '—'}</td>
        <td className="py-2 px-3 text-slate-500 text-[11px]">{f.confidence}</td>
      </tr>
      {open && (
        <tr className="bg-slate-950/60">
          <td />
          <td colSpan={5} className="py-3 px-3 text-[11px] text-slate-300 space-y-1.5">
            <div>{f.message}</div>
            {f.review_recommendation && <div className="text-slate-400">Recommendation: {f.review_recommendation}</div>}
            <div className="font-mono text-[10px] text-slate-500">
              {f.classification_code}
              {src ? ` · ${src}${f.provenance?.line_start ? `:${f.provenance.line_start}` : ''}` : ''}
            </div>
            {(f.expected_state || f.observed_state) && (
              <div className="grid grid-cols-2 gap-2">
                <pre className="p-2 rounded bg-slate-900 border border-slate-800 overflow-auto max-h-40">
                  expected: {JSON.stringify(f.expected_state, null, 1)}
                </pre>
                <pre className="p-2 rounded bg-slate-900 border border-slate-800 overflow-auto max-h-40">
                  observed: {JSON.stringify(f.observed_state, null, 1)}
                </pre>
              </div>
            )}
          </td>
        </tr>
      )}
    </>
  );
};

/** Unified cross-domain drift report (H2.4) with client-side filtering and paging. */
export const DriftFindingsPanel: React.FC<{ drift: UnifiedDrift }> = ({ drift }) => {
  const [severity, setSeverity] = useState('');
  const [domain, setDomain] = useState('');
  const [confidence, setConfidence] = useState('');
  const [query, setQuery] = useState('');
  const [page, setPage] = useState(0);

  const domains = useMemo(() => Object.keys(drift.domain_findings_breakdown), [drift]);
  const confidences = useMemo(() => Array.from(new Set(drift.findings.map((f) => f.confidence))).sort(), [drift]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    const rank = (s: Severity) => SEVERITIES.indexOf(s);
    return drift.findings
      .filter(
        (f) =>
          (!severity || f.severity === severity) &&
          (!domain || f.domain === domain) &&
          (!confidence || f.confidence === confidence) &&
          (!q ||
            f.title.toLowerCase().includes(q) ||
            (f.resource_canonical_name ?? '').toLowerCase().includes(q) ||
            f.classification_code.toLowerCase().includes(q)),
      )
      .sort((a, b) => rank(a.severity) - rank(b.severity));
  }, [drift, severity, domain, confidence, query]);

  const pages = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE));
  const current = Math.min(page, pages - 1);
  const visible = filtered.slice(current * PAGE_SIZE, (current + 1) * PAGE_SIZE);
  const setFilter = (fn: (v: string) => void) => (v: string) => {
    fn(v);
    setPage(0);
  };
  const gs = drift.governance_status;

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-3">
        <div className="p-3 rounded-xl border border-slate-800 bg-slate-900/60 text-xs space-y-1">
          <div className="text-[11px] text-slate-400">Governance status</div>
          <div className={`font-bold ${STATUS_TONE[gs.contract_status] ?? 'text-slate-200'}`}>{gs.contract_status}</div>
          <div className="text-slate-400">
            Audit completeness:{' '}
            <span className={STATUS_TONE[gs.audit_completeness] ?? 'text-slate-200'}>{gs.audit_completeness}</span>
          </div>
          <div className="text-slate-400">Unverified findings: {gs.unverified_findings_count}</div>
        </div>
        <div className="p-3 rounded-xl border border-slate-800 bg-slate-900/60 text-xs space-y-1">
          <div className="text-[11px] text-slate-400">Extractors</div>
          {Object.entries(drift.extractor_execution).map(([name, ex]) => (
            <div key={name} className="flex justify-between gap-2">
              <span className="text-slate-300">{name}</span>
              <span className={STATUS_TONE[ex.execution_status] ?? 'text-slate-300'} title={ex.error ?? undefined}>
                {ex.execution_status} · {ex.completeness}
              </span>
            </div>
          ))}
        </div>
        <div className="p-3 rounded-xl border border-slate-800 bg-slate-900/60 text-xs space-y-1.5">
          <div className="text-[11px] text-slate-400">{drift.total_findings_count} findings by severity</div>
          <div className="flex flex-wrap gap-1.5">
            {SEVERITIES.map((s) => (
              <button
                key={s}
                onClick={() => setFilter(setSeverity)(severity === s ? '' : s)}
                className={`px-2 py-0.5 rounded border text-[11px] ${SEVERITY_CLASS[s]} ${
                  severity === s ? 'ring-1 ring-white/40' : ''
                }`}
              >
                {s} {drift.severity_breakdown[s] ?? 0}
              </button>
            ))}
          </div>
          <div className="text-[10px] font-mono text-slate-500 truncate" title={drift.unified_evidence_digest}>
            evidence {drift.unified_evidence_digest.slice(0, 16)}…
          </div>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-3">
        <Select label="Severity" value={severity} options={SEVERITIES} onChange={setFilter(setSeverity)} />
        <Select label="Domain" value={domain} options={domains} onChange={setFilter(setDomain)} />
        <Select label="Confidence" value={confidence} options={confidences} onChange={setFilter(setConfidence)} />
        <input
          value={query}
          onChange={(e) => setFilter(setQuery)(e.target.value)}
          placeholder="Search title, resource, code…"
          className="flex-1 min-w-48 bg-slate-900 border border-slate-700 rounded-md px-2.5 py-1 text-xs text-slate-200"
        />
        <span className="text-[11px] text-slate-400" data-testid="drift-count">
          {filtered.length} shown
        </span>
      </div>

      <div className="rounded-xl border border-slate-800 bg-slate-900/50 overflow-hidden">
        <table className="w-full text-left text-xs">
          <thead>
            <tr className="text-[11px] uppercase text-slate-400 bg-slate-900/90 border-b border-slate-800">
              <th className="w-6" />
              <th className="py-2 px-3">Severity</th>
              <th className="py-2 px-3">Domain</th>
              <th className="py-2 px-3">Finding</th>
              <th className="py-2 px-3">Resource</th>
              <th className="py-2 px-3">Confidence</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-800/70">
            {visible.map((f) => (
              <FindingRow key={f.finding_urn} f={f} />
            ))}
            {!visible.length && (
              <tr>
                <td colSpan={6} className="py-6 text-center text-slate-500">
                  No findings match these filters.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {pages > 1 && (
        <div className="flex items-center justify-end gap-2 text-xs text-slate-400">
          <button
            disabled={current === 0}
            onClick={() => setPage(current - 1)}
            className="px-2.5 py-1 rounded bg-slate-800 disabled:opacity-40"
          >
            Prev
          </button>
          <span>
            Page {current + 1} / {pages}
          </span>
          <button
            disabled={current >= pages - 1}
            onClick={() => setPage(current + 1)}
            className="px-2.5 py-1 rounded bg-slate-800 disabled:opacity-40"
          >
            Next
          </button>
        </div>
      )}
    </div>
  );
};
