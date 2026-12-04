import React from 'react';
import type { DocCheckResult, DocFinding } from '../../lib/governance';

const KIND_TITLE: Record<DocFinding['kind'], string> = {
  PATH_MISSING: 'Points to a file that does not exist',
  REPO_COUNT_MISMATCH: 'Repository count is out of date',
};

/** Read-only: the agent docs' checkable claims against the folders they describe. Nothing is changed here. */
export const DocCheckPanel: React.FC<{ result: DocCheckResult }> = ({ result }) => {
  const scanned = result.checks.reduce((n, c) => n + c.docs_checked.length, 0);

  return (
    <div className="space-y-4" data-testid="doc-check">
      <div className="text-[11px] text-slate-400">
        Checks the claims in agent docs (AGENTS.md, CLAUDE.md, README.md, INDEX.md) that can be verified: file links and
        paths, and repository counts. Prose is not judged. Nothing is changed by this view.
      </div>

      {result.checks.length === 0 && (
        <div className="text-[11px] text-amber-300">No agent docs found in this workspace or its repos.</div>
      )}

      {result.finding_count === 0 && result.checks.length > 0 && (
        <div className="text-[11px] text-emerald-300">
          No mismatches in {scanned} doc file{scanned === 1 ? '' : 's'}.
        </div>
      )}

      {result.checks
        .filter((c) => c.findings.length > 0)
        .map((c) => (
          <section key={c.folder} className="space-y-2" data-testid={`doc-check-${c.label}`}>
            <h3 className="text-[11px] font-semibold text-slate-300">
              {c.label} <span className="font-normal text-slate-500">· {c.folder}</span> ({c.findings.length})
            </h3>
            {c.findings.map((f, i) => (
              <div key={`${f.doc}:${f.line}:${f.claim}:${i}`} className="rounded-lg border border-amber-500/30 bg-amber-950/10 p-3 space-y-1">
                <div className="text-[11px] text-slate-400">
                  {f.doc}, line {f.line} · {KIND_TITLE[f.kind]}
                </div>
                <div className="font-mono text-xs text-slate-200 break-all">{f.claim}</div>
                <div className="text-[11px] text-slate-400">
                  Doc says: {f.expected}. Folder has: {f.actual}.
                </div>
              </div>
            ))}
          </section>
        ))}
    </div>
  );
};
