<template>
  <Teleport to="body">
    <div v-if="open" class="mup-root" role="dialog" aria-modal="true" aria-label="上传前预览">
      <div class="mup-mask" @click="emit('close')" />
      <section class="mup-panel">
        <header class="mup-head">
          <div class="mup-head__text">
            <h3 class="mup-title" :title="file?.name">{{ file?.name || '上传前预览' }}</h3>
            <p class="mup-sub">
              <template v-if="file">{{ humanSize(file.size) }} · {{ (extOf(file.name) || '').toUpperCase() }}</template>
              <span v-if="data?.expires_in"> · 临时预览 {{ Math.round(data.expires_in / 60) }} 分钟内有效</span>
            </p>
          </div>
          <button class="mup-x" type="button" aria-label="关闭" @click="emit('close')">✕</button>
        </header>

        <!-- 信息条：页数只写数字（用户 2026-11-24 要求去掉括号后缀），来源挂 title -->
        <div v-if="infoRows.length" class="mup-info">
          <div v-for="r in infoRows" :key="r.key" class="mup-info__item" :title="r.hint || undefined">
            <span class="mup-info__k">{{ r.key }}</span>
            <b class="mup-info__v">{{ r.value }}</b>
          </div>
        </div>

        <div class="mup-body">
          <p v-if="loading" class="mup-empty">正在解析文件…（docx 首次解析可能要几秒）</p>
          <p v-else-if="error" class="mup-error">{{ error }}</p>

          <template v-else-if="data">
            <p v-if="data.notice" class="mup-notice">{{ data.notice }}</p>

            <!-- docx：服务端转好的 HTML，当纸面正文滚动查看 -->
            <div v-if="data.kind === 'docx' && data.html" class="mup-paper">
              <!-- eslint-disable-next-line vue/no-v-html -->
              <article class="mup-html" v-html="data.html" />
              <p class="mup-foot-hint">
                上传前预览 · 服务端解析并消毒<span v-if="docWords"> · {{ docWords }} 字</span>
              </p>
            </div>

            <!-- pdf：逐页服务端渲染 PNG，不走浏览器 PDF 阅读器 -->
            <div v-else-if="data.kind === 'pdf'" class="mup-pdf">
              <div class="mup-pager">
                <button type="button" class="mup-pg" :disabled="pageNo <= 1" @click="goto(pageNo - 1)">‹ 上一页</button>
                <span class="mup-pg__now">
                  第 {{ pageNo }} 页<span v-if="totalPages"> / 共 {{ totalPages }} 页</span>
                </span>
                <button
                  type="button"
                  class="mup-pg"
                  :disabled="totalPages ? pageNo >= totalPages : false"
                  @click="goto(pageNo + 1)"
                >
                  下一页 ›
                </button>
              </div>
              <div class="mup-pagebox">
                <img v-if="pageUrl" :src="pageUrl" alt="PDF 页面" class="mup-pageimg" />
                <p v-else class="mup-empty">正在渲染第 {{ pageNo }} 页…</p>
              </div>
              <p class="mup-foot-hint">服务端渲染页图（dpi 130）· 不走浏览器 PDF 阅读器</p>
            </div>

            <p v-else class="mup-empty">这个文件暂不支持上传前预览，可直接上传后在列表里查看</p>
          </template>
        </div>

        <footer class="mup-foot">
          <span class="mup-hint">预览只看内容，不做任何入库</span>
          <button class="adm-btn" type="button" @click="emit('close')">关闭</button>
        </footer>
      </section>
    </div>
  </Teleport>
</template>

<script setup lang="ts">
/**
 * 上传前临时预览弹窗（P1-d / P1-e，2026-11-24）
 *
 * 为什么单独一个组件而不是直接复用 `MaterialDocViewer`：
 * 那个组件吃的是**已入库原件**（file_id + `/files/{id}/...`），上传前根本没有 id；
 * 这里吃的是本地 `File`，走 `POST /admin/preview/tmp` 拿 token，再按 token 取页图。
 * 渲染长相一致（纸面/页图/翻页），所以视觉上像一个东西。
 *
 * 安全/口径：
 *  · docx 只渲染后端 `sanitize_html()` 过的 HTML（不在前端拼）；
 *  · pdf 只吃服务端渲染的 PNG（Q8：不接受浏览器原生阅读器），并转 data URL 过 CSP；
 *  · 页数只写数字，来源挂 `title`（2026-11-24 用户裁定去掉括号后缀）。
 */
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import { fetchAuthedDataUrl, materialTmpPageUrl, previewMaterialFileTmp, type MaterialTmpPreview } from '@/modules/library/api';
import { errorMessage } from '@/utils/apiError';

const props = withDefaults(defineProps<{ open: boolean; file?: File | null }>(), { file: null });
const emit = defineEmits<{ (e: 'close'): void }>();

const loading = ref(false);
const error = ref('');
const data = ref<MaterialTmpPreview | null>(null);
const pageNo = ref(1);
const pageUrl = ref('');

function humanSize(n: number): string {
  if (!n) return '0 B';
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${Math.round(n / 1024)} KB`;
  return `${(n / 1024 / 1024).toFixed(2)} MB`;
}

function extOf(name: string): string {
  const i = (name || '').lastIndexOf('.');
  return i >= 0 ? name.slice(i + 1) : '';
}

const totalPages = computed(() => {
  const n = Number(data.value?.pages || 0);
  return n > 0 ? n : 0;
});

const docWords = computed(() => Number(data.value?.word_count || 0) || 0);

/** 页数来源人话（只进 title，不进正文） */
const pagesSourceLabel = computed(() => {
  const src = (data.value?.pages_source || '').toLowerCase();
  if (src === 'pdf') return 'PDF 真实页数';
  if (src === 'libreoffice') return 'LibreOffice 排版页数';
  return '';
});

const infoRows = computed<{ key: string; value: string; hint?: string }[]>(() => {
  const d = data.value;
  if (!d) return [];
  const rows: { key: string; value: string; hint?: string }[] = [];
  if (d.kind === 'pdf' && totalPages.value) {
    rows.push({ key: '页数', value: `${totalPages.value} 页`, hint: pagesSourceLabel.value });
  }
  if (d.kind === 'docx' && docWords.value) {
    rows.push({ key: '字数', value: `${docWords.value} 字` });
  }
  rows.push({ key: '大小', value: `${humanSize(d.size || 0)}` });
  return rows;
});

function revokePage(): void {
  if (pageUrl.value) {
    try {
      URL.revokeObjectURL(pageUrl.value);
    } catch {
      /* data URL 无需撤销；兼容个别环境 */
    }
    pageUrl.value = '';
  }
}

async function loadPage(): Promise<void> {
  const d = data.value;
  if (!d || d.kind !== 'pdf') return;
  loading.value = true;
  error.value = '';
  try {
    revokePage();
    pageUrl.value = await fetchAuthedDataUrl(materialTmpPageUrl(d.token, pageNo.value));
  } catch (e) {
    revokePage();
    error.value = errorMessage(e, '该 PDF 无法渲染（可能已损坏或加密）');
  } finally {
    loading.value = false;
  }
}

function goto(n: number): void {
  if (n < 1) return;
  if (totalPages.value && n > totalPages.value) return;
  pageNo.value = n;
  void loadPage();
}

async function load(): Promise<void> {
  const f = props.file;
  if (!props.open || !f) return;
  loading.value = true;
  error.value = '';
  data.value = null;
  pageNo.value = 1;
  revokePage();
  try {
    const res = await previewMaterialFileTmp(f);
    data.value = res;
    if (res.kind === 'pdf' && res.pages) await loadPage();
  } catch (e) {
    error.value = errorMessage(e, '预览失败，请直接上传后查看');
  } finally {
    loading.value = false;
  }
}

watch(() => [props.open, props.file] as const, ([open]) => {
  if (open) void load();
  else {
    data.value = null;
    revokePage();
    error.value = '';
  }
}, { immediate: true });

onBeforeUnmount(revokePage);
</script>

<style scoped>
.mup-root {
  position: fixed;
  inset: 0;
  z-index: 3200;
  display: flex;
  align-items: center;
  justify-content: center;
  font-family: var(--adm-font);
}
.mup-mask { position: absolute; inset: 0; background: rgba(17, 24, 39, 0.45); }
.mup-panel {
  position: relative;
  width: 760px;
  max-width: 94vw;
  max-height: 88vh;
  display: flex;
  flex-direction: column;
  background: var(--adm-surface);
  border-radius: var(--adm-r-card);
  box-shadow: var(--adm-shadow-dialog);
}
.mup-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--adm-s2);
  padding: var(--adm-s4) var(--adm-s4) var(--adm-s2);
  border-bottom: 1px solid var(--adm-line-soft);
}
.mup-title {
  font-size: 16px;
  font-weight: 800;
  color: var(--adm-text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 620px;
}
.mup-sub { margin-top: 4px; font-size: 11.5px; color: var(--adm-text-weak); }
.mup-x {
  flex: none;
  width: 28px;
  height: 28px;
  border: 1px solid var(--adm-line);
  border-radius: var(--adm-r-ctl);
  background: #fff;
  color: var(--adm-text-sub);
  cursor: pointer;
}
.mup-x:hover { border-color: var(--adm-primary); color: var(--adm-primary); }

.mup-info {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 18px;
  padding: 8px var(--adm-s4);
  background: var(--adm-head-bg);
  border-bottom: 1px solid var(--adm-line-soft);
  font-size: 12px;
}
.mup-info__k { color: var(--adm-text-weak); margin-right: 6px; }
.mup-info__v { color: var(--adm-text); font-weight: 700; }

.mup-body { flex: 1; overflow: auto; padding: var(--adm-s4); background: #f7f8fb; }
.mup-empty { margin: 0; padding: 16px; font-size: 12.5px; color: var(--adm-text-weak); }
.mup-error {
  margin: 0;
  padding: 12px 14px;
  border: 1px solid #f3c4ae;
  border-radius: var(--adm-r-ctl);
  background: var(--adm-danger-weak);
  color: var(--adm-danger);
  font-size: 12.5px;
}
.mup-notice {
  margin: 0 0 10px;
  padding: 8px 12px;
  border: 1px solid #f0d9a8;
  border-radius: var(--adm-r-ctl);
  background: #fffaf0;
  color: #8a6321;
  font-size: 12px;
}

.mup-paper {
  background: #fff;
  border: 1px solid var(--adm-line-soft);
  border-radius: var(--adm-r-ctl);
  padding: 18px 20px 8px;
}
.mup-html { font-size: 13.5px; line-height: 1.95; color: var(--adm-text); word-break: break-word; }
.mup-html :deep(img) { max-width: 100%; }
.mup-html :deep(h1), .mup-html :deep(h2), .mup-html :deep(h3) { margin: 16px 0 8px; font-size: 15px; }
.mup-html :deep(p) { margin: 8px 0; }
.mup-html :deep(table) { width: 100%; border-collapse: collapse; font-size: 12.5px; }
.mup-html :deep(th) { background: var(--adm-head-bg); text-align: left; padding: 8px; border: 1px solid var(--adm-line); }
.mup-html :deep(td) { padding: 8px; border: 1px solid var(--adm-line); }
.mup-foot-hint {
  margin: 10px 0 4px;
  padding-top: 8px;
  border-top: 1px dashed var(--adm-line-soft);
  font-size: 11px;
  color: var(--adm-text-weak);
}

.mup-pdf { display: flex; flex-direction: column; gap: 8px; }
.mup-pager { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.mup-pg {
  padding: 4px 10px;
  border: 1px solid var(--adm-line);
  border-radius: var(--adm-r-ctl);
  background: #fff;
  color: var(--adm-text-sub);
  font-family: var(--adm-font);
  font-size: 12px;
  cursor: pointer;
}
.mup-pg:hover:not(:disabled) { border-color: var(--adm-primary); color: var(--adm-primary); }
.mup-pg:disabled { opacity: 0.45; cursor: not-allowed; }
.mup-pg__now { font-size: 12px; color: var(--adm-text-sub); }
.mup-pagebox {
  display: flex;
  justify-content: center;
  align-items: flex-start;
  min-height: 240px;
  background: #eef0f5;
  border-radius: var(--adm-r-ctl);
  padding: 8px;
}
.mup-pageimg { max-width: 100%; border-radius: 4px; box-shadow: 0 1px 3px rgba(17, 24, 39, 0.12); }

.mup-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--adm-s2);
  padding: var(--adm-s2) var(--adm-s4);
  border-top: 1px solid var(--adm-line-soft);
  background: #fbfcff;
}
.mup-hint { font-size: 11.5px; color: var(--adm-text-weak); }
</style>
