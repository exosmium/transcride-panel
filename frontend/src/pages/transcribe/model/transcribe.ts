import { defineStore } from 'pinia';
import { api, type Job, type JobProgress, type ModelInfo, type ModelsResponse } from '../api/api';

const MODEL_KEY = 'transcride.model';
const POLL_MS = 400;
const HEALTH_EVERY = 5;

interface Toast {
  msg: string;
  id: number;
}

// Non-reactive internals, kept outside the store state (a timer id and a
// health-poll counter). They are closures over this module, not reactive refs.
let pollTimer: ReturnType<typeof setInterval> | null = null;
let healthTick = 0;

/**
 * Central application store (Pinia). Owns the model catalog, the set of active
 * jobs, history, health and the toast — plus the 400ms progress-polling loop.
 * Keeping all cross-cutting state in one place keeps the components thin and
 * the polling logic single-sourced.
 */
export const useTranscride = defineStore('transcride', {
  state: () => ({
    models: [] as ModelsResponse['models'],
    selectedModel: null as string | null,
    active: {} as Record<string, JobProgress>,
    history: [] as Job[],
    health: null as { ok: boolean; status: 'idle' | 'busy'; version: string } | null,
    toast: null as Toast | null,
  }),
  getters: {
    isBusy(state): boolean {
      return (
        state.health?.status === 'busy' ||
        Object.values(state.active).some((j) => j.status !== 'done')
      );
    },
    activeList(state): JobProgress[] {
      return Object.values(state.active).sort((a, b) => a.id.localeCompare(b.id));
    },
    currentModel(): ModelInfo | undefined {
      return this.models.find((m) => m.id === this.selectedModel);
    },
  },
  actions: {
    setToast(msg: string) {
      this.toast = { msg, id: Date.now() };
      const id = this.toast.id;
      setTimeout(() => {
        if (this.toast?.id === id) this.toast = null;
      }, 3200);
    },

    async loadModels() {
      const data = await api.models();
      this.models = data.models;
      const saved = localStorage.getItem(MODEL_KEY);
      const savedOk = this.models.find((m) => m.id === saved && m.available);
      const fallback =
        this.models.find((m) => m.id === data.default && m.available) ??
        this.models.find((m) => m.available);
      this.selectedModel = savedOk?.id ?? fallback?.id ?? null;
    },

    selectModel(id: string) {
      this.selectedModel = id;
      localStorage.setItem(MODEL_KEY, id);
    },

    async refreshHealth() {
      try {
        this.health = await api.health();
      } catch {
        this.health = { ok: false, status: 'idle', version: '' };
      }
    },

    async refreshHistory() {
      const data = await api.history();
      this.history = data.jobs.filter((j) => j.status === 'done');
    },

    async addFiles(files: File[]) {
      for (const file of files) {
        try {
          const up = await api.upload(file);
          const { job_id } = await api.transcribe(
            up.file_id,
            this.currentModel?.id ?? this.models[0]?.id ?? ''
          );
          this.active[job_id] = {
            id: job_id,
            status: 'queued',
            progress: 0,
            stage: 'queued',
            speed: null,
            eta: null,
            name: file.name,
            filename: file.name,
          };
          this.setToast(`Queued ${file.name}`);
        } catch (e) {
          this.setToast(`Failed: ${(e as Error).message}`);
        }
      }
      this.startPolling();
    },

    startPolling() {
      if (pollTimer) return;
      void this.poll();
      pollTimer = setInterval(() => void this.poll(), POLL_MS);
    },

    stopPolling() {
      if (pollTimer) {
        clearInterval(pollTimer);
        pollTimer = null;
      }
    },

    async poll() {
      const ids = Object.keys(this.active);
      if (!ids.length) {
        this.stopPolling();
        return;
      }
      const results = await Promise.allSettled(ids.map((id) => api.progress(id)));
      for (let i = 0; i < ids.length; i++) {
        const r = results[i];
        if (r.status !== 'fulfilled') continue;
        const p = r.value;
        this.active[ids[i]] = p;
        if (p.status === 'done') {
          delete this.active[ids[i]];
          this.setToast(`Finished: ${p.name || p.filename}`);
          void this.refreshHistory();
        } else if (p.status === 'error') {
          delete this.active[ids[i]];
          this.setToast('Error: transcription failed');
        } else if (p.status === 'cancelled') {
          delete this.active[ids[i]];
          this.setToast('Cancelled');
        }
      }
      healthTick += 1;
      if (healthTick % HEALTH_EVERY === 0) void this.refreshHealth();
    },

    async cancelJob(id: string) {
      try {
        await api.cancel(id);
        this.setToast('Cancel requested');
      } catch (e) {
        this.setToast((e as Error).message);
      }
    },

    async deleteJob(id: string) {
      try {
        await api.remove(id);
        this.setToast('Deleted');
        void this.refreshHistory();
      } catch (e) {
        this.setToast((e as Error).message);
      }
    },
  },
});
