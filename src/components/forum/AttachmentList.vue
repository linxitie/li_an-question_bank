<template>
  <div class="attachment-list">
    <ImageGrid v-if="images.length" :images="images" :mode="mode" />
    <div v-if="videos.length" class="attachment-videos">
      <video
        v-for="video in videos"
        :key="video.url"
        class="attachment-video"
        :src="video.url"
        controls
        preload="metadata"
      ></video>
    </div>
    <FileList v-if="files.length" :files="files" />
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue';

import FileList from './FileList.vue';
import ImageGrid from './ImageGrid.vue';
import { splitAttachments } from './fileUtils';
import type { ForumImageAttachment } from './imageUtils';

const props = withDefaults(
  defineProps<{
    attachments?: ForumImageAttachment[];
    mode?: 'post' | 'comment';
  }>(),
  { attachments: () => [], mode: 'post' }
);

const images = computed(() => splitAttachments(props.attachments).images);
const videos = computed(() => splitAttachments(props.attachments).videos);
const files = computed(() => splitAttachments(props.attachments).files);
</script>

<style scoped>
.attachment-list {
  display: contents;
}
.attachment-videos {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 8px;
  max-width: 50%;
}
.attachment-video {
  width: 100%;
  max-width: 320px;
  max-height: 220px;
  border-radius: 8px;
  background: #0b1220;
}
</style>
