import React, { useEffect, useState } from 'react';
import { ArrowLeft } from 'lucide-react';
import { describeApiError } from '../lib/api';
import { stageLabel, workTaskApi, type WorkTask } from '../lib/workTasks';
import { SolutionPromptPanel } from './SolutionPromptPanel';

/** One task on its own page: details, stage, and history. Sections for solution, branches and tests come next. */
export const WorkTaskDetail: React.FC<{ taskId: string; onBack: () => void }> = ({ taskId, onBack }) => {
  const [task, setTask] = useState<WorkTask | null>(null);
  const [stages, setStages] = useState<string[]>([]);
  const [draft, setDraft] = useState({ title: '', reference: '', description: '' });
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);
  const [editing, setEditing] = useState(false);

  const load = async () => {
    try {
      const t = await workTaskApi.get(taskId);
      setTask(t);
      setDraft({ title: t.title, reference: t.reference ?? '', description: t.description });
      setError(null);
      const list = await workTaskApi.list(true);
      setStages(list.stages);
    } catch (err) {
      setError(describeApiError(err));
    }
  };

  useEffect(() => {
    void load();
    // Reload when the operator opens a different task.
  }, [taskId]);

  const save = async () => {
    setBusy(true);
    setSaved(false);
    try {
      const t = await workTaskApi.update(taskId, { title: draft.title, reference: draft.reference, description: draft.description });
      setTask(t);
      setSaved(true);
      setEditing(false);
    } catch (err) {
      setError(describeApiError(err));
    } finally {
      setBusy(false);
    }
  };

  const move = async (target: string) => {
    setBusy(true);
    try {
      setTask(await workTaskApi.changeStage(taskId, target));
    } catch (err) {
      setError(describeApiError(err));
    } finally {
      setBusy(false);
    }
  };

  const dirty = task !== null && (draft.title !== task.title || draft.reference !== (task.reference ?? '') || draft.description !== task.description);

  return (
    <div className="space-y-5" data-testid="work-task-detail">
      <button onClick={onBack} className="inline-flex items-center gap-1.5 text-xs text-slate-400 hover:text-slate-200">
        <ArrowLeft className="w-3.5 h-3.5" /> Kembali ke Workin&apos;
      </button>

      {error && (
        <div className="text-xs text-rose-300" role="alert">
          {error}
        </div>
      )}
      {!task && !error && <div className="text-xs text-slate-500">Memuat task…</div>}

      {task && (
        <>
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="space-y-1 min-w-0">
              <div className="text-[11px] text-slate-400 font-mono">{task.reference ?? 'tanpa referensi'}</div>
              <h1 className="text-xl font-bold text-slate-100">{task.title}</h1>
              <div className="text-xs text-slate-400">
                Tahap {task.stage_index + 1} dari {task.stage_count}: <span className="text-slate-200">{stageLabel(task.stage)}</span>
              </div>
            </div>
            <button
              onClick={() => setEditing(true)}
              className="px-3 py-1.5 rounded-md text-xs font-semibold bg-slate-800 hover:bg-slate-700 text-slate-100 shrink-0"
            >
              Perbarui task
            </button>
          </div>

          <div className="flex gap-1" aria-label="Progres tahap">
            {stages.map((s, i) => (
              <div
                key={s}
                title={stageLabel(s)}
                className={`h-1.5 flex-1 rounded ${i <= task.stage_index ? 'bg-emerald-500' : 'bg-slate-800'}`}
              />
            ))}
          </div>

          <section className="rounded-xl border border-slate-800 bg-slate-900/50 p-5 space-y-3">
            <h2 className="text-sm font-semibold text-slate-200">Langkah berikutnya</h2>
            <p className="text-xs text-slate-400">{task.next_step}</p>
            <div className="flex flex-wrap gap-2">
              {stages[task.stage_index - 1] && (
                <button
                  onClick={() => void move(stages[task.stage_index - 1])}
                  disabled={busy}
                  className="px-3 py-1.5 rounded-md text-xs bg-slate-800 hover:bg-slate-700 text-slate-200 disabled:opacity-40"
                >
                  Kembali ke {stageLabel(stages[task.stage_index - 1])}
                </button>
              )}
              {stages[task.stage_index + 1] && (
                <button
                  onClick={() => void move(stages[task.stage_index + 1])}
                  disabled={busy}
                  className="px-3 py-1.5 rounded-md text-xs font-semibold bg-emerald-700 hover:bg-emerald-600 text-white disabled:opacity-40"
                >
                  Lanjut: {stageLabel(stages[task.stage_index + 1])}
                </button>
              )}
            </div>
          </section>


          <section className="rounded-xl border border-slate-800 bg-slate-900/50 p-5 space-y-2">
            <h2 className="text-sm font-semibold text-slate-200">Riwayat tahap</h2>
            {task.history.length === 0 ? (
              <div className="text-xs text-slate-500">Belum ada perpindahan tahap.</div>
            ) : (
              <ul className="space-y-1">
                {task.history.map((h, i) => (
                  <li key={i} className="text-[11px] text-slate-400">
                    {new Date(h.at).toLocaleString()} · {stageLabel(h.from)} → {stageLabel(h.to)}
                  </li>
                ))}
              </ul>
            )}
          </section>

          {editing && (
            <div
              className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4"
              role="dialog"
              aria-modal="true"
              aria-label="Perbarui task"
              onKeyDown={(e) => {
                if (e.key === 'Escape') setEditing(false);
              }}
            >
              <div className="w-full max-w-2xl rounded-xl border border-slate-700 bg-slate-950 p-5 space-y-3 shadow-2xl">
                <div className="flex items-center justify-between">
                  <h2 className="text-sm font-semibold text-slate-100">Perbarui task</h2>
                  <button onClick={() => setEditing(false)} className="text-xs text-slate-400 hover:text-slate-200">
                    Tutup
                  </button>
                </div>
                <input
                  aria-label="Judul task"
                  value={draft.title}
                  onChange={(e) => setDraft({ ...draft, title: e.target.value })}
                  className="w-full bg-slate-900 border border-slate-700 rounded-md px-2.5 py-1.5 text-xs text-slate-200"
                />
                <input
                  aria-label="Nomor referensi"
                  value={draft.reference}
                  onChange={(e) => setDraft({ ...draft, reference: e.target.value })}
                  className="w-full bg-slate-900 border border-slate-700 rounded-md px-2.5 py-1.5 text-xs text-slate-200"
                  placeholder="Nomor referensi dari sistem luar"
                />
                <textarea
                  aria-label="Deskripsi task"
                  rows={14}
                  value={draft.description}
                  onChange={(e) => setDraft({ ...draft, description: e.target.value })}
                  className="w-full bg-slate-900 border border-slate-700 rounded-md px-2.5 py-1.5 text-xs text-slate-200 font-mono"
                />
                <div className="flex items-center justify-end gap-2">
                  <button onClick={() => setEditing(false)} className="px-3 py-1.5 rounded-md text-xs bg-slate-800 text-slate-300">
                    Batal
                  </button>
                  <button
                    onClick={() => void save()}
                    disabled={!dirty || busy || !draft.title.trim()}
                    className="px-3 py-1.5 rounded-md text-xs font-semibold bg-blue-600 hover:bg-blue-500 text-white disabled:opacity-40"
                  >
                    Simpan perubahan
                  </button>
                </div>
              </div>
            </div>
          )}

          <SolutionPromptPanel taskId={taskId} />

          {['Branch dan repo', 'Test case', 'Laporan'].map((name) => (
            <section key={name} className="rounded-xl border border-dashed border-slate-700 p-5">
              <div className="flex items-center justify-between">
                <h2 className="text-sm font-semibold text-slate-400">{name}</h2>
                <span className="text-[10px] uppercase tracking-wider text-slate-500">akan dibahas</span>
              </div>
            </section>
          ))}
        </>
      )}
    </div>
  );
};
