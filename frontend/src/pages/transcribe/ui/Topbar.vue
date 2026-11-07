<script setup lang="ts">
import { computed } from 'vue';
import { Icon } from '@/shared/ui/icon';
import { useTranscride } from '../model/transcribe';

const store = useTranscride();

const statusClass = computed(() => {
  if (!store.health?.ok) return 'offline';
  return store.isBusy ? 'busy' : 'idle';
});
const statusText = computed(() => {
  if (!store.health?.ok) return 'offline';
  return store.isBusy ? 'busy' : 'idle';
});
</script>

<template>
  <header class="topbar">
    <div class="brand">
      <div class="logo">
        <Icon name="wave" :size="21" />
      </div>
      <div>
        <h1>Transcride Panel</h1>
        <div class="status" :class="statusClass">
          <span class="dot" />
          {{ statusText }}
        </div>
      </div>
    </div>
    <div class="server-info">
      <div class="server-info-primary">v{{ store.health?.version ?? '—' }}</div>
    </div>
  </header>
</template>
