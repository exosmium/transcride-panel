<script setup lang="ts">
import { computed } from 'vue';
import { useTranscride } from '../model/transcribe';

const store = useTranscride();
const show = computed(() => store.toast);
</script>

<template>
  <transition name="fade">
    <div v-if="show" class="toast show" role="status" :aria-live="show ? 'polite' : 'off'">
      {{ show.msg }}
    </div>
  </transition>
</template>
