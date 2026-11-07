<script setup lang="ts">
import { ref, watch } from 'vue';
import { Icon } from '@/shared/ui/icon';
import { api, type Job } from '../api/api';
import { useTranscride } from '../model/transcribe';

const props = defineProps<{
  job: Job;
}>();

const store = useTranscride();
const tab = ref<'txt' | 'srt' | 'vtt' | 'json'>('txt');
const content = ref('');
const loading = ref(false);

const tabLabels: Record<string, string> = {
  txt: 'txt',
  srt: 'srt',
  vtt: 'vtt',
  json: 'json',
};

async function load() {
  if (!props.job.outputs || !props.job.outputs[tab.value]) {
    content.value = '';
    return;
  }
  loading.value = true;
  try {
    const res = await fetch(api.outputUrl(props.job.id, tab.value));
    content.value = await res.text();
  } catch {
    content.value = '(could not load transcript)';
  } finally {
    loading.value = false;
  }
}

watch(() => [props.job.id, tab.value], load, { immediate: true });

function copy() {
  void navigator.clipboard.writeText(content.value);
  store.setToast('Copied to clipboard');
}
</script>

<template>
  <section class="glass">
    <div class="viewer-head">
      <h2 class="viewer-file">{{ job.filename }}</h2>
      <div class="viewer-actions">
        <button class="btn" @click="copy">
          <Icon name="copy" :size="16" />
          Copy
        </button>
        <a class="btn btn-primary" :href="api.outputUrl(job.id, 'txt')" download>
          <Icon name="download" :size="16" />
          Download
        </a>
      </div>
    </div>
    <div class="viewer-tabs" role="tablist">
      <button
        v-for="t in ['txt', 'srt', 'vtt', 'json'] as const"
        :key="t"
        :class="{ active: tab === t }"
        role="tab"
        :aria-selected="tab === t"
        @click="tab = t"
      >
        {{ tabLabels[t] }}
      </button>
    </div>
    <pre v-if="loading" class="viewer-content">loading…</pre>
    <pre v-else-if="content" class="viewer-content">{{ content }}</pre>
    <p v-else class="empty">No transcript text (the audio may have been silent).</p>
  </section>
</template>
