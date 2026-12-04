/** Work tasks: receive, edit, and move through the stages (backend domains/tasks/work_tasks.py). */
import { apiGet, apiPost, apiPatch } from './api';

export interface WorkTask {
  id: string;
  reference: string | null;
  title: string;
  description: string;
  workspace_id: string | null;
  repo_names: string[];
  planned_repos: PlannedRepo[];
  stage: string;
  stage_index: number;
  stage_count: number;
  next_step: string;
  can_advance: boolean;
  created_at: string | null;
  updated_at: string | null;
  submitted_at: string | null;
  history: { from: string; to: string; at: string }[];
}

export interface PlannedRepo {
  name: string;
  purpose: string;
}

export interface TaskLinks {
  workspace_id: string | null;
  repo_names: string[];
  planned_repos: PlannedRepo[];
}

export interface WorkTaskList {
  tasks: WorkTask[];
  stages: string[];
}

export interface SolutionPromptInput {
  repo_names: string[];
  module: string;
  feature: string;
  constraints: string;
  evidence: { label: string; text: string }[];
}

export const workTaskApi = {
  list: (includeDone = false) => apiGet<WorkTaskList>(`/work-tasks${includeDone ? '?include_done=true' : ''}`),
  get: (id: string) => apiGet<WorkTask>(`/work-tasks/${encodeURIComponent(id)}`),
  create: (body: { title: string; reference?: string; description?: string } & Partial<TaskLinks>) => apiPost<WorkTask>('/work-tasks', body),
  update: (id: string, body: { title?: string; reference?: string; description?: string } & Partial<TaskLinks>) =>
    apiPatch<WorkTask>(`/work-tasks/${encodeURIComponent(id)}`, body),
  acceptSolution: (id: string) => apiPost<WorkTask>(`/work-tasks/${encodeURIComponent(id)}/accept-solution`, {}),
  changeStage: (id: string, stage: string) => apiPost<WorkTask>(`/work-tasks/${encodeURIComponent(id)}/stage`, { stage }),
  solutionPrompt: (id: string, body: SolutionPromptInput) =>
    apiPost<{ prompt: string; repos: string[] }>(`/work-tasks/${encodeURIComponent(id)}/solution-prompt`, body),
};

/** Stage label shown to the operator, e.g. SOLUSI_AWAL -> "Solusi awal". */
export function stageLabel(stage: string): string {
  const text = stage.toLowerCase().replace(/_/g, ' ');
  return text.charAt(0).toUpperCase() + text.slice(1);
}
