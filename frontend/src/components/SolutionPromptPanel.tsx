import React, { useEffect, useState } from 'react';
import { apiGet, describeApiError } from '../lib/api';
import { workTaskApi, type SolutionPromptInput } from '../lib/workTasks';
import type { ResourceItem } from '../shell/types';
import { RepoPicker } from './RepoPicker';

interface EvidenceDraft {
  label: string;
  text: string;
}

/** Build the prompt for an initial solution from the chosen repos, module, feature, constraints and evidence. */
export const SolutionPromptPanel: React.FC<{
  taskId: string;
  initialRepos?: string[];
  stage?: string;
  onAccepted?: () => void | Promise<void>;
}> = ({ taskId, initialRepos = [], stage, onAccepted }) => {
  const [accepting, setAccepting] = useState(false);
  const [acceptError, setAcceptError] = useState<string | null>(null);

  const accept = async () => {
    setAccepting(true);
    setAcceptError(null);
    try {
      await workTaskApi.acceptSolution(taskId);
      await onAccepted?.();
    } catch (err) {
      setAcceptError(describeApiError(err));
    } finally {
      setAccepting(false);
    }
  };

  const [repos, setRepos] = useState<ResourceItem[]>([]);
  const [picked, setPicked] = useState<string[]>(initialRepos);
  const [module, setModule] = useState('');
  const [feature, setFeature] = useState('');
  const [constraints, setConstraints] = useState('');
  const [evidence, setEvidence] = useState<EvidenceDraft[]>([]);
  const [prompt, setPrompt] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    apiGet<ResourceItem[]>('/registry/resources?category=REPOSITORY')
      .then(setRepos)
      .catch((err) => setError(describeApiError(err)));
  }, []);

  const build = async () => {
    setBusy(true);
    setError(null);
    setCopied(false);
    const body: SolutionPromptInput = { repo_names: picked, module, feature, constraints, evidence };
    try {
      const res = await workTaskApi.solutionPrompt(taskId, body);
      setPrompt(res.prompt);
    } catch (err) {
      setError(describeApiError(err));
    } finally {
      setBusy(false);
    }
  };

  const copy = async () => {
    if (!prompt) return;
    await navigator.clipboard.writeText(prompt);
    setCopied(true);
  };

  return (
    <section className="rounded-xl border border-slate-800 bg-slate-900/50 p-5 space-y-4" data-testid="solution-prompt">
      {stage === 'RECEIVED' && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-emerald-500/30 bg-emerald-950/20 p-3">
          <div className="text-[11px] text-emerald-200">
            Got a solution from the agent that works? Accepting it moves this task to Initial solution.
          </div>
          <button
            onClick={() => void accept()}
            disabled={accepting}
            className="px-3 py-1.5 rounded-md text-xs font-semibold bg-emerald-700 hover:bg-emerald-600 text-white disabled:opacity-40"
          >
            {accepting ? 'Accepting…' : 'Accept solution'}
          </button>
          {acceptError && (
            <div className="w-full text-[11px] text-rose-300" role="alert">
              {acceptError}
            </div>
          )}
        </div>
      )}

      <div>
        <h2 className="text-sm font-semibold text-slate-200">Build solution prompt</h2>
        <p className="text-[11px] text-slate-500 mt-1">
          The prompt is built from data already in Cockpit. You can edit the result before copying.
        </p>
      </div>

      <div className="space-y-2">
        <div className="text-[11px] font-semibold text-slate-300">Related repos</div>
        <RepoPicker repos={repos} selected={picked} onChange={setPicked} />
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
        <input
          aria-label="Module"
          placeholder="Module (for example: Export)"
          value={module}
          onChange={(e) => setModule(e.target.value)}
          className="bg-slate-900 border border-slate-700 rounded-md px-2.5 py-1.5 text-xs text-slate-200"
        />
        <input
          aria-label="Feature"
          placeholder="Feature (for example: CSV export)"
          value={feature}
          onChange={(e) => setFeature(e.target.value)}
          className="bg-slate-900 border border-slate-700 rounded-md px-2.5 py-1.5 text-xs text-slate-200"
        />
      </div>

      <textarea
        aria-label="Constraints"
        placeholder="Constraints: what must not change, limits, what was already tried"
        rows={3}
        value={constraints}
        onChange={(e) => setConstraints(e.target.value)}
        className="w-full bg-slate-900 border border-slate-700 rounded-md px-2.5 py-1.5 text-xs text-slate-200"
      />

      <div className="space-y-2">
        <div className="flex items-center justify-between">
          <div className="text-[11px] font-semibold text-slate-300">Evidence</div>
          <button
            onClick={() => setEvidence((cur) => [...cur, { label: '', text: '' }])}
            className="text-[11px] px-2 py-0.5 rounded bg-slate-800 hover:bg-slate-700 text-slate-200"
          >
            Add evidence
          </button>
        </div>
        {evidence.map((ev, i) => (
          <div key={i} className="rounded-md border border-slate-800 p-2 space-y-1.5">
            <div className="flex gap-2">
              <input
                aria-label={`Evidence title ${i + 1}`}
                placeholder="Title (for example: API request and response for export)"
                value={ev.label}
                onChange={(e) => setEvidence((cur) => cur.map((x, j) => (j === i ? { ...x, label: e.target.value } : x)))}
                className="flex-1 bg-slate-900 border border-slate-700 rounded-md px-2.5 py-1 text-xs text-slate-200"
              />
              <button
                onClick={() => setEvidence((cur) => cur.filter((_, j) => j !== i))}
                className="text-[11px] text-slate-400 hover:text-rose-300"
              >
                Remove
              </button>
            </div>
            <textarea
              aria-label={`Evidence body ${i + 1}`}
              placeholder="Paste the request and response here"
              rows={4}
              value={ev.text}
              onChange={(e) => setEvidence((cur) => cur.map((x, j) => (j === i ? { ...x, text: e.target.value } : x)))}
              className="w-full bg-slate-900 border border-slate-700 rounded-md px-2.5 py-1 text-xs text-slate-200 font-mono"
            />
          </div>
        ))}
      </div>

      <div className="flex items-center gap-3">
        <button
          onClick={() => void build()}
          disabled={busy}
          className="px-3 py-1.5 rounded-md text-xs font-semibold bg-blue-600 hover:bg-blue-500 text-white disabled:opacity-40"
        >
          {busy ? 'Building…' : 'Build prompt'}
        </button>
        {error && (
          <span className="text-[11px] text-rose-300" role="alert">
            {error}
          </span>
        )}
      </div>

      {prompt !== null && (
        <div className="space-y-2">
          <div className="flex items-center justify-between">
            <div className="text-[11px] font-semibold text-slate-300">Prompt (editable)</div>
            <button onClick={() => void copy()} className="text-[11px] px-2 py-0.5 rounded bg-slate-800 hover:bg-slate-700 text-slate-200">
              {copied ? 'Copied' : 'Copy'}
            </button>
          </div>
          <textarea
            aria-label="Solution prompt"
            rows={20}
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            className="w-full bg-slate-950 border border-slate-700 rounded-md px-3 py-2 text-xs text-slate-200 font-mono"
          />
        </div>
      )}
    </section>
  );
};
