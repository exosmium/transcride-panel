<script setup lang="ts">
import { Icon } from '@/shared/ui/icon';
import type { Job } from '../api/api';
import { useTranscride } from '../model/transcribe';

const emit = defineEmits<{
  select: [job: Job];
}>();

const store = useTranscride();

function modelLabel(job: Job): string {
  const m = store.models.find((x) => x.id === job.model_id);
  return m?.label ?? job.model_id;
}

function when(iso: string): string {
  try {
    return new Date(iso).toLocaleString();
  } catch {
    return iso;
  }
}
</script>

<template>
  <section class="glass">
    <div class="section-head">
      <h2 class="section-title">History</h2>
    </div>
    <p v-if="!store.history.length" class="empty">No finished transcriptions yet.</p>
    <div v-else class="job-list">
      <div
        v-for="j in store.history"
        :key="j.id"
        class="job"
        role="button"
        tabindex="0"
        :title="j.text ? j.text.slice(0, 120) : ''"
        @click="emit('select', j)"
        @keydown.enter="emit('select', j)"
      >
        <div class="job-row">
          <span class="status-dot done" />
          <span class="job-name">{{ j.filename }}</span>
          <span class="job-model">{{ modelLabel(j) }}</span>
          <div class="job-actions">
            <a
              class="icon-btn"
              :href="`/api/job/${j.id}/output/txt`"
              title="Download .txt"
              download
              @click.stop
            >
              <Icon name="download" :size="17" />
            </a>
            <button class="icon-btn danger" title="Delete" @click.stop="store.deleteJob(j.id)">
              <Icon name="trash" :size="17" />
            </button>
          </div>
        </div>
        <div class="job-meta">
          {{ when(j.created) }}
          <template v-if="j.duration != null"> · {{ Math.round(j.duration) }}s audio</template>
        </div>
      </div>
    </div>
  </section>
</template>
