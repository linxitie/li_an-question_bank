<template>
  <div class="mdv">
    <!-- 资料信息卡：抽屉只有 560px 宽，所以不做"右侧悬浮卡"，改成置顶紧凑条（滚动时吸顶） -->
    <div v-if="infoRows.length" class="mdv-info">
      <div v-for="r in infoRows" :key="r.key" class="mdv-info__item" :title="r.hint || undefined">
        <span class="mdv-info__k">{{ r.key }}</span>
        <b class="mdv-info__v">{{ r.value }}</b>
      </div>
    </div>

    <!-- 多原件时给一个切换条；单原件不出现 -->
    <div v-if="files.length > 1" class="mdv-tabs">
      <button
        v-for="f in files"
        :key="f.file_id"
        type="button"
        class="mdv-tab"
        :class="{ 'is-on': f.file_id === activeId }"
        @click="select(f.file_id)"
      >
        {{ (f.file_ext || '').toUpperCase() }} · {{ f.file_name }}
      </button>
    </div>

    <!-- 放大/缩小工具条（P1-M2，2026-11-24）：手机/平板看 PDF 页图与 docx 正文都要能放大 -->
    <div v-if="canZoom" class="mdv-zoom">
      <button type="button" class="mdv-zoom__btn" :disabled="zoom <= ZOOM_MIN" aria-label="缩小" @click="zoomOut">
        −
      </button>
      <button type="button" class="mdv-zoom__val" :title="zoomHint" @click="fitWidth">{{ zoomLabel }}</button>
      <button type="button" class="mdv-zoom__btn" :disabled="zoom >= ZOOM_MAX" aria-label="放大" @click="zoomIn">
        ＋
      </button>
      <button v-if="zoom !== 1" type="button" class="mdv-zoom__reset" @click="fitWidth">适应宽度</button>
    </div>

    <div class="mdv-stage" :style="stageStyle">
      <p v-if="!files.length" class="mdv-empty">这份资料没有可预览的原件</p>
      <p v-else-if="loading" class="mdv-empty">正在解析原件…</p>
      <p v-else-if="error" class="mdv-error">{{ error }}</p>

      <!-- docx：服务端转好的 HTML，当纸面正文渲染（放大 = 只放大正文字号，纸面不溢出） -->
      <div v-else-if="kind === 'docx'" class="mdv-paper">
        <!-- eslint-disable-next-line vue/no-v-html -->
        <article class="mdv-html" :style="textZoomStyle" v-html="docHtml" />
        <p class="mdv-foot-hint">
          原件正文 · 服务端解析并消毒
          <span v-if="docPages" :title="pagesSourceLabel"> · 共 {{ docPages }} 页</span>
        </p>
      </div>

      <!-- pdf：逐页渲染 PNG（绝不交给浏览器 PDF 阅读器） -->
      <div v-else-if="kind === 'pdf'" class="mdv-pdf">
        <div class="mdv-pager">
          <button type="button" class="mdv-pg" :disabled="pageNo <= 1" @click="goto(pageNo - 1)">‹ 上一页</button>
          <span class="mdv-pg__now">
            第 {{ pageNo }} 页<span v-if="pdfTotal"> / 共 {{ pdfTotal }} 页</span>
          </span>
          <button
            type="button"
            class="mdv-pg"
            :disabled="pdfTotal ? pageNo >= pdfTotal : false"
            @click="goto(pageNo + 1)"
          >
            下一页 ›
          </button>
        </div>
        <div class="mdv-pagebox" :class="{ 'is-zoomed': zoom > 1 }" @dblclick="toggleZoom">
          <img
            v-if="pageUrl"
            :src="pageUrl"
            alt="PDF 页面"
            class="mdv-pageimg"
            :style="imageZoomStyle"
          />
          <p v-else class="mdv-empty">正在渲染第 {{ pageNo }} 页…</p>
        </div>
        <p class="mdv-foot-hint">服务端渲染页图（dpi 130）· 不走浏览器 PDF 阅读器 · 双击页图可放大</p>
      </div>

      <!-- 图片：系统内 <img> -->
      <div v-else-if="kind === 'image'" class="mdv-pagebox" :class="{ 'is-zoomed': zoom > 1 }" @dblclick="toggleZoom">
        <img v-if="pageUrl" :src="pageUrl" alt="原件图片" class="mdv-pageimg" :style="imageZoomStyle" />
        <p v-else class="mdv-empty">正在加载图片…</p>
      </div>

      <p v-else class="mdv-empty">
        该原件（{{ (activeFile?.file_ext || '').toUpperCase() || '未知格式' }}）不支持系统内预览，请下载后查看
      </p>
    </div>
  </div>
</template>

<script setup lang="ts">
/**
 * 原件"系统内查看"器（P1-a，2026-11-24）
 *
 * 为什么单独抽组件：抽屉（P1-c）、上传弹窗（P1-d）、上传文章列表（P1-e）三处都要看原件，
 * 各自实现会把"取 blob / 消毒 / 页码 / 撤销 ObjectURL"这些坑复制三遍。
 *
 * 三条底线：
 *  1. **PDF 不 iframe、不用浏览器原生阅读器**（用户裁定 Q8）：只吃服务端渲染的 PNG；
 *  2. **docx 不 inline**（Q9）：吃服务端转好的 HTML，且服务端已 `sanitize_html`；
 *  3. **页数不估算**（Q7）：只显示 `doc.pages` 给的真实值，取不到就不显示数字。
 *
 * 组件自己发请求（不像抽屉那样由调用方喂数据），因为"看第几页"是该组件自己的状态；
 * 好处是后续 P1-d/P1-e 直接 `<MaterialDocViewer :files="..." />` 就能复用。
 */
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import {
  fetchAuthedDataUrl,
  fetchMaterialDocxHtml,
  materialPdfPageUrl,
  materialPreviewKind,
  type MaterialFileItem,
  type MaterialPaperMeta
} from '@/modules/library/api';
import { errorMessage } from '@/utils/apiError';

const props = withDefaults(
  defineProps<{
    /** 原件清单（主文件在前）；至少一个 */
    files: MaterialFileItem[];
    /** 资料级页数信息（`preview.doc`），用于"共 N 页"与来源标注 */
    doc?: {
      word_count_label?: string;
      chapter_count?: number | null;
      pages?: number | null;
      pages_source?: string | null;
    } | null;
    /** 试卷元信息（题量/总分/题型分布），非试卷为 null */
    paper?: MaterialPaperMeta | null;
    /** 外部指定看哪一份原件（抽屉里点某一行「预览」时用） */
    activeFileId?: number | null;
    /** 内容区高度，默认自适应 */
    height?: string;
  }>(),
  { doc: null, paper: null, activeFileId: null, height: '' }
);

const stageStyle = computed(() => (props.height ? { height: props.height } : {}));

const activeId = ref<number | null>(props.activeFileId ?? props.files[0]?.file_id ?? null);

const activeFile = computed<MaterialFileItem | null>(
  () => props.files.find((f) => f.file_id === activeId.value) || props.files[0] || null
);

const kind = computed(() => (activeFile.value ? materialPreviewKind(activeFile.value) : 'other'));

const loading = ref(false);
const error = ref('');
const docHtml = ref('');
const pageNo = ref(1);
/** 当前页图/图片的 ObjectURL —— 换页必须撤销，否则每页泄一个 blob */
const pageUrl = ref('');

// ==================== 放大 / 缩小（P1-M2，2026-11-24）====================
//
// 手机上看 A4 页图字太小，用户要求能放大。做法分两种：
//   · pdf / 图片：`<img>` 按容器宽度的百分比放大（100% = 适应宽度），超出后在页框内
//     横向+纵向滚动，不破坏页面布局；
//   · docx：只放大**正文字号**（纸面宽度不变），避免整页横向溢出。
// 双击页图 = 在 1x 与 2x 之间切换（手机上单手就能用），工具条给精确档位。
const ZOOM_STEPS = [0.8, 1, 1.25, 1.5, 1.75, 2, 2.5, 3] as const;
const ZOOM_MIN = ZOOM_STEPS[0];
const ZOOM_MAX = ZOOM_STEPS[ZOOM_STEPS.length - 1];
const zoom = ref(1);

const canZoom = computed(() => kind.value === 'docx' || kind.value === 'pdf' || kind.value === 'image');

const zoomLabel = computed(() => `${Math.round(zoom.value * 100)}%`);
const zoomHint = computed(() => `点击回到适应宽度（当前 ${zoomLabel.value}）`);

/** pdf/图片：100% 时按容器宽度自适应；>100% 时按比例撑开（父级滚动查看） */
const imageZoomStyle = computed(() =>
  zoom.value === 1 ? {} : { width: `${Math.round(zoom.value * 100)}%`, maxWidth: 'none' }
);

/** docx：只动字号（基准 13.5px 与样式表一致） */
const textZoomStyle = computed(() => (zoom.value === 1 ? {} : { fontSize: `${(13.5 * zoom.value).toFixed(1)}px` }));

function zoomIn(): void {
  const next = ZOOM_STEPS.find((s) => s > zoom.value + 0.001);
  zoom.value = next ?? ZOOM_MAX;
}

function zoomOut(): void {
  const prev = [...ZOOM_STEPS].reverse().find((s) => s < zoom.value - 0.001);
  zoom.value = prev ?? ZOOM_MIN;
}

function fitWidth(): void {
  zoom.value = 1;
}

/** 双击页图：1x ↔ 2x */
function toggleZoom(): void {
  zoom.value = zoom.value > 1 ? 1 : 2;
}

/** 资料级页数（pdf 真实页数 / docx LibreOffice 排版页数） */
const docPages = computed(() => {
  const n = Number(props.doc?.pages || 0);
  return n > 0 ? n : 0;
});

const pdfTotal = computed(() => {
  if (kind.value !== 'pdf') return 0;
  // 只有主文件（第 1 份）能对上资料级页数；附件 pdf 的页数后端没单独存，就不显示总数
  const primary = props.files[0]?.file_id === activeFile.value?.file_id;
  return primary ? docPages.value : 0;
});

/**
 * 页数来源的人话。
 *
 * 2026-11-24 用户裁定：**页数后面不再挂括号后缀**（原来写「11 页（LibreOffice 排版）」，太吵）。
 * 来源信息不丢，改挂到数字的 `title` 悬浮提示上——需要追溯时鼠标一停就能看到。
 */
const pagesSourceLabel = computed(() => {
  const src = (props.doc?.pages_source || '').toLowerCase();
  if (src === 'pdf') return 'PDF 真实页数';
  if (src === 'libreoffice') return 'LibreOffice 排版页数';
  if (src === 'word_meta') return 'Word 元数据页数';
  return '';
});

/** 信息卡：试卷给题量/总分/题型分布/页数；其余给字数/页数/章节 */
const infoRows = computed<{ key: string; value: string; hint?: string }[]>(() => {
  const rows: { key: string; value: string; hint?: string }[] = [];
  const pages = docPages.value;
  const pageText = pages ? `${pages} 页` : '未记录';
  const pageHint = pages ? pagesSourceLabel.value : '';

  if (props.paper) {
    if (props.paper.question_count != null) rows.push({ key: '题量', value: `${props.paper.question_count} 题` });
    if (props.paper.total_score != null) rows.push({ key: '总分', value: `${props.paper.total_score} 分` });
    const breakdown = (props.paper.type_breakdown || [])
      .map((t) => `${t.type_label} ${t.count} 题`)
      .join(' · ');
    if (breakdown) rows.push({ key: '题型', value: breakdown });
    rows.push({ key: '页数', value: pageText, hint: pageHint });
    return rows;
  }

  const words = props.doc?.word_count_label;
  // PDF 没有字数（后端给 '—'），别在信息条里摆一个「字数 —」
  if (words && words !== '0 字' && words !== '—') rows.push({ key: '字数', value: words });
  rows.push({ key: '页数', value: pageText, hint: pageHint });
  const chapters = Number(props.doc?.chapter_count || 0);
  if (chapters > 0) rows.push({ key: '章节', value: `${chapters} 章` });
  return rows;
});

function revokePage(): void {
  if (pageUrl.value) {
    try {
      URL.revokeObjectURL(pageUrl.value);
    } catch {
      /* 某些环境（jsdom 老版本）没实现 revokeObjectURL，忽略即可 */
    }
    pageUrl.value = '';
  }
}

/** 选原件：重置页码与错误，交给 watch 触发加载 */
function select(fileId: number): void {
  if (fileId === activeId.value) return;
  revokePage();
  pageNo.value = 1;
  docHtml.value = '';
  error.value = '';
  zoom.value = 1; // 换原件回到适应宽度，避免上一份的 3x 带过来
  activeId.value = fileId;
}

watch(
  () => props.activeFileId,
  (id) => {
    if (id != null && id !== activeId.value) select(id);
  }
);

/** 载入 pdf/图片的某一页 */
async function loadPage(): Promise<void> {
  const f = activeFile.value;
  if (!f) return;
  if (kind.value !== 'pdf' && kind.value !== 'image') return;
  loading.value = true;
  error.value = '';
  try {
    const url = kind.value === 'pdf' ? materialPdfPageUrl(f.file_id, pageNo.value) : f.download_url;
    // 必须走 data:（CSP 是 `img-src 'self' data:`，blob: 会被拦成一枚裂图——实测踩过）
    revokePage();
    pageUrl.value = await fetchAuthedDataUrl(url);
  } catch (e) {
    revokePage();
    error.value = errorMessage(e, '该原件无法预览，请下载后查看');
  } finally {
    loading.value = false;
  }
}

function goto(n: number): void {
  if (n < 1) return;
  if (pdfTotal.value && n > pdfTotal.value) return;
  pageNo.value = n;
  void loadPage();
}

/** 载入 docx 正文 */
async function loadDocx(): Promise<void> {
  const f = activeFile.value;
  if (!f) return;
  loading.value = true;
  error.value = '';
  try {
    const data = await fetchMaterialDocxHtml(f.file_id);
    docHtml.value = data.html || '';
    if (!docHtml.value) error.value = '该 docx 解析不出可读正文，请下载后查看';
  } catch (e) {
    error.value = errorMessage(e, '该 docx 无法预览，请下载后查看');
  } finally {
    loading.value = false;
  }
}

watch(
  [() => activeFile.value?.file_id, kind],
  () => {
    revokePage();
    pageNo.value = 1;
    docHtml.value = '';
    error.value = '';
    if (kind.value === 'docx') void loadDocx();
    else if (kind.value === 'pdf' || kind.value === 'image') void loadPage();
  },
  { immediate: true }
);

onBeforeUnmount(revokePage);
</script>

<style scoped>
.mdv {
  display: flex;
  flex-direction: column;
  gap: 10px;
  font-family: var(--adm-font);
}
/* 信息条：抽屉里 560px 宽会换行，所以用两列网格而不是横排 */
.mdv-info {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 6px 14px;
  padding: 10px 12px;
  border: 1px solid var(--adm-line-soft);
  border-radius: var(--adm-r-card);
  background: var(--adm-head-bg);
}
.mdv-info__item { display: flex; align-items: baseline; gap: 8px; font-size: 12px; }
.mdv-info__k { color: var(--adm-text-weak); flex-shrink: 0; }
.mdv-info__v { color: var(--adm-text); font-weight: 700; }

.mdv-tabs { display: flex; flex-wrap: wrap; gap: 6px; }
.mdv-tab {
  max-width: 100%;
  padding: 4px 10px;
  border: 1px solid var(--adm-line);
  border-radius: var(--adm-r-tag);
  background: var(--adm-surface);
  color: var(--adm-text-sub);
  font-family: var(--adm-font);
  font-size: 11.5px;
  cursor: pointer;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.mdv-tab.is-on { border-color: var(--adm-primary); color: var(--adm-primary); background: var(--adm-primary-weak, #eef1fe); }

/* P1-M2（2026-11-24）：放大/缩小工具条 */
.mdv-zoom {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 10px;
  border: 1px solid var(--adm-line-soft);
  border-radius: var(--adm-r-card);
  background: var(--adm-head-bg);
}
.mdv-zoom__btn {
  width: 30px;
  height: 28px;
  border: 1px solid var(--adm-line);
  border-radius: var(--adm-r-ctl);
  background: #fff;
  color: var(--adm-text);
  font-size: 16px;
  line-height: 1;
  cursor: pointer;
}
.mdv-zoom__btn:hover:not(:disabled) { border-color: var(--adm-primary); color: var(--adm-primary); }
.mdv-zoom__btn:disabled { opacity: 0.4; cursor: not-allowed; }
.mdv-zoom__val {
  min-width: 54px;
  padding: 3px 8px;
  border: none;
  background: none;
  color: var(--adm-text-mid);
  font-family: var(--adm-font);
  font-size: 12px;
  font-weight: 700;
  cursor: pointer;
}
.mdv-zoom__reset {
  margin-left: auto;
  padding: 3px 10px;
  border: 1px solid var(--adm-line);
  border-radius: var(--adm-r-tag);
  background: #fff;
  color: var(--adm-primary);
  font-family: var(--adm-font);
  font-size: 11.5px;
  cursor: pointer;
}

.mdv-stage {
  border: 1px solid var(--adm-line);
  border-radius: var(--adm-r-card);
  background: #f7f8fb;
  padding: 10px;
  overflow: auto;
  max-height: 62vh;
}
.mdv-empty, .mdv-error { margin: 0; padding: 14px; font-size: 12.5px; }
.mdv-empty { color: var(--adm-text-weak); }
.mdv-error {
  border: 1px solid #f3c4ae;
  border-radius: var(--adm-r-ctl);
  background: var(--adm-danger-weak);
  color: var(--adm-danger);
}

/* Word 式纸面：白底、居中、可上下滚 */
.mdv-paper {
  background: #fff;
  border: 1px solid var(--adm-line-soft);
  border-radius: var(--adm-r-ctl);
  padding: 18px 20px 8px;
  box-shadow: 0 1px 2px rgba(17, 24, 39, 0.04);
}
.mdv-html {
  font-size: 13.5px;
  line-height: 1.95;
  color: var(--adm-text);
  word-break: break-word;
}
.mdv-html :deep(img) { max-width: 100%; border-radius: var(--adm-r-ctl); }
.mdv-html :deep(h1), .mdv-html :deep(h2), .mdv-html :deep(h3) {
  margin: 16px 0 8px;
  font-size: 15px;
  color: var(--adm-text);
}
.mdv-html :deep(p) { margin: 8px 0; }
.mdv-html :deep(table) { width: 100%; border-collapse: collapse; font-size: 12.5px; }
.mdv-html :deep(th) { background: var(--adm-head-bg); text-align: left; padding: 8px; border: 1px solid var(--adm-line); }
.mdv-html :deep(td) { padding: 8px; border: 1px solid var(--adm-line); }
.mdv-foot-hint {
  margin: 10px 0 4px;
  padding-top: 8px;
  border-top: 1px dashed var(--adm-line-soft);
  font-size: 11px;
  color: var(--adm-text-weak);
}

.mdv-pdf { display: flex; flex-direction: column; gap: 8px; }
.mdv-pager { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.mdv-pg {
  padding: 4px 10px;
  border: 1px solid var(--adm-line);
  border-radius: var(--adm-r-ctl);
  background: #fff;
  color: var(--adm-text-sub);
  font-family: var(--adm-font);
  font-size: 12px;
  cursor: pointer;
}
.mdv-pg:hover:not(:disabled) { border-color: var(--adm-primary); color: var(--adm-primary); }
.mdv-pg:disabled { opacity: 0.45; cursor: not-allowed; }
.mdv-pg__now { font-size: 12px; color: var(--adm-text-sub); }
.mdv-pagebox {
  display: flex;
  justify-content: center;
  align-items: flex-start;
  min-height: 220px;
  background: #eef0f5;
  border-radius: var(--adm-r-ctl);
  padding: 8px;
}
.mdv-pageimg { max-width: 100%; border-radius: 4px; box-shadow: 0 1px 3px rgba(17, 24, 39, 0.12); }
/* 放大后：页框自己滚（横向+纵向），不再居中挤压 */
.mdv-pagebox.is-zoomed {
  justify-content: flex-start;
  overflow: auto;
}
.mdv-pagebox.is-zoomed .mdv-pageimg { max-width: none; }

/* P1-M（2026-11-24）：手机/窄平板适配——同一套查看器在 375–768px 下也要能读。
   只调尺寸，不改结构，保证三端观感一致。 */
@media (max-width: 768px) {
  .mdv { gap: 8px; }
  .mdv-info {
    gap: 4px 10px;
    padding: 8px 10px;
  }
  .mdv-info__item { font-size: 11.5px; gap: 6px; }
  .mdv-stage {
    max-height: 58vh;
    padding: 6px;
  }
  .mdv-paper { padding: 12px 12px 6px; }
  .mdv-html { font-size: 13px; line-height: 1.9; }
  .mdv-html :deep(h1), .mdv-html :deep(h2), .mdv-html :deep(h3) { font-size: 14px; }
  .mdv-tab { font-size: 11px; padding: 4px 8px; }
  .mdv-pg { font-size: 11.5px; padding: 4px 8px; }
  .mdv-pg__now { font-size: 11.5px; }
  .mdv-pagebox { padding: 4px; min-height: 160px; }
  .mdv-foot-hint { font-size: 10.5px; }
  /* 手机上放大按钮要够大好点（44px 是 iOS 推荐最小触控尺寸的一半，这里 34px 折中） */
  .mdv-zoom { gap: 6px; padding: 5px 8px; }
  .mdv-zoom__btn { width: 34px; height: 34px; font-size: 18px; }
  .mdv-zoom__val { min-width: 48px; font-size: 12.5px; }
  .mdv-zoom__reset { font-size: 11px; padding: 5px 10px; }
}
</style>
