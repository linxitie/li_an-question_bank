<template>
  <Teleport to="body">
    <div v-if="file" class="mfp-mask" @click.self="emit('close')">
      <section class="mfp" role="dialog" aria-modal="true" :aria-label="`原件预览：${file.file_name}`">
        <header class="mfp-head">
          <span class="mfp-ext">{{ extLabel }}</span>
          <b class="mfp-name" :title="file.file_name">{{ file.file_name }}</b>
          <span class="mfp-meta">{{ file.role_label }} · {{ file.size_label }}</span>
          <button
            class="mfp-btn"
            type="button"
            :disabled="downloading"
            :title="`下载 ${file.file_name}`"
            @click="onDownload"
          >
            {{ downloading ? '下载中…' : '下载' }}
          </button>
          <button class="mfp-x" type="button" aria-label="关闭" @click="emit('close')">✕</button>
        </header>

        <div class="mfp-body">
          <MaterialDocViewer :files="[file]" :doc="null" :paper="null" :height="stageHeight" />
        </div>

        <footer class="mfp-foot">
          <span>只读预览 · 原件保持不动，不会写库</span>
          <span class="mfp-hint">按 Esc 关闭</span>
        </footer>
      </section>
    </div>
  </Teleport>
</template>

<script setup lang="ts">
/**
 * 单份原件预览窗（2026-11-25，D8 方案 A）
 *
 * 为什么单独做一层：管理端「原件（n）」列表每行都有一个「预览」按钮，
 * 早先它只是把抽屉上半部分切到该文件——**只有「正文 + 原件」都有的资料才有可见变化**，
 * 单原件资料（如仅 docx 的讲义）点上去毫无反应（实测：唯一变化是容器 scrollTop 0→122）。
 * 这里改成打一个独立大窗：文档窄抽屉里 docx 正文挤不开，弹窗 900px 可读性也好得多。
 *
 * 渲染复用 `MaterialDocViewer`（docx 走服务端 HTML、pdf 走逐页 PNG + 翻页 + 放大），
 * 本组件只负责外壳：标题、下载、关闭、Esc、锁滚动。
 */
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import MaterialDocViewer from '@/components/materials/MaterialDocViewer.vue';
import { downloadMaterialFile, type MaterialFileItem } from '@/modules/library/api';
import { errorMessage } from '@/utils/apiError';
import { notify } from '@/utils/overlay';

const props = defineProps<{ file?: MaterialFileItem | null }>();
const emit = defineEmits<{ (e: 'close'): void }>();

const file = computed(() => props.file || null);
const extLabel = computed(() => (file.value?.file_ext || '').toUpperCase() || '文件');
/** 让查看器撑满弹窗正文区（弹窗高度 86vh，减去头尾） */
const stageHeight = 'calc(86vh - 190px)';

const downloading = ref(false);
async function onDownload(): Promise<void> {
  const f = file.value;
  if (!f || downloading.value) return;
  downloading.value = true;
  try {
    await downloadMaterialFile(f);
    notify('success', `已开始下载 ${f.file_name}`);
  } catch (e) {
    notify('error', errorMessage(e, '下载失败'));
  } finally {
    downloading.value = false;
  }
}

function onKey(e: KeyboardEvent): void {
  if (e.key === 'Escape' && props.file) {
    // 先吃掉冒泡，避免同时把外层预览抽屉也关掉
    e.stopPropagation();
    emit('close');
  }
}

const prevOverflow = ref('');
watch(
  () => props.file,
  (f) => {
    if (typeof document === 'undefined') return;
    if (f) {
      prevOverflow.value = document.body.style.overflow;
      document.body.style.overflow = 'hidden';
      window.addEventListener('keydown', onKey, true);
    } else {
      document.body.style.overflow = prevOverflow.value;
      window.removeEventListener('keydown', onKey, true);
    }
  },
  { immediate: true }
);

onBeforeUnmount(() => {
  if (typeof document !== 'undefined') {
    document.body.style.overflow = prevOverflow.value;
    window.removeEventListener('keydown', onKey, true);
  }
});
</script>

<style scoped>
.mfp-mask {
  position: fixed;
  inset: 0;
  z-index: 3100; /* 必须高于预览抽屉的 .mpd-root(3000)，否则弹窗被抽屉盖住、连关闭按钮都点不到（实测踩到） */
  background: rgba(15, 23, 42, 0.45);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
}
.mfp {
  width: min(920px, 94vw);
  max-height: 88vh;
  display: flex;
  flex-direction: column;
  background: #fff;
  border-radius: var(--adm-r-dialog, 16px);
  box-shadow: 0 24px 60px rgba(15, 23, 42, 0.35);
  overflow: hidden;
}
.mfp-head {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 12px 14px;
  border-bottom: 1px solid var(--adm-line, #eaeef7);
  background: var(--adm-head-bg, #f7f8fd);
}
.mfp-ext {
  flex: none;
  font: 600 11px/1 var(--adm-font-mono, monospace);
  letter-spacing: 0.4px;
  color: #fff;
  background: var(--adm-primary, #4054e0);
  border-radius: 5px;
  padding: 5px 6px;
}
.mfp-name {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 14px;
  color: var(--adm-text, #1a2030);
}
.mfp-meta {
  flex: none;
  font-size: 12px;
  color: var(--adm-text-sub, #6b7387);
}
.mfp-btn,
.mfp-x {
  flex: none;
  border: 1px solid var(--adm-line, #eaeef7);
  background: #fff;
  color: var(--adm-text, #1a2030);
  border-radius: var(--adm-r-ctl, 9px);
  font-size: 13px;
  padding: 6px 12px;
  cursor: pointer;
  transition: background 0.15s, border-color 0.15s, color 0.15s;
}
.mfp-btn {
  margin-left: auto;
}
.mfp-btn:hover,
.mfp-x:hover {
  border-color: var(--adm-primary, #4054e0);
  color: var(--adm-primary, #4054e0);
}
.mfp-btn:disabled {
  opacity: 0.6;
  cursor: default;
}
.mfp-x {
  padding: 5px 9px;
  line-height: 1;
}
.mfp-body {
  flex: 1 1 auto;
  min-height: 0;
  overflow: auto;
  background: #fbfcfe;
}
.mfp-foot {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  padding: 8px 14px;
  border-top: 1px solid var(--adm-line, #eaeef7);
  font-size: 12px;
  color: var(--adm-text-sub, #6b7387);
}
.mfp-hint {
  color: var(--adm-text-weak, #98a0b3);
}
@media (max-width: 768px) {
  .mfp-mask {
    padding: 10px;
  }
  .mfp {
    width: 100%;
    max-height: 92vh;
  }
  .mfp-meta {
    display: none;
  }
  .mfp-foot {
    display: none;
  }
}
</style>
