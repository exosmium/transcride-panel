<script setup lang="ts">
// A single icon component backed by inline SVG paths. The `name` prop selects
// the path so every UI icon lives in one place (no scattered <svg> markup).
const props = defineProps<{
  name: 'wave' | 'upload' | 'cpu' | 'check' | 'x' | 'trash' | 'copy' | 'download' | 'doc' | 'play';
  size?: number;
}>();

const paths: Record<string, string> = {
  wave: 'M4 12h2l2-6 3 14 3-10 2 6h4',
  upload: 'M12 16V4m0 0l-4 4m4-4l4 4M5 20h14',
  cpu: 'M9 2v3m6-3v3M9 19v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3M7 7h10a1 1 0 0 1 1 1v8a1 1 0 0 1-1 1H7a1 1 0 0 1-1-1V8a1 1 0 0 1 1-1Zm3 4h4v4h-4v-4Z',
  check: 'M5 12l5 5 9-11',
  x: 'M6 6l12 12M18 6L6 18',
  trash: 'M4 7h16M9 7V5a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2m-8 0l1 13h8l1-13',
  copy: 'M8 8h11a1 1 0 0 1 1 1v11a1 1 0 0 1-1 1H9a1 1 0 0 1-1-1V8Zm-1 0V5a1 1 0 0 1 1-1h8',
  download: 'M12 4v12m0 0l-4-4m4 4l4-4M5 20h14',
  doc: 'M6 3h8l5 5v13a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1Zm8 0v5h5M9 13h6M9 17h6',
  play: 'M8 6l10 6-10 6V6Z',
};
</script>

<template>
  <svg
    :width="props.size ?? 18"
    :height="props.size ?? 18"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    stroke-width="1.8"
    stroke-linecap="round"
    stroke-linejoin="round"
    aria-hidden="true"
    class="ic"
  >
    <path :d="paths[props.name] ?? paths.doc" />
  </svg>
</template>
