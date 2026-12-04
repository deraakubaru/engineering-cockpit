import React, { useEffect, useState } from 'react';
import { describeApiError } from '../lib/api';
import { stageLabel, workTaskApi, type TaskLinks, type WorkTask } from '../lib/workTasks';
import { TaskLinksFields } from './TaskLinksFields';

/** Active work tasks, with the next step for each and buttons to move one stage. */
export const WorkTasksPanel: React.FC<{ onOpen?: (taskId: string) => void }> = ({ onOpen }) => {
  const [tasks, setTasks] = useState<WorkTask[] | null>(null);
  const [stages, setStages] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const emptyLinks: TaskLinks = { workspace_id: null, repo_names: [], planned_repos: [] };
  const [draft, setDraft] = useState({ title: '', reference: '', description: '' });
  const [links, setLinks] = useState<TaskLinks>(emptyLinks);

  const load = async () => {
    try {
      const res = await workTaskApi.list();
      setTasks(res.tasks);
      setStages(res.stages);
      setError(null);
    } catch (err) {
      setError(describeApiError(err));
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const move = async (task: WorkTask, target: string) => {
    setBusyId(task.id);
    setError(null);
    try {
      await workTaskApi.changeStage(task.id, target);
      await load();
    } catch (err) {
      setError(describeApiError(err));
    } finally {
      setBusyId(null);
    }
  };

  const create = async () => {
    if (!draft.title.trim()) return;
    setError(null);
    try {
      await workTaskApi.create({ title: draft.title, reference: draft.reference, description: draft.description, ...links });
      setDraft({ title: '', reference: '', description: '' });
      setLinks(emptyLinks);
      setAdding(false);
      await load();
    } catch (err) {
      setError(describeApiError(err));
    }
  };

  return (
    <section className="rounded-xl border border-slate-800 bg-slate-900/50 p-4 space-y-3" data-testid="work-tasks">
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-sm font-semibold text-slate-200">Active tasks</h2>
        <button
          onClick={() => setAdding((v) => !v)}
          className="text-[11px] px-2.5 py-1 rounded-md bg-blue-600 hover:bg-blue-500 text-white"
        >
          {adding ? 'Cancel' : 'New task'}
        </button>
      </div>

      {adding && (
        <div className="rounded-lg border border-slate-700 bg-slate-950/60 p-3 space-y-2">
          <input
            aria-label="Task title"
            placeholder="Task title"
            value={draft.title}
            onChange={(e) => setDraft({ ...draft, title: e.target.value })}
            className="w-full bg-slate-900 border border-slate-700 rounded-md px-2.5 py-1.5 text-xs text-slate-200"
          />
          <input
            aria-label="Reference number"
            placeholder="Reference number from the external system (optional)"
            value={draft.reference}
            onChange={(e) => setDraft({ ...draft, reference: e.target.value })}
            className="w-full bg-slate-900 border border-slate-700 rounded-md px-2.5 py-1.5 text-xs text-slate-200"
          />
          <textarea
            aria-label="Task description"
            placeholder="Paste the description from the external system"
            rows={4}
            value={draft.description}
            onChange={(e) => setDraft({ ...draft, description: e.target.value })}
            className="w-full bg-slate-900 border border-slate-700 rounded-md px-2.5 py-1.5 text-xs text-slate-200"
          />
          <TaskLinksFields value={links} onChange={setLinks} />
          <button
            onClick={() => void create()}
            disabled={!draft.title.trim()}
            className="px-3 py-1.5 rounded-md text-xs font-semibold bg-blue-600 hover:bg-blue-500 text-white disabled:opacity-40"
          >
            Save task
          </button>
        </div>
      )}

      {error && (
        <div className="text-[11px] text-rose-300" role="alert">
          {error}
        </div>
      )}

      {tasks === null && <div className="text-xs text-slate-500">Loading tasks…</div>}
      {tasks !== null && tasks.length === 0 && !adding && (
        <div className="text-xs text-slate-500">No active tasks. Click &quot;New task&quot; to start.</div>
      )}

      <ul className="space-y-2">
        {(tasks ?? []).map((t) => {
          const prev = stages[t.stage_index - 1];
          const next = stages[t.stage_index + 1];
          return (
            <li key={t.id} className="rounded-lg border border-slate-800 bg-slate-950/40 p-3 space-y-2" data-testid={`task-${t.id}`}>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="min-w-0">
                  <div className="text-sm text-slate-100 truncate">
                    {t.reference && <span className="text-slate-400 font-mono mr-2">{t.reference}</span>}
                    {t.title}
                  </div>
                  <div className="text-[11px] text-slate-500">
                    Stage {t.stage_index + 1} of {t.stage_count}: {stageLabel(t.stage)}
                  </div>
                </div>
                <div className="flex gap-2 shrink-0">
                  {onOpen && (
                    <button
                      onClick={() => onOpen(t.id)}
                      className="px-2.5 py-1 rounded-md text-[11px] bg-slate-800 hover:bg-slate-700 text-slate-200"
                    >
                      Open
                    </button>
                  )}
                  {prev && (
                    <button
                      onClick={() => void move(t, prev)}
                      disabled={busyId === t.id}
                      className="px-2.5 py-1 rounded-md text-[11px] bg-slate-800 hover:bg-slate-700 text-slate-200 disabled:opacity-40"
                    >
                      Back
                    </button>
                  )}
                  {next && (
                    <button
                      onClick={() => void move(t, next)}
                      disabled={busyId === t.id}
                      className="px-2.5 py-1 rounded-md text-[11px] font-semibold bg-emerald-700 hover:bg-emerald-600 text-white disabled:opacity-40"
                    >
                      Next: {stageLabel(next)}
                    </button>
                  )}
                </div>
              </div>
              <div className="text-[11px] text-slate-400">Next step: {t.next_step}</div>
            </li>
          );
        })}
      </ul>
    </section>
  );
};
