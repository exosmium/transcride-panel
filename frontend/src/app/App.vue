<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue';
import {
  api,
  useTranscride,
  Topbar,
  DropZone,
  JobsList,
  HistoryList,
  Viewer,
  Toast,
  type Job,
} from '@/pages/transcribe';

const store = useTranscride();
const selected = ref<Job | null>(null);

onMounted(async () => {
  await Promise.all([store.loadModels(), store.refreshHealth(), store.refreshHistory()]);
  // Reclaim any jobs that were running before a reload.
  const data = await api.history().catch(() => null);
  if (data) {
    for (const j of data.jobs) {
      if (j.status === 'queued' || j.status === 'running' || j.status === 'cancelling') {
        store.active[j.id] = {
          id: j.id,
          status: j.status,
          progress: j.progress,
          stage: j.stage,
          speed: j.speed,
          eta: j.eta,
          name: j.name,
          filename: j.filename,
        };
      }
    }
    if (Object.keys(store.active).length) store.startPolling();
  }
});

onBeforeUnmount(() => store.stopPolling());
</script>

<template>
  <Topbar />
  <main>
    <DropZone />
    <JobsList />
    <HistoryList @select="(j) => (selected = j)" />
    <Viewer v-if="selected" :job="selected" />
  </main>
  <Toast />
</template>
