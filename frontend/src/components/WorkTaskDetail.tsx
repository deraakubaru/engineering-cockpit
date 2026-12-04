import React, { useEffect, useState } from 'react';
import { ArrowLeft } from 'lucide-react';
import { describeApiError } from '../lib/api';
import { stageLabel, workTaskApi, type TaskLinks, type WorkTask } from '../lib/workTasks';
import { TaskLinksFields } from './TaskLinksFields';
import { SolutionPromptPanel } from './SolutionPromptPanel';

/** One task on its own page: details, stage, and history. Sections for solution, branches and tests come next. */
export const WorkTaskDetail: React.FC<{ taskId: string; onBack: () => void }> = ({ taskId, onBack }) => {
  const [task, setTask] = useState<WorkTask | null>(null);
  const [stages, setStages] = useState<string[]>([]);
  const [draft, setDraft] = useState({ title: '', reference: '', description: '' });
  const [links, setLinks] = useState<TaskLinks>({ workspace_id: null, repo_names: [], planned_repos: [] });
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);
  const [editing, setEditing] = useState(false);

  const load = async () => {
    try {
      const t = await workTaskApi.get(taskId);
      setTask(t);
      setDraft({ title: t.title, reference: t.reference ?? '', description: t.description });
      setLinks({ workspace_id: t.workspace_id, repo_names: t.repo_names, planned_repos: t.planned_repos });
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
      const t = await workTaskApi.update(taskId, { title: draft.title, reference: draft.reference, description: draft.description, ...links });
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
        <ArrowLeft className="w-3.5 h-3.5" /> Back to Workin&apos;
      </button>

      {error && (
        <div className="text-xs text-rose-300" role="alert">
          {error}
        </div>
      )}
      {!task && !error && <div className="text-xs text-slate-500">Loading task…</div>}

      {task && (
        <>
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="space-y-1 min-w-0">
              <div className="text-[11px] text-slate-400 font-mono">{task.reference ?? 'no reference'}</div>
              <h1 className="text-xl font-bold text-slate-100">{task.title}</h1>
              <div className="text-xs text-slate-400">
                Stage {task.stage_index + 1} of {task.stage_count}: <span className="text-slate-200">{stageLabel(task.stage)}</span>
              </div>
            </div>
            <button
              onClick={() => setEditing(true)}
              className="px-3 py-1.5 rounded-md text-xs font-semibold bg-slate-800 hover:bg-slate-700 text-slate-100 shrink-0"
            >
              Edit task
            </button>
          </div>

          <div className="flex gap-1" aria-label="Stage progress">
            {stages.map((s, i) => (
              <div
                key={s}
                title={stageLabel(s)}
                className={`h-1.5 flex-1 rounded ${i <= task.stage_index ? 'bg-emerald-500' : 'bg-slate-800'}`}
              />
            ))}
          </div>

          <section className="rounded-xl border border-slate-800 bg-slate-900/50 p-5 space-y-3">
            <h2 className="text-sm font-semibold text-slate-200">Next step</h2>
            <p className="text-xs text-slate-400">{task.next_step}</p>
            <div className="flex flex-wrap gap-2">
              {stages[task.stage_index - 1] && (
                <button
                  onClick={() => void move(stages[task.stage_index - 1])}
                  disabled={busy}
                  className="px-3 py-1.5 rounded-md text-xs bg-slate-800 hover:bg-slate-700 text-slate-200 disabled:opacity-40"
                >
                  Back to {stageLabel(stages[task.stage_index - 1])}
                </button>
              )}
              {stages[task.stage_index + 1] && (
                <button
                  onClick={() => void move(stages[task.stage_index + 1])}
                  disabled={busy}
                  className="px-3 py-1.5 rounded-md text-xs font-semibold bg-emerald-700 hover:bg-emerald-600 text-white disabled:opacity-40"
                >
                  Next: {stageLabel(stages[task.stage_index + 1])}
                </button>
              )}
            </div>
          </section>


          {editing && (
            <div
              className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4"
              role="dialog"
              aria-modal="true"
              aria-label="Edit task"
              onKeyDown={(e) => {
                if (e.key === 'Escape') setEditing(false);
              }}
            >
              <div className="w-full max-w-2xl rounded-xl border border-slate-700 bg-slate-950 p-5 space-y-3 shadow-2xl">
                <div className="flex items-center justify-between">
                  <h2 className="text-sm font-semibold text-slate-100">Edit task</h2>
                  <button onClick={() => setEditing(false)} className="text-xs text-slate-400 hover:text-slate-200">
                    Close
                  </button>
                </div>
                <input
                  aria-label="Task title"
                  value={draft.title}
                  onChange={(e) => setDraft({ ...draft, title: e.target.value })}
                  className="w-full bg-slate-900 border border-slate-700 rounded-md px-2.5 py-1.5 text-xs text-slate-200"
                />
                <input
                  aria-label="Reference number"
                  value={draft.reference}
                  onChange={(e) => setDraft({ ...draft, reference: e.target.value })}
                  className="w-full bg-slate-900 border border-slate-700 rounded-md px-2.5 py-1.5 text-xs text-slate-200"
                  placeholder="Reference number from the external system"
                />
                <TaskLinksFields value={links} onChange={setLinks} />
                <textarea
                  aria-label="Task description"
                  rows={14}
                  value={draft.description}
                  onChange={(e) => setDraft({ ...draft, description: e.target.value })}
                  className="w-full bg-slate-900 border border-slate-700 rounded-md px-2.5 py-1.5 text-xs text-slate-200 font-mono"
                />
                <div className="flex items-center justify-end gap-2">
                  <button onClick={() => setEditing(false)} className="px-3 py-1.5 rounded-md text-xs bg-slate-800 text-slate-300">
                    Cancel
                  </button>
                  <button
                    onClick={() => void save()}
                    disabled={!dirty || busy || !draft.title.trim()}
                    className="px-3 py-1.5 rounded-md text-xs font-semibold bg-blue-600 hover:bg-blue-500 text-white disabled:opacity-40"
                  >
                    Save changes
                  </button>
                </div>
              </div>
            </div>
          )}

          <SolutionPromptPanel taskId={taskId} initialRepos={task.repo_names} />

          {['Branches and repos', 'Test cases', 'Report'].map((name) => (
            <section key={name} className="rounded-xl border border-dashed border-slate-700 p-5">
              <div className="flex items-center justify-between">
                <h2 className="text-sm font-semibold text-slate-400">{name}</h2>
                <span className="text-[10px] uppercase tracking-wider text-slate-500">to be designed</span>
              </div>
            </section>
          ))}
        </>
      )}
    </div>
  );
};
