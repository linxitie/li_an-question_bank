<template>
  <span class="mfh">
    <button
      ref="btn"
      class="mfh-btn"
      type="button"
      :aria-expanded="open ? 'true' : 'false'"
      aria-haspopup="dialog"
      :aria-label="label"
      :title="label"
      @click.stop="toggle"
      @mouseenter="onBtnEnter"
      @mouseleave="onBtnLeave"
      @focus="onBtnEnter"
    >?</button>

    <Teleport to="body">
      <div v-if="open" class="mfh-mask" @click="close" />
      <div
        v-if="open"
        class="mfh-pop"
        :class="{ 'is-student': audience === 'student' }"
        role="dialog"
        :aria-label="label"
        :style="popStyle"
        @mouseenter="onPopEnter"
        @mouseleave="onPopLeave"
      >
        <header class="mfh-head">
          <div class="mfh-head__text">
            <h4 class="mfh-title">{{ title }}</h4>
            <p class="mfh-sub">{{ subtitle }}</p>
          </div>
          <button class="mfh-x" type="button" aria-label="关闭" @click="close">×</button>
        </header>

        <nav v-if="tabs.length > 1" class="mfh-tabs" role="tablist">
          <button
            v-for="t in tabs"
            :key="t.key"
            class="mfh-tab"
            :class="{ 'is-on': t.key === active }"
            role="tab"
            :aria-selected="t.key === active ? 'true' : 'false'"
            type="button"
            @click="active = t.key"
          >
            {{ t.label }}
            <span class="mfh-tab__n">{{ t.rows ? `${t.rows}` : t.ext }}</span>
          </button>
        </nav>

        <div class="mfh-body" @scroll.passive="() => {}">
          <!-- ① 能传什么：扩展名 / 上限一眼看到 -->
          <div class="mfh-accepts">
            <span class="mfh-accepts__label">能传</span>
            <span v-for="a in cur.accepts" :key="a" class="mfh-chip">{{ a }}</span>
          </div>

          <!-- ② 表头示意（卡片） -->
          <div v-if="cur.key === 'card'" class="mfh-table-wrap">
            <table class="mfh-table">
              <thead>
                <tr>
                  <th v-for="(h, i) in cardHeaders" :key="h" :class="{ 'is-key': i < 2 }">
                    {{ h }}<i v-if="i < 2" class="mfh-req">必填</i>
                  </th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="(row, r) in cardSample" :key="r">
                  <td v-for="(cell, c) in row" :key="c" :class="{ 'is-key': c < 2 }">{{ cell }}</td>
                </tr>
              </tbody>
            </table>
            <p class="mfh-table-note">
              第 3 行起都是你的数据；列顺序可以不同，导入时按「列映射」再确认一次。
            </p>
          </div>

          <!-- ③ 流程（其它类型） -->
          <ol v-else class="mfh-steps">
            <li v-for="(s, i) in cur.steps" :key="i">
              <span class="mfh-steps__no">{{ i + 1 }}</span>
              <span class="mfh-steps__text"><b>{{ s.title }}</b>{{ s.text }}</span>
            </li>
          </ol>

          <!-- ④ 规则 / 坑 -->
          <ul class="mfh-list">
            <li v-for="(p, i) in cur.rules" :key="i" :class="{ warn: p.warn }">{{ p.text }}</li>
          </ul>
        </div>

        <footer class="mfh-foot">
          <span class="mfh-foot__text">{{ cur.foot }}</span>
          <span class="mfh-foot__hint">按 Esc 关闭</span>
        </footer>
      </div>
    </Teleport>
  </span>
</template>

<script setup lang="ts">
/**
 * 资料导入/上传的「格式说明」浮层（P2 建、2026-11-25 重做内容与画面）
 *
 * 为什么重做：① 入口收敛后「文章」已并入「导入资料」并**自动解析正文**，而讲义只留原件，
 * 两者行为不同却被写在一个页签里；② 卡片已经能一键下模板，说明里没有；③ 原来靠 3 张静态
 * PNG 示意，图一旦改版就与真实表头/流程不符（图还在 `src/assets/materials-help/`，但不再引用）。
 * 现在改成**用 HTML 画表头示意与流程**：与解析规则同一份数据（表头取自 `--app` 模板常量同源），
 * 改文案就是改数据，不会再出现"图里是旧的"。
 *
 * 人群差异：管理端全量 4 个页签（卡片/讲义/文章/试卷）；学生端只有卡片，
 * 且口径不同（≤200 行、50 张/天、免审批 vs 待审），用 `audience` 切换。
 *
 * 安全：全静态文案，无 v-html、无外部请求。
 */
import { computed, onBeforeUnmount, ref } from 'vue';

type HelpKey = 'card' | 'lesson' | 'article' | 'paper';

interface Rule {
  text: string;
  warn?: boolean;
}
interface Step {
  title: string;
  text: string;
}
interface HelpTab {
  key: HelpKey;
  label: string;
  /** 页签右上角的小字（扩展名或行数上限） */
  ext: string;
  rows: string;
  accepts: string[];
  steps: Step[];
  rules: Rule[];
  foot: string;
}

const props = withDefaults(
  defineProps<{
    /** 只展示某一类；不传 = 该人群全部页签 */
    only?: HelpKey | '';
    /** 面向谁：管理端（全量）/ 学生端（只有卡片，口径不同） */
    audience?: 'admin' | 'student';
    label?: string;
    title?: string;
    subtitle?: string;
    align?: 'left' | 'right';
  }>(),
  {
    only: '',
    audience: 'admin',
    label: '查看导入格式说明',
    title: '资料导入格式说明',
    subtitle: '先看「能传什么」，再看「会得到什么」；四种资料走四条不同的路，别把讲义塞进 Excel',
    align: 'left'
  }
);

/** 卡片表头（与 `src/utils/cardXlsxTemplate.ts` 的模板、以及列映射关键词同源） */
const cardHeaders = ['正面', '背面', '分类', '考点', '封面'];
const cardSample = [
  ['人民警察使用警械的原则是什么？', '依法、适度、必要，先警告后使用…', '基础知识', '警械使用', ''],
  ['治安管理处罚的种类有哪几类？', '警告、罚款、行政拘留、吊销许可证', '基础知识', '治安管理', '']
];

const ADMIN_TABS: HelpTab[] = [
  {
    key: 'card',
    label: '卡片 Excel',
    ext: '.xlsx',
    rows: '≤500 行',
    accepts: ['.xlsx', '≤5MB', '≤500 行', '一张表 = 一个科目'],
    steps: [],
    rules: [
      { text: '「正面」「背面」两列必须有；列名也可写 题目/答案、问题/解析，系统会认' },
      { text: '分类、考点、封面可留空：留空按正文自动判定，认不出来会回退并给警告，不阻断入库' },
      { text: '入库后是「未上架」，在列表里核对着色、上架后才对学生可见' },
      { text: '超过 500 行、超过 5MB、或正面/背面为空的行会被跳过并列出原因', warn: true }
    ],
    foot: '点弹窗里的「下载模板」可拿到只有这 5 列表头的空表头，填完直接导入。'
  },
  {
    key: 'lesson',
    label: '讲义',
    ext: '.docx/.pdf',
    rows: '≤50 个/批',
    accepts: ['.docx', '.pdf', 'PDF ≤60MB', '其它 ≤20MB', '≤50 个/批'],
    steps: [
      { title: '上传原件：', text: 'docx / pdf 直接留档，不抽正文——预览时服务端把 docx 排成网页、pdf 逐页转图' },
      { title: '自动带元数据：', text: 'docx 有标题层级就生成章节大纲；页数取 PDF 真实页数或 LibreOffice 排版结果' },
      { title: '落库为上架状态：', text: '按弹窗里「立即上架」开关决定；不勾就是未上架，核对后再点上架' }
    ],
    rules: [
      { text: '同名 docx + pdf 会被配成「主件 + 附件」一条资料，不会重复建两条' },
      { text: '讲义不出「正文」：学生端看到的是原件视图；要正文请改用「文章」类型' },
      { text: '不支持：ppt、加密 pdf、压缩包内的文件（请先解压再传）', warn: true }
    ],
    foot: '一个文件 = 一份讲义；成套多章请拆成多个文件，别把整本书塞进一个 docx。'
  },
  {
    key: 'article',
    label: '文章',
    ext: '.docx/.pdf',
    rows: '解析正文',
    accepts: ['.docx', '文字型 .pdf', '扫描件走 OCR', 'PDF ≤60MB'],
    steps: [
      { title: '上传：', text: '逐篇上传（解析是 CPU 活，前端最多 2 篇并行，别一次甩 50 篇）' },
      { title: '解析正文：', text: 'docx 秒级；扫描件自动 OCR，约 10 秒/页（41 页 ≈ 6.5 分钟），期间队列显示「解析中」' },
      { title: '自动入库：', text: '解析成功后自动建成「未上架」文章，正文可直接在学生端「内容」页阅读' }
    ],
    rules: [
      { text: '文章与讲义的区别就在这一步：文章会抽出正文，讲义只留原件' },
      { text: '同名 docx + pdf 仍然只建一条：docx 走解析，pdf 作为附件留档' },
      { text: '解析失败（加密/损坏/超时）会在队列里给出原因，不影响其它文件', warn: true }
    ],
    foot: '适合：专题文章、时评、政策解读。一个文件就是一篇。'
  },
  {
    key: 'paper',
    label: '试卷',
    ext: '.docx/.pdf',
    rows: '自动建卷',
    accepts: ['.docx', '.pdf', '答案：pdf/docx/xlsx/txt', 'PDF ≤60MB'],
    steps: [
      { title: '上传原卷：', text: 'docx / 文字版 pdf 当场拆题出草稿；扫描件转后台 OCR（约 10 秒/页）' },
      { title: '自动建卷：', text: '投放位含「考试页」且文件名能解析出年份/地区时才自动建卷，否则只提示、不阻断上传' },
      { title: '逐题核对：', text: '在「导题确认」抽屉里核对题号/题干/选项，确认后才进题库' },
      { title: '答案：', text: '可同批传一份（仅单张卷时自动解析），也可事后在列表点「补答案」' }
    ],
    rules: [
      { text: '**优先用 Word（.docx）**：文本直接读，几秒出草稿；扫描版 PDF 要逐页 OCR（实测约 20–30 秒/20 页），能转 Word 就先转', warn: true },
      { text: '答案与试卷不符会被拦下（年份/地区冲突、题号覆盖 <60%、与卷内已有答案冲突 ≥50%）' },
      { text: '答案文件支持 pdf / docx / xlsx / xls / txt / csv；PDF ≤60MB、其它 ≤20MB' },
      { text: '学生「能不能考」取决于投放位 + 开放窗口，不取决于有没有上传' }
    ],
    foot: '适合整卷真题/模拟卷；几道题请走题目导入，不要为它建一套卷。'
  }
];

const STUDENT_TABS: HelpTab[] = [
  {
    key: 'card',
    label: '卡片',
    ext: '.xlsx/.csv',
    rows: '≤200 行',
    accepts: ['.xlsx', '.csv', '≤5MB', '≤200 行', '50 张/天'],
    steps: [],
    rules: [
      { text: '「正面」「背面」两列必须有；分类、考点、难度、封面可留空（分类留空按正文自动判定）' },
      { text: '逐张创建：正面 ≤120 字、背面 ≤600 字；背面为空时必须配图（png/jpg/webp，≤5MB，最多 2 张）' },
      { text: '两种方式都是**上传即公开**（2026-11-25 起免审），传完在资料页就能看到' },
      { text: '配额：每人每天 50 张、累计最多 500 张；与已有内容重复的会被跳过', warn: true }
    ],
    foot: '建议先用 Excel 批量导入把卡片攒起来；只想补一两张时用「逐张创建」更快。'
  }
];

/**
 * 学生/老师端：2026-11-25 起上传能力与管理端**完全一致**（讲义/文章/试卷 + 卡片表格），
 * 所以直接复用管理端四个页签，只在最前面加一条只进我的资料库的口径说明。
 * 不再单独维护一套学生文案——那两套文案这次已经漂移过一次。
 */
const PRIVATE_NOTE = { text: '这里的上传只进**你自己的资料库**，别的账号看不到；老师可在「发布资料」里下发给学生' };
const ALL = computed(() => {
  if (props.audience === 'admin') return ADMIN_TABS;
  return ADMIN_TABS.map((t) => ({ ...t, rules: [PRIVATE_NOTE, ...t.rules] }));
});
const tabs = computed(() => (props.only ? ALL.value.filter((t) => t.key === props.only) : ALL.value));
const active = ref<HelpKey>(tabs.value[0]?.key ?? 'card');
const cur = computed<HelpTab>(() => tabs.value.find((t) => t.key === active.value) || tabs.value[0] || ADMIN_TABS[0]);

const open = ref(false);
const btn = ref<HTMLElement | null>(null);
const anchor = ref({ x: 0, y: 0 });
let closeTimer: number | undefined;
/** 指针是否在按钮 / 弹层内。两边任一为 true 就不关，避免"穿过空隙→关→再开"的闪烁 */
const inside = { btn: false, pop: false };

function measure() {
  const el = (btn.value as HTMLElement | null) || null;
  if (!el) return;
  const r = el.getBoundingClientRect();
  // 弹层紧贴按钮下沿（不再 +8），指针从按钮滑到弹层时不会有"空地"触发 leave
  anchor.value = { x: r.left, y: r.bottom };
}

const popStyle = computed(() => {
  const width = 780;
  const vw = typeof window === 'undefined' ? 1280 : window.innerWidth;
  let left = props.align === 'right' ? anchor.value.x + 28 - width : anchor.value.x;
  left = Math.max(12, Math.min(left, vw - width - 12));
  const top = Math.max(12, Math.min(anchor.value.y, (typeof window === 'undefined' ? 800 : window.innerHeight) - 260));
  return { left: `${left}px`, top: `${top}px`, width: `${Math.min(width, vw - 24)}px` };
});

function cancelClose() {
  window.clearTimeout(closeTimer);
}
function openNow() {
  cancelClose();
  if (!open.value) {
    measure();
    open.value = true;
  }
}
function scheduleClose() {
  cancelClose();
  // 500ms 缓冲：够用户从按钮滑进弹层，又不会显得"关不掉"
  closeTimer = window.setTimeout(() => {
    if (!inside.btn && !inside.pop) open.value = false;
  }, 500);
}
function toggle() {
  cancelClose();
  measure();
  open.value = !open.value;
  if (!open.value) {
    inside.btn = false;
    inside.pop = false;
  }
}
function close() {
  open.value = false;
  inside.btn = false;
  inside.pop = false;
}
function onBtnEnter() {
  inside.btn = true;
  openNow();
}
function onBtnLeave() {
  inside.btn = false;
  scheduleClose();
}
function onPopEnter() {
  inside.pop = true;
  cancelClose();
}
function onPopLeave() {
  inside.pop = false;
  scheduleClose();
}
function onKey(e: KeyboardEvent) {
  if (e.key === 'Escape') close();
}
if (typeof window !== 'undefined') window.addEventListener('keydown', onKey);
onBeforeUnmount(() => {
  window.clearTimeout(closeTimer);
  if (typeof window !== 'undefined') window.removeEventListener('keydown', onKey);
});
</script>

<style scoped>
.mfh {
  display: inline-flex;
  align-items: center;
}
/* 2026-11-25：改用全局 --app-* 令牌（管理端深蓝；学生端自动回落到中性色） */
.mfh-btn {
  width: 28px;
  height: 28px;
  border-radius: 50%;
  border: 1px solid var(--adm-primary-line, var(--app-brand-line, #c9d4e6));
  background: var(--adm-primary-weak, var(--app-brand-weak, #eef2f9));
  color: var(--adm-primary, var(--app-brand, #1a2b5f));
  font-weight: 700;
  font-size: 15px;
  line-height: 1;
  cursor: help;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  transition: transform 0.12s ease, box-shadow 0.12s ease;
}
.mfh-btn:hover,
.mfh-btn:focus-visible {
  transform: translateY(-1px);
  box-shadow: 0 4px 12px rgba(26, 43, 95, 0.2);
  outline: none;
}
.mfh-mask {
  position: fixed;
  inset: 0;
  z-index: 2400;
  background: rgba(16, 22, 34, 0.18);
}
.mfh-pop {
  position: fixed;
  z-index: 2401;
  background: var(--app-surface, #fff);
  border-radius: var(--app-r-card, 14px);
  border: 1px solid var(--app-line, #e6eaf2);
  box-shadow: 0 18px 48px rgba(16, 22, 34, 0.22);
  overflow: hidden;
  font-family: var(--app-font, 'Microsoft YaHei', sans-serif);
  color: var(--app-text, #1a2030);
}
.mfh-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 12px;
  padding: 15px 18px 11px;
  background: linear-gradient(180deg, #f7f9fc, #fff);
  border-bottom: 1px solid var(--app-line, #e6eaf2);
}
.mfh-head__text {
  min-width: 0;
}
.mfh-title {
  margin: 0;
  font-size: 17px;
  color: var(--app-brand, #1a2b5f);
  letter-spacing: 0.2px;
}
.mfh-sub {
  margin: 6px 0 0;
  font-size: 12.5px;
  color: var(--app-text-sub, #5f6b80);
  line-height: 1.55;
}
.mfh-x {
  flex: none;
  border: 0;
  background: transparent;
  font-size: 16px;
  color: var(--app-text-weak, #6b7387);
  cursor: pointer;
  padding: 2px 4px;
}
.mfh-x:hover {
  color: var(--app-brand, #1a2b5f);
}
.mfh-tabs {
  display: flex;
  gap: 4px;
  padding: 10px 14px 0;
  border-bottom: 1px solid var(--app-line, #e6eaf2);
}
.mfh-tab {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  border: 1px solid transparent;
  background: var(--app-line-soft, #eef1f7);
  color: var(--app-text-sub, #5f6b80);
  border-radius: 9px 9px 0 0;
  padding: 8px 14px;
  font-size: 13px;
  cursor: pointer;
  transition: background 0.15s, color 0.15s;
}
.mfh-tab:hover {
  color: var(--app-brand, #1a2b5f);
}
.mfh-tab.is-on {
  background: #fff;
  color: var(--app-brand, #1a2b5f);
  border-color: var(--app-line, #e6eaf2);
  border-bottom-color: #fff;
  font-weight: 700;
  margin-bottom: -1px;
}
.mfh-tab__n {
  font-size: 11px;
  font-weight: 500;
  color: var(--app-text-weak, #6b7387);
  background: #fff;
  border: 1px solid var(--app-line, #e6eaf2);
  border-radius: 6px;
  padding: 1px 5px;
}
.mfh-tab.is-on .mfh-tab__n {
  color: var(--app-brand, #1a2b5f);
  border-color: var(--app-brand-line, #d5deec);
  background: var(--app-brand-weak, #eef2f9);
}
.mfh-body {
  padding: 14px 18px 6px;
  max-height: min(58vh, 460px);
  overflow: auto;
}
/* 能传什么 */
.mfh-accepts {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  margin-bottom: 12px;
}
.mfh-accepts__label {
  font-size: 12px;
  font-weight: 700;
  color: var(--app-text-sub, #5f6b80);
  margin-right: 2px;
}
.mfh-chip {
  font-size: 12px;
  color: var(--app-brand, #1a2b5f);
  background: var(--app-brand-weak, #eef2f9);
  border: 1px solid var(--app-brand-line, #d5deec);
  border-radius: 999px;
  padding: 2px 9px;
  white-space: nowrap;
}
/* 表头示意 */
.mfh-table-wrap {
  border: 1px solid var(--app-line, #e6eaf2);
  border-radius: 10px;
  overflow: hidden;
  margin-bottom: 10px;
}
.mfh-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12px;
}
.mfh-table th,
.mfh-table td {
  border-bottom: 1px solid var(--app-line-soft, #eef1f7);
  padding: 7px 9px;
  text-align: left;
  color: var(--app-text-sub, #5f6b80);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 190px;
}
.mfh-table th {
  background: #f7f9fc;
  font-weight: 700;
  color: var(--app-text, #1a2030);
}
.mfh-table th.is-key {
  color: var(--app-brand, #1a2b5f);
}
.mfh-table td.is-key {
  color: var(--app-text, #1a2030);
}
.mfh-req {
  font-style: normal;
  font-size: 10px;
  font-weight: 600;
  color: #fff;
  background: var(--app-accent, #c41e3a);
  border-radius: 4px;
  padding: 0 4px;
  margin-left: 4px;
  vertical-align: 1px;
}
.mfh-table-note {
  margin: 0;
  padding: 7px 9px;
  font-size: 11.5px;
  color: var(--app-text-weak, #6b7387);
  background: #fcfdff;
}
/* 流程 */
.mfh-steps {
  margin: 0 0 12px;
  padding: 0;
  list-style: none;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.mfh-steps li {
  display: flex;
  gap: 9px;
  align-items: flex-start;
  font-size: 12.5px;
  line-height: 1.7;
  color: var(--app-text-sub, #5f6b80);
}
.mfh-steps__no {
  flex: none;
  width: 19px;
  height: 19px;
  border-radius: 50%;
  background: var(--app-brand, #1a2b5f);
  color: #fff;
  font-size: 11px;
  font-weight: 700;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  margin-top: 2px;
}
.mfh-steps__text b {
  color: var(--app-text, #1a2030);
}
/* 规则 */
.mfh-list {
  margin: 0 0 6px;
  padding-left: 18px;
  font-size: 12.5px;
  color: var(--app-text-sub, #5f6b80);
  line-height: 1.8;
}
.mfh-list li + li {
  margin-top: 2px;
}
.mfh-list li.warn {
  color: var(--app-danger, #c2410c);
}
.mfh-foot {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  padding: 9px 18px 12px;
  font-size: 12px;
  border-top: 1px dashed var(--app-line, #e6eaf2);
  background: #fcfdff;
}
.mfh-foot__text {
  color: var(--app-text-sub, #5f6b80);
  line-height: 1.6;
}
.mfh-foot__hint {
  flex: none;
  color: var(--app-text-weak, #6b7387);
}
@media (max-width: 640px) {
  .mfh-body {
    max-height: 62vh;
  }
  .mfh-foot__hint {
    display: none;
  }
}

/* 学生端（乙：只统一骨架、保留科目色）：说明层不抢品牌深蓝，
   标题/页签/步骤号改中性色，避免学生页里突然冒出一块"管理端蓝" */
.mfh-pop.is-student .mfh-title {
  color: var(--app-text, #1a2030);
}
.mfh-pop.is-student .mfh-chip {
  color: var(--app-text, #1a2030);
  background: #f4f6fa;
  border-color: var(--app-line, #e6eaf2);
}
.mfh-pop.is-student .mfh-tab.is-on {
  color: var(--app-text, #1a2030);
}
.mfh-pop.is-student .mfh-tab.is-on .mfh-tab__n {
  color: var(--app-text, #1a2030);
  background: #f4f6fa;
  border-color: var(--app-line, #e6eaf2);
}
.mfh-pop.is-student .mfh-steps__no {
  background: #5f6b80;
}
.mfh-pop.is-student .mfh-table th.is-key {
  color: var(--app-text, #1a2030);
}
</style>
