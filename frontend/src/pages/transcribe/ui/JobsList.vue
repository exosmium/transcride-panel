<script setup lang="ts">
import { Icon } from '@/shared/ui/icon';
import { useTranscride } from '../model/transcribe';
import type { JobProgress } from '../api/api';

const store = useTranscride();

function etaLabel(eta: number | null): string {
  if (eta == null || eta <= 0) return '—';
  return `${Math.ceil(eta)}s left`;
}

const STATUS_LABEL: Record<string, string> = {
  queued: 'Queued',
  running: 'Transcribing…',
  cancelling: 'Cancelling…',
};

function statusLabel(j: JobProgress): string {
  return STATUS_LABEL[j.status] ?? j.stage;
}
</script>

<template>
  <section class="glass">
    <div class="section-head">
      <h2 class="section-title">Active jobs</h2>
    </div>
    <p v-if="!store.activeList.length" class="empty">No active transcriptions.</p>
    <div v-else class="job-list">
      <div v-for="j in store.activeList" :key="j.id" class="job">
        <div class="job-row">
          <span class="status-dot" :class="j.status" />
          <span class="job-name">{{ j.name || j.filename }}</span>
          <span class="job-model">{{ statusLabel(j) }}</span>
          <div class="job-actions">
            <button
              v-if="j.status === 'running' || j.status === 'queued' || j.status === 'cancelling'"
              class="icon-btn"
              title="Cancel"
              @click="store.cancelJob(j.id)"
            >
              <Icon name="x" :size="17" />
            </button>
          </div>
        </div>
        <div class="progress">
          <i :style="{ width: `${Math.round(j.progress * 100)}%` }" />
        </div>
        <div class="job-progressrow">
          <span class="job-left">{{ Math.round(j.progress * 100) }}%</span>
          <span class="job-right">{{ etaLabel(j.eta) }}</span>
        </div>
      </div>
    </div>
  </section>
</template>
