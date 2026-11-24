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
        role="dialog"
        :aria-label="label"
        :style="popStyle"
        @mouseenter="onPopEnter"
        @mouseleave="onPopLeave"
      >
        <header class="mfh-head">
          <div>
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
          >{{ t.label }}</button>
        </nav>

        <div class="mfh-body">
          <img class="mfh-img" :src="cur.image" :alt="cur.label + ' 示意图'" loading="lazy" />
          <ul class="mfh-list">
            <li v-for="(p, i) in cur.points" :key="i" :class="{ warn: p.warn }">{{ p.text }}</li>
          </ul>
        </div>

        <footer class="mfh-foot">
          <span>{{ cur.foot }}</span>
        </footer>
      </div>
    </Teleport>
  </span>
</template>

<script setup lang="ts">
/**
 * 资料导入/上传的「格式说明」浮层（P2）
 *
 * 为什么做成一个共享组件：管理端有 3 个入口（上传试卷 / 批量导入 / 卡片导入 xlsx），
 * 学生端还有上传页，如果每个入口各写一份说明，改一次就要改四处，必然会漂移。
 *
 * 为什么不用 el-popover：Element Plus 在这一版里被多处定制，弹层层级/挂载点不好控制；
 * 这里改用 Teleport 到 body + 自己的定位（与 MaterialPreviewDrawer 同一套做法），
 * 不受父容器 overflow 裁剪，也不额外耦合组件库版本。
 *
 * 安全：正文全部是静态文案 + Vite 打包后的本地图片，没有任何用户输入进 DOM（不用 v-html），
 * 因此没有注入面；也不发外部请求。
 */
import { computed, onBeforeUnmount, ref } from 'vue';
import cardImg from '@/assets/materials-help/card_xlsx.png';
import lessonImg from '@/assets/materials-help/lesson_file.png';
import paperImg from '@/assets/materials-help/paper_flow.png';

type HelpKey = 'card' | 'lesson' | 'paper';

interface HelpPoint {
  text: string;
  warn?: boolean;
}

interface HelpTab {
  key: HelpKey;
  label: string;
  image: string;
  points: HelpPoint[];
  foot: string;
}

const props = withDefaults(
  defineProps<{
    /** 只展示某一类（管理端可只给卡片说明）；不传则三个页签都给 */
    only?: HelpKey | '';
    label?: string;
    title?: string;
    subtitle?: string;
    /** 弹层相对按钮的对齐方式 */
    align?: 'left' | 'right';
  }>(),
  {
    only: '',
    label: '查看导入格式说明',
    title: '资料导入格式说明',
    subtitle: '按你要导的东西选对应的页签：三种资料走三条不同的路，别把讲义塞进 Excel',
    align: 'left'
  }
);

const ALL: HelpTab[] = [
  {
    key: 'card',
    label: '卡片 Excel',
    image: cardImg,
    points: [
      { text: '一行 = 一张卡；「正面」「背面」两列必须有（也可写 题目/答案、问题/解析）' },
      { text: '整张表只能是一个科目 —— 科目在导入弹窗里选一次，不是逐行读' },
      { text: '分类、考点可留空：留空会按正文自动判定，认不出来会回退并提示，不会报错' },
      { text: '上限：≤500 行、≤5MB；文件内重复行会被跳过并列出', warn: true }
    ],
    foot: '适合：一句一问一答的知识点。讲义、试卷请不要用这个入口。'
  },
  {
    key: 'lesson',
    label: '讲义 / 文章',
    image: lessonImg,
    points: [
      { text: '支持 .docx 与文字型 .pdf；扫描件（图片型 pdf）会自动走 OCR，慢但不用守着' },
      { text: '有标题层级会自动生成章节大纲，讲义额外统计字数' },
      { text: '上传后先出草稿，确认才入库；正文会被清洗（去脚本/iframe）后再展示' },
      { text: '不支持：ppt、加密 pdf、压缩包内直接解析', warn: true }
    ],
    foot: '适合：成套讲义、专题文章。一个文件就是一篇，别把多篇塞进一个文件。'
  },
  {
    key: 'paper',
    label: '试卷',
    image: paperImg,
    points: [
      { text: '上传 pdf 原卷 → 解析出草稿 → 逐题核对题号/题干/选项 → 确认后才进题库' },
      { text: '答案可以事后单独上传（pdf / docx / xlsx / txt），核对后一次性写入' },
      { text: '题库里还没有这套卷时，先在「试卷管理」建卷，再回来关联' },
      { text: '学生端「能不能考」取决于投放位与开放窗口，不取决于有没有上传', warn: true }
    ],
    foot: '适合：整卷真题/模拟卷。单题请走题目导入，不要为了几道题建一套卷。'
  }
];

const tabs = computed(() => (props.only ? ALL.filter((t) => t.key === props.only) : ALL));
const active = ref<HelpKey>(tabs.value[0].key);
const cur = computed(() => ALL.find((t) => t.key === active.value) || ALL[0]);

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
  // P1-f：弹层紧贴按钮下沿（不再 +8），指针从按钮滑到弹层时不会有"空地"触发 leave
  anchor.value = { x: r.left, y: r.bottom };
}

const popStyle = computed(() => {
  const width = 720;
  const vw = typeof window === 'undefined' ? 1280 : window.innerWidth;
  let left = props.align === 'right' ? anchor.value.x + 28 - width : anchor.value.x;
  left = Math.max(12, Math.min(left, vw - width - 12));
  const top = Math.max(12, Math.min(anchor.value.y, (typeof window === 'undefined' ? 800 : window.innerHeight) - 240));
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
/* 用带 fallback 的变量：管理端命中 --adm-*，学生端自动退回中性色 */
.mfh-btn {
  width: 28px;
  height: 28px;
  border-radius: 50%;
  border: 1px solid var(--adm-primary-line, #c9d4e6);
  background: var(--adm-primary-weak, #eef3fb);
  color: var(--adm-primary, #2c58be);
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
  box-shadow: 0 4px 12px rgba(44, 88, 190, 0.18);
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
  background: #fff;
  border-radius: 14px;
  border: 1px solid #e3e7ef;
  box-shadow: 0 18px 48px rgba(16, 22, 34, 0.22);
  overflow: hidden;
  font-family: var(--adm-font, var(--font-body, -apple-system, 'Microsoft YaHei', sans-serif));
}
.mfh-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 12px;
  padding: 16px 18px 10px;
  background: linear-gradient(180deg, #f7f9fd, #fff);
  border-bottom: 1px solid #eef1f6;
}
.mfh-title {
  margin: 0;
  font-size: 17px;
  color: #1f2430;
}
.mfh-sub {
  margin: 6px 0 0;
  font-size: 12.5px;
  color: #6e7686;
  line-height: 1.5;
}
.mfh-x {
  border: 0;
  background: transparent;
  font-size: 15px;
  color: #8a92a4;
  cursor: pointer;
  padding: 2px 4px;
}
.mfh-tabs {
  display: flex;
  gap: 4px;
  padding: 10px 14px 0;
}
.mfh-tab {
  border: 1px solid transparent;
  background: #f2f4f9;
  color: #5a6273;
  border-radius: 8px 8px 0 0;
  padding: 7px 14px;
  font-size: 13px;
  cursor: pointer;
}
.mfh-tab.is-on {
  background: #fff;
  color: #2c58be;
  border-color: #e3e7ef;
  border-bottom-color: #fff;
  font-weight: 600;
}
.mfh-body {
  padding: 12px 18px 4px;
  max-height: min(62vh, 520px);
  overflow: auto;
}
.mfh-img {
  display: block;
  width: 100%;
  border-radius: 10px;
  border: 1px solid #eef1f6;
}
.mfh-list {
  margin: 12px 0 6px;
  padding-left: 20px;
  font-size: 13px;
  color: #3a4256;
  line-height: 1.75;
}
.mfh-list li.warn {
  color: #b8463c;
}
.mfh-foot {
  padding: 10px 18px 14px;
  font-size: 12.5px;
  color: #6e7686;
  border-top: 1px dashed #eef1f6;
}
</style>
