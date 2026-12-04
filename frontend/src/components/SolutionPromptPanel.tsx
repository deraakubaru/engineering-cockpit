import React, { useEffect, useState } from 'react';
import { apiGet, describeApiError } from '../lib/api';
import { workTaskApi, type SolutionPromptInput } from '../lib/workTasks';
import type { ResourceItem } from '../shell/types';

interface EvidenceDraft {
  label: string;
  text: string;
}

/** Build the prompt for an initial solution from the chosen repos, module, feature, constraints and evidence. */
export const SolutionPromptPanel: React.FC<{ taskId: string }> = ({ taskId }) => {
  const [repos, setRepos] = useState<ResourceItem[]>([]);
  const [picked, setPicked] = useState<string[]>([]);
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

  const toggleRepo = (name: string) =>
    setPicked((cur) => (cur.includes(name) ? cur.filter((n) => n !== name) : [...cur, name]));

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
      <div>
        <h2 className="text-sm font-semibold text-slate-200">Susun prompt solusi</h2>
        <p className="text-[11px] text-slate-500 mt-1">
          Prompt disusun dari data yang sudah ada di Cockpit. Kamu bisa mengedit hasilnya sebelum disalin.
        </p>
      </div>

      <div className="space-y-2">
        <div className="text-[11px] font-semibold text-slate-300">Repo terkait</div>
        <div className="flex flex-wrap gap-2">
          {repos.map((r) => (
            <label key={r.id} className="flex items-center gap-1.5 text-xs text-slate-300">
              <input type="checkbox" checked={picked.includes(r.canonical_name)} onChange={() => toggleRepo(r.canonical_name)} />
              {r.canonical_name}
            </label>
          ))}
          {repos.length === 0 && <span className="text-xs text-slate-500">Belum ada repo terdaftar.</span>}
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
        <input
          aria-label="Modul"
          placeholder="Modul (misalnya: Export)"
          value={module}
          onChange={(e) => setModule(e.target.value)}
          className="bg-slate-900 border border-slate-700 rounded-md px-2.5 py-1.5 text-xs text-slate-200"
        />
        <input
          aria-label="Fitur"
          placeholder="Fitur (misalnya: Export CSV)"
          value={feature}
          onChange={(e) => setFeature(e.target.value)}
          className="bg-slate-900 border border-slate-700 rounded-md px-2.5 py-1.5 text-xs text-slate-200"
        />
      </div>

      <textarea
        aria-label="Kendala"
        placeholder="Kendala: apa yang tidak boleh diubah, batasan, hal yang sudah dicoba"
        rows={3}
        value={constraints}
        onChange={(e) => setConstraints(e.target.value)}
        className="w-full bg-slate-900 border border-slate-700 rounded-md px-2.5 py-1.5 text-xs text-slate-200"
      />

      <div className="space-y-2">
        <div className="flex items-center justify-between">
          <div className="text-[11px] font-semibold text-slate-300">Bukti</div>
          <button
            onClick={() => setEvidence((cur) => [...cur, { label: '', text: '' }])}
            className="text-[11px] px-2 py-0.5 rounded bg-slate-800 hover:bg-slate-700 text-slate-200"
          >
            Tambah bukti
          </button>
        </div>
        {evidence.map((ev, i) => (
          <div key={i} className="rounded-md border border-slate-800 p-2 space-y-1.5">
            <div className="flex gap-2">
              <input
                aria-label={`Judul bukti ${i + 1}`}
                placeholder="Judul (misalnya: Request dan response API export)"
                value={ev.label}
                onChange={(e) => setEvidence((cur) => cur.map((x, j) => (j === i ? { ...x, label: e.target.value } : x)))}
                className="flex-1 bg-slate-900 border border-slate-700 rounded-md px-2.5 py-1 text-xs text-slate-200"
              />
              <button
                onClick={() => setEvidence((cur) => cur.filter((_, j) => j !== i))}
                className="text-[11px] text-slate-400 hover:text-rose-300"
              >
                Hapus
              </button>
            </div>
            <textarea
              aria-label={`Isi bukti ${i + 1}`}
              placeholder="Tempel request dan response di sini"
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
          {busy ? 'Menyusun…' : 'Susun prompt'}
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
            <div className="text-[11px] font-semibold text-slate-300">Prompt (bisa diedit)</div>
            <button onClick={() => void copy()} className="text-[11px] px-2 py-0.5 rounded bg-slate-800 hover:bg-slate-700 text-slate-200">
              {copied ? 'Tersalin' : 'Salin'}
            </button>
          </div>
          <textarea
            aria-label="Prompt solusi"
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
