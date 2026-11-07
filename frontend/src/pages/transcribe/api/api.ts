/**
 * Typed API client for the Transcride backend, scoped to the transcribe page.
 *
 * Transport lives in `shared/api`; this module declares the backend contract
 * (response types mirroring `backend/transcride/model`) and the page's
 * endpoints. Keeping the types here means the rest of the page stays honest
 * about the API without a codegen step.
 */
import { request } from '@/shared/api';

export interface ModelInfo {
  id: string;
  label: string;
  tagline: string;
  device: string;
  backend: string;
  languages: string[];
  available: boolean;
  available_reason?: string | null;
  params: Record<string, unknown>;
}

export interface ModelsResponse {
  models: ModelInfo[];
  default: string;
}

export type JobStatus = 'queued' | 'running' | 'cancelling' | 'done' | 'error' | 'cancelled';

export interface Segment {
  start: number;
  end: number;
  text: string;
}

export interface Job {
  id: string;
  file_id: string;
  filename: string;
  size: number;
  model: string;
  model_id: string;
  device: string;
  status: JobStatus;
  progress: number;
  stage: string;
  speed: number | null;
  eta: number | null;
  duration: number | null;
  created: string;
  lang: string | null;
  text: string | null;
  segments: Segment[];
  name: string;
  outputs: Record<string, string>;
  error: string | null;
}

export interface JobProgress {
  id: string;
  status: JobStatus;
  progress: number;
  stage: string;
  speed: number | null;
  eta: number | null;
  name: string;
  filename: string;
}

export interface Health {
  ok: boolean;
  version: string;
  status: 'idle' | 'busy';
}

export interface UploadResponse {
  file_id: string;
  filename: string;
  size: number;
}

export const api = {
  health: () => request<Health>('/api/health'),
  models: () => request<ModelsResponse>('/api/models'),
  upload: (file: File) => {
    const form = new FormData();
    form.append('file', file);
    return request<UploadResponse>('/api/upload', { method: 'POST', body: form });
  },
  transcribe: (fileId: string, model: string) =>
    request<{ job_id: string }>('/api/transcribe', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ file_id: fileId, model }),
    }),
  history: () => request<{ jobs: Job[] }>('/api/history'),
  job: (id: string) => request<Job>(`/api/job/${encodeURIComponent(id)}`),
  progress: (id: string) => request<JobProgress>(`/api/job/${encodeURIComponent(id)}/progress`),
  cancel: (id: string) =>
    request<{ ok: boolean }>(`/api/cancel/${encodeURIComponent(id)}`, { method: 'POST' }),
  remove: (id: string) =>
    request<{ ok: boolean }>(`/api/job/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  outputUrl: (jobId: string, fmt: string) =>
    `/api/job/${encodeURIComponent(jobId)}/output/${encodeURIComponent(fmt)}`,
  jobUrl: (id: string) => `/api/job/${encodeURIComponent(id)}`,
};
