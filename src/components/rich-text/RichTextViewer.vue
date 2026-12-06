<script setup lang="ts">
import { computed } from 'vue';
// @ts-ignore TS7016: questionRender.js 为纯 JS 模块，按任务要求不额外提交 .d.ts
import { renderQuestionContent } from '@/utils/questionRender';

const props = withDefaults(
  defineProps<{
    content?: string;
  }>(),
  {
    content: ''
  }
);

/**
 * 统一走题目内容渲染：把 [IMAGE:key] 占位符还原成 <img>，再做 XSS 清洗。
 * 只调 sanitizeRichText 会让导入预览里的图片 marker 原样显示、图片不出现
 * （题干/选项/材料/答案/解析共用本组件，是单点修复）。
 */
const html = computed(() => renderQuestionContent(props.content || ''));
</script>

<template>
  <div class="rich-text-viewer" v-html="html"></div>
</template>

<style scoped>
.rich-text-viewer {
  line-height: 1.7;
  overflow-wrap: anywhere;
  word-break: break-word;
}

.rich-text-viewer :deep(img) {
  max-width: 100%;
  height: auto;
  /* 行内公式图与文字同基线，避免图片把行高顶开、看起来像被切断 */
  vertical-align: middle;
  margin: 1px 2px;
}

.rich-text-viewer :deep(a) {
  color: #1a73e8;
  text-decoration: underline;
  cursor: pointer;
}

.rich-text-viewer :deep(table) {
  max-width: 100%;
  border-collapse: collapse;
}

.rich-text-viewer :deep(td),
.rich-text-viewer :deep(th) {
  border: 1px solid #dcdfe6;
  padding: 4px 8px;
}

.rich-text-viewer :deep(pre) {
  overflow-x: auto;
}
</style>
