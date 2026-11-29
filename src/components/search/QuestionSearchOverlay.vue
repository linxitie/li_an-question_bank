<template>
  <Teleport to="body">
    <div v-if="st.open" class="qs-layer" role="dialog" aria-modal="true" aria-label="题库检索">
      <div class="qs-mask" @click="close" />
      <section class="qs-panel">
        <header class="qs-head">
          <div class="qs-title">
            <b>题库检索</b>
            <span class="qs-sub">题干 / 标签 / 来源；只搜已发布题目</span>
          </div>
          <button class="qs-x" type="button" aria-label="关闭" @click="close">✕</button>
        </header>

        <div class="qs-searchbar">
          <span class="qs-icon" aria-hidden="true">⌕</span>
          <input
            ref="input"
            v-model="keyword"
            class="qs-input"
            type="search"
            placeholder="输入题干关键词，例如：警械、行政复议、比例原则"
            aria-label="检索题目"
            @keydown.enter.prevent="runNow"
            @keydown.esc="close"
          />
          <button v-if="keyword" class="qs-clear" type="button" aria-label="清空" @click="clear">✕</button>
        </div>

        <div v-if="!keyword.trim() && recent.length" class="qs-recent">
          <span class="qs-recent__label">最近搜索</span>
          <button v-for="w in recent" :key="w" class="qs-chip" type="button" @click="pick(w)">{{ w }}</button>
        </div>

        <div class="qs-body">
          <p v-if="loading" class="qs-status">检索中…</p>
          <p v-else-if="keyword.trim()" class="qs-status">
            命中 {{ total }} 题
            <span v-if="total > items.length" class="qs-status__more">· 只显示前 {{ items.length }} 条</span>
          </p>
          <p v-else class="qs-status">输入关键词开始检索（题干 / 标签 / 来源）</p>

          <div v-if="keyword.trim() && !loading && !items.length" class="qs-empty">
            <span>🔍</span>
            <p>没有找到「{{ keyword.trim() }}」相关题目</p>
          </div>

          <article v-for="q in items" :key="q.question_id" class="qs-item">
            <p class="qs-item__stem" v-html="hl(q.question_content)" />
            <div class="qs-item__meta">
              <span v-if="q.year" class="qs-tag">{{ q.year }} 年</span>
              <span v-if="q.source" class="qs-tag qs-tag--soft">{{ q.source }}</span>
              <span v-if="q.point_id" class="qs-tag qs-tag--soft">考点 #{{ q.point_id }}</span>
              <button
                v-if="q.point_id"
                class="qs-go"
                type="button"
                @click="practice(q)"
              >练这个考点 →</button>
            </div>
          </article>
        </div>
      </section>
    </div>
  </Teleport>
</template>

<script setup lang="ts">
/**
 * 题库检索面板（D22，2026-11-25）
 *
 * 数据源：`GET /api/questions/?keyword=&page_size=20`（后端本来就支持 keyword：
 * 题干 / 标签 / 来源三列 LIKE，见 `catalog/questions.py:176-183`）。
 * 为什么复用这个接口而不是新写：它已是学生可访问的公开列表（只查 `status=1`），
 * 权限口径一致，不必再开一个"学生搜索"专用端点。
 */
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue';
import { useRouter } from 'vue-router';
import { highlightHtml, splitKeywords, stripHtml } from '@/utils/materialSearch';
import { loadRecentSearches, pushRecentSearch } from '@/utils/recentSearch';
import { closeQuestionSearch, questionSearchState } from '@/utils/questionSearchState';

interface QuestionHit {
  question_id: number;
  question_content: string;
  type_name?: string | null;
  year?: number | null;
  source?: string | null;
  point_id?: number | null;
  subject_id?: number | null;
}

const st = questionSearchState;
const router = useRouter();
const keyword = ref('');
const items = ref<QuestionHit[]>([]);
const total = ref(0);
const loading = ref(false);
const recent = ref<string[]>([]);
const input = ref<HTMLInputElement | null>(null);
const words = computed(() => splitKeywords(keyword.value));
let timer: number | undefined;

const SUBJECT_CODE: Record<number, string> = { 1: 'xc', 2: 'sl', 3: 'ga' };

function authHeaders(): Record<string, string> {
  const auth = (window as any).__VTJ_AUTH__;
  try {
    return auth?.getAuthHeaders?.() || {};
  } catch {
    return {};
  }
}

function hl(text?: string | null): string {
  // 题干里混着 <p>/<img>：先压成纯文本，再统一转义 + 高亮（否则会把标签当内容显示）
  return highlightHtml(stripHtml(text || ''), words.value);
}

async function runSearch(): Promise<void> {
  const kw = keyword.value.trim();
  if (!kw) {
    items.value = [];
    total.value = 0;
    return;
  }
  loading.value = true;
  try {
    const url = `/api/questions/?keyword=${encodeURIComponent(kw)}&page=1&page_size=20`;
    const res = await fetch(url, { headers: authHeaders() });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    items.value = (data.items || []) as QuestionHit[];
    total.value = Number(data.total || 0);
    if (total.value > 0) recent.value = pushRecentSearch(kw);
  } catch (e) {
    console.warn('[QuestionSearch] 检索失败', e);
    items.value = [];
    total.value = 0;
  } finally {
    loading.value = false;
  }
}

function runNow(): void {
  window.clearTimeout(timer);
  void runSearch();
}

function pick(w: string): void {
  keyword.value = w;
  runNow();
}

function clear(): void {
  window.clearTimeout(timer);
  keyword.value = '';
  items.value = [];
  total.value = 0;
  input.value?.focus();
}

function close(): void {
  closeQuestionSearch();
}

/** 找到题 → 去练它所属的考点（没有 point 就回题库页） */
function practice(q: QuestionHit): void {
  const code = SUBJECT_CODE[Number(q.subject_id)] || 'ga';
  close();
  if (q.point_id) {
    void router.push({ path: '/exercise', query: { subject: code, kpId: String(q.point_id) } });
  } else {
    void router.push({ path: '/exercise', query: { subject: code } });
  }
}

watch(
  () => st.open,
  async (open) => {
    if (!open) return;
    keyword.value = st.keyword || '';
    recent.value = loadRecentSearches();
    await nextTick();
    input.value?.focus();
    if (keyword.value.trim()) runNow();
  },
  { immediate: true }
);

watch(keyword, () => {
  window.clearTimeout(timer);
  timer = window.setTimeout(() => void runSearch(), 300);
});

function onKey(e: KeyboardEvent): void {
  if (e.key === 'Escape' && st.open) close();
}
if (typeof window !== 'undefined') window.addEventListener('keydown', onKey);
onBeforeUnmount(() => {
  window.clearTimeout(timer);
  if (typeof window !== 'undefined') window.removeEventListener('keydown', onKey);
});
</script>

<style scoped>
.qs-layer {
  position: fixed;
  inset: 0;
  z-index: 3200;
  display: flex;
  align-items: flex-start;
  justify-content: center;
  padding: 8vh 16px 24px;
}
.qs-mask {
  position: absolute;
  inset: 0;
  background: rgba(15, 23, 42, 0.42);
}
.qs-panel {
  position: relative;
  width: min(860px, 96vw);
  max-height: 80vh;
  display: flex;
  flex-direction: column;
  background: #fff;
  border-radius: 16px;
  box-shadow: 0 24px 60px rgba(15, 23, 42, 0.32);
  overflow: hidden;
  font-family: var(--app-font, 'Microsoft YaHei', sans-serif);
}
.qs-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  padding: 14px 16px 10px;
  border-bottom: 1px solid var(--app-line, #e6eaf2);
  background: linear-gradient(180deg, #f7f9fc, #fff);
}
.qs-title b {
  font-size: 16px;
  color: var(--app-brand, #1a2b5f);
}
.qs-sub {
  margin-left: 8px;
  font-size: 12px;
  color: var(--app-text-sub, #5f6b80);
}
.qs-x {
  border: 0;
  background: none;
  font-size: 15px;
  color: var(--app-text-weak, #6b7387);
  cursor: pointer;
}
.qs-searchbar {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 12px 16px;
  padding: 0 12px;
  height: 40px;
  border: 1px solid var(--app-line, #e6eaf2);
  border-radius: 999px;
  background: #f7f9fc;
}
.qs-icon {
  font-size: 15px;
  color: var(--app-text-weak, #6b7387);
}
.qs-input {
  flex: 1;
  min-width: 0;
  border: 0;
  background: transparent;
  font-size: 14px;
  color: var(--app-text, #1a2030);
  outline: none;
}
.qs-input::-webkit-search-cancel-button {
  display: none;
}
.qs-clear {
  border: 0;
  background: none;
  color: var(--app-text-weak, #6b7387);
  cursor: pointer;
}
.qs-recent {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  padding: 0 16px 10px;
}
.qs-recent__label {
  font-size: 12px;
  color: var(--app-text-weak, #6b7387);
}
.qs-chip {
  border: 1px solid var(--app-line, #e6eaf2);
  background: #fff;
  color: var(--app-text-sub, #5f6b80);
  border-radius: 999px;
  padding: 3px 10px;
  font-size: 12px;
  cursor: pointer;
}
.qs-body {
  padding: 4px 16px 16px;
  overflow: auto;
}
.qs-status {
  margin: 6px 2px 10px;
  font-size: 12.5px;
  font-weight: 700;
  color: var(--app-strong, #2c58be);
}
.qs-status__more {
  font-weight: 500;
  color: var(--app-text-weak, #6b7387);
}
.qs-empty {
  padding: 36px 0;
  text-align: center;
  color: var(--app-text-sub, #5f6b80);
  font-size: 13px;
}
.qs-empty span {
  font-size: 26px;
}
.qs-item {
  padding: 10px 12px;
  margin-bottom: 8px;
  border: 1px solid var(--app-line, #e6eaf2);
  border-radius: 12px;
  background: #fff;
}
.qs-item__stem {
  margin: 0;
  font-size: 13.5px;
  line-height: 1.65;
  color: var(--app-text, #1a2030);
  display: -webkit-box;
  -webkit-line-clamp: 3;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.qs-item__meta {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-top: 8px;
}
.qs-tag {
  font-size: 11.5px;
  color: var(--app-brand, #1a2b5f);
  background: var(--app-brand-weak, #eef2f9);
  border: 1px solid var(--app-brand-line, #d5deec);
  border-radius: 6px;
  padding: 1px 7px;
}
.qs-tag--soft {
  color: var(--app-text-sub, #5f6b80);
  background: #f7f9fc;
  border-color: var(--app-line, #e6eaf2);
}
.qs-go {
  margin-left: auto;
  border: 1px solid var(--app-brand, #1a2b5f);
  background: var(--app-brand, #1a2b5f);
  color: #fff;
  border-radius: 8px;
  padding: 5px 12px;
  font-size: 12.5px;
  cursor: pointer;
}
:deep(mark.ms-hit) {
  background: #fff2b8;
  color: inherit;
  border-radius: 3px;
  padding: 0 1px;
}
@media (max-width: 640px) {
  .qs-layer {
    padding: 0;
    align-items: stretch;
  }
  .qs-panel {
    width: 100%;
    max-height: 100vh;
    border-radius: 0;
  }
}
</style>
