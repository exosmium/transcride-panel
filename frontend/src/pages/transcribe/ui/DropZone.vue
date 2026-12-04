<script setup lang="ts">
import { computed, ref } from 'vue';
import { Icon } from '@/shared/ui/icon';
import { useTranscride } from '../model/transcribe';

const store = useTranscride();
const dragging = ref(false);
const inputRef = ref<HTMLInputElement | null>(null);

const selected = computed(() => store.currentModel);
const selectedId = computed(() => store.selectedModel ?? '');

function onPick(e: Event) {
  const files = (e.target as HTMLInputElement).files;
  if (files?.length) void store.addFiles(Array.from(files));
  (e.target as HTMLInputElement).value = '';
}

function onDrop(e: DragEvent) {
  e.preventDefault();
  dragging.value = false;
  const files = e.dataTransfer?.files;
  if (files?.length) void store.addFiles(Array.from(files));
}

function onBrowse() {
  inputRef.value?.click();
}

function onModelChange(e: Event) {
  store.selectModel((e.target as HTMLSelectElement).value);
}
</script>

<template>
  <section class="glass">
    <div
      class="drop"
      :class="{ dragover: dragging }"
      role="button"
      tabindex="0"
      aria-label="Drop audio files or click to browse"
      @click="onBrowse"
      @keydown.enter="onBrowse"
      @keydown.space.prevent="onBrowse"
      @dragover.prevent="dragging = true"
      @dragleave="dragging = false"
      @drop.prevent="onDrop"
    >
      <div class="drop-inner">
        <div class="drop-ic">
          <Icon name="upload" :size="30" />
        </div>
        <div class="drop-text">
          <div class="drop-label">Drop audio here</div>
          <div class="drop-sub">or click to browse — WAV, MP3, M4A, FLAC, OGG</div>
        </div>
        <input
          ref="inputRef"
          type="file"
          accept="audio/*,.wav,.mp3,.m4a,.flac,.ogg,.webm"
          multiple
          hidden
          @change="onPick"
        />
      </div>
    </div>

    <div class="modelbar" style="margin-top: 16px">
      <span class="modelbar-label">
        <Icon name="cpu" :size="18" />
        Model
      </span>
      <span class="modelbar-selectwrap">
        <select
          class="modelbar-select"
          :value="selectedId"
          :disabled="!store.models.length"
          @change="onModelChange"
        >
          <option v-for="m in store.models" :key="m.id" :value="m.id" :disabled="!m.available">
            {{ m.tagline }}{{ m.available ? '' : ' — unavailable' }}
          </option>
        </select>
        <Icon name="doc" :size="14" class="modelbar-caret" />
      </span>
      <span v-if="selected && !selected.available" class="modelbar-desc">
        <span class="modelbar-desc-warn">unavailable</span>
      </span>
    </div>
  </section>
</template>
