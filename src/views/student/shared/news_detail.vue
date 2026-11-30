<template>
  <div
    class="news-detail-page"
    :class="[`reader-theme-${readerTheme}`, `reader-size-${readerFont}`]">
    <div class="reader-progress" aria-hidden="true">
      <span :style="{ width: `${progress}%` }"></span>
    </div>

    <header class="detail-head">
      <button class="back-btn" type="button" aria-label="返回" @click="goBack">
        ←
      </button>
      <h1>新闻详情</h1>
    </header>

    <div v-if="item" class="reader-toolbar" role="toolbar" aria-label="阅读设置">
      <span class="reader-toolbar__time">{{ readingMinutes }} 分钟阅读</span>
      <span class="reader-toolbar__divider"></span>
      <div class="reader-font-switch" aria-label="正文字号">
        <button
          v-for="option in fontOptions"
          :key="option.value"
          type="button"
          :class="{ active: readerFont === option.value }"
          :aria-pressed="readerFont === option.value"
          @click="setReaderFont(option.value)">
          {{ option.label }}
        </button>
      </div>
      <button type="button" class="reader-theme-btn" @click="toggleReaderTheme">
        {{ readerTheme === 'dark' ? '☀ 浅色' : '☾ 深色' }}
      </button>
    </div>

    <div v-if="error" class="state error">
      <p>{{ error }}</p>
      <button type="button" @click="load">重试</button>
    </div>
    <div v-else-if="loading" class="state">加载中...</div>

    <article v-else-if="item" class="detail-card">
      <div class="title-row">
        <h2>{{ item.title }}</h2>
        <button
          class="fav-btn"
          :class="{ active: item.is_favorited }"
          type="button"
          :aria-label="item.is_favorited ? '取消收藏' : '收藏'"
          @click="toggleFavorite">
          {{ item.is_favorited ? '★' : '☆' }}
        </button>
      </div>

      <div class="meta">
        <span>{{ sourceLabel(item.source) }}</span>
        <span v-if="item.business_category" class="meta-tag">{{ item.business_category }}</span>
        <span v-if="item.region" class="meta-tag meta-tag--region">{{ item.region }}</span>
        <span>{{ formatDate(item.publish_date) }}</span>
      </div>

      <p v-if="favoriteError" class="favorite-error">{{ favoriteError }}</p>

      <NewsAICard
        v-if="hasAi"
        :summary="item.ai_summary"
        :exam-points="item.ai_exam_points"
        :entities="item.ai_entities" />

      <div ref="contentEl" class="content" v-html="renderedContent"></div>

      <div
        v-if="selectionMenuVisible"
        class="selection-menu"
        :style="{ top: menuPos.y + 'px', left: menuPos.x + 'px' }"
        @mousedown.prevent>
        <button
          v-for="color in colors"
          :key="color"
          type="button"
          class="color-dot"
          :style="{ background: color }"
          :aria-label="`使用${color}划线`"
          @click="applyHighlight(color)" />
        <button type="button" class="note-btn" @click="openNoteInput">
          写想法
        </button>
        <button type="button" class="clip-btn" @click="saveSelectedClip">
          加入金句库
        </button>
      </div>

      <div v-if="noteInputVisible" class="note-input">
        <textarea
          v-model="noteText"
          rows="3"
          placeholder="记录你的想法…"
          @blur="saveNote" />
        <div class="note-input__actions">
          <button type="button" @click="noteInputVisible = false">取消</button>
          <button type="button" class="save" @click="saveNote">保存</button>
        </div>
      </div>

      <div v-if="notes.length" class="notes-section">
        <h3>我的笔记（{{ notes.length }}）</h3>
        <div v-for="note in notes" :key="note.note_id" class="note-item">
          <blockquote v-if="note.quote_text" :style="renderNoteStyle(note)">
            {{ note.quote_text }}
          </blockquote>
          <p v-if="note.note_text">{{ note.note_text }}</p>
          <button
            type="button"
            class="note-delete"
            @click="removeNote(note.note_id)">
            删除
          </button>
        </div>
      </div>

      <section class="clip-section">
        <div class="section-title">
          <h3>我的新闻金句（{{ clips.length }}）</h3>
          <button type="button" class="text-btn" @click="loadClips">刷新</button>
        </div>
        <p v-if="clipMessage" class="clip-message">{{ clipMessage }}</p>
        <p v-if="!clips.length" class="muted">选中正文后点击「加入金句库」即可沉淀。</p>
        <div v-for="clip in clips" :key="clip.clip_id" class="clip-item">
          <blockquote>{{ clip.quote_text }}</blockquote>
          <p v-if="clip.note">{{ clip.note }}</p>
          <button type="button" class="text-btn" @click="downloadClip(clip)">导出 Markdown</button>
        </div>
      </section>

      <section class="related-section">
        <button type="button" class="related-btn" :disabled="relatedLoading" @click="loadRelated">
          {{ relatedLoading ? '正在匹配...' : '练习相关题目' }}
        </button>
        <p v-if="relatedMessage" class="muted">{{ relatedMessage }}</p>
        <ol v-if="relatedQuestions.length" class="related-list">
          <li v-for="question in relatedQuestions" :key="question.question_id">
            <p>{{ question.content }}</p>
            <div v-if="question.options?.length" class="related-options">
              <span v-for="(option, index) in question.options" :key="index">{{ option }}</span>
            </div>
          </li>
        </ol>
      </section>

      <div v-if="displayImages.length && !hasInlineMarkers" class="images">
        <img
          v-for="(src, index) in displayImages"
          :key="src + '-' + index"
          :src="src"
          :alt="'新闻图片' + (index + 1)"
          loading="lazy" />
      </div>

      <a
        class="source-link"
        :href="item.url"
        target="_blank"
        rel="noopener noreferrer">
        查看原文 ↗
      </a>
    </article>

    <div v-if="relatedVisible" class="related-modal" @click.self="relatedVisible = false">
      <div class="related-dialog">
        <header class="related-dialog__head">
          <h3>相关练习</h3>
          <button type="button" aria-label="关闭" @click="relatedVisible = false">×</button>
        </header>
        <ol class="related-dialog__list">
          <li v-for="(question, index) in relatedQuestions" :key="question.question_id">
            <p class="related-question">{{ index + 1 }}. {{ question.content }}</p>
            <div v-if="question.options?.length" class="related-options">
              <span v-for="(option, optionIndex) in question.options" :key="optionIndex">{{ option }}</span>
            </div>
          </li>
        </ol>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import { ElMessage } from 'element-plus';
import {
  fetchNewsDetail,
  fetchNewsQuoteClips,
  downloadNewsQuoteClip,
  fetchRelatedQuestions,
  saveNewsQuoteClip,
  toggleNewsFavorite,
  type NewsItem,
  type NewsQuoteClip,
  type RelatedQuestion
} from '@/modules/news/api';
import { dedupeNewsImages, renderNewsContent } from '@/utils/newsRender';
import NewsAICard from '@/components/news/NewsAICard.vue';

const route = useRoute();
const router = useRouter();
const loading = ref(false);
const error = ref('');
const favoriteError = ref('');
const item = ref<NewsItem | null>(null);
const contentEl = ref<HTMLElement | null>(null);
const notes = ref<any[]>([]);
const clips = ref<NewsQuoteClip[]>([]);
const clipMessage = ref('');
const relatedQuestions = ref<RelatedQuestion[]>([]);
const relatedMessage = ref('');
const relatedLoading = ref(false);
const relatedVisible = ref(false);
const selectionMenuVisible = ref(false);
const menuPos = ref({ x: 0, y: 0 });
const selectedText = ref('');
const noteInputVisible = ref(false);
const noteText = ref('');
const highlightColor = ref('#FFD700');
const lineStyle = ref('wavy');
const colors = ['#FFD700', '#4CAF50', '#2196F3', '#EF4444', '#8B5CF6'];
const readerTheme = ref<'light' | 'dark'>('light');
const readerFont = ref<'sm' | 'md' | 'lg'>('md');
const progress = ref(0);
const fontOptions = [
  { value: 'sm' as const, label: '小' },
  { value: 'md' as const, label: '中' },
  { value: 'lg' as const, label: '大' }
];

const readingMinutes = computed(() => {
  const text = String(item.value?.content || '')
    .replace(/<[^>]+>/g, '')
    .replace(/\[\[IMG:\d+\]\]/g, '')
    .trim();
  return Math.max(1, Math.ceil(text.length / 420));
});

function updateProgress(): void {
  const max = document.documentElement.scrollHeight - window.innerHeight;
  progress.value = max > 0 ? Math.min(100, Math.max(0, (window.scrollY / max) * 100)) : 0;
}

function setReaderFont(value: 'sm' | 'md' | 'lg'): void {
  readerFont.value = value;
  try {
    localStorage.setItem('news-reader-font', value);
  } catch {
    // 忽略隐私模式下的存储异常
  }
}

function toggleReaderTheme(): void {
  readerTheme.value = readerTheme.value === 'dark' ? 'light' : 'dark';
  try {
    localStorage.setItem('news-reader-theme', readerTheme.value);
  } catch {
    // 忽略隐私模式下的存储异常
  }
}

const displayImages = computed(() =>
  dedupeNewsImages(item.value?.images || [])
);
const hasInlineMarkers = computed(() => {
  const content = item.value?.content || '';
  return /\[\[IMG:\d+\]\]/.test(content);
});
const renderedContent = computed(() =>
  renderNewsContent(
    item.value?.content || '',
    item.value?.images || [],
    notes.value
      .filter((note) => note && note.quote_text)
      .map((note) => ({
        quote_text: note.quote_text,
        color: note.color,
        line_style: note.line_style
      }))
  )
);
const hasAi = computed(() =>
  Boolean(
    item.value?.ai_summary ||
    item.value?.ai_exam_points?.length ||
    item.value?.ai_entities?.length
  )
);

function sourceLabel(source: string): string {
  const labels: Record<string, string> = {
    xinhua: '新华网',
    people: '人民网',
    mps: '公安部',
    beijing: '北京市公安局',
    guangdong: '广东省公安厅',
    shandong: '山东省公安厅',
    henan: '河南省公安厅',
    sichuan: '四川省公安厅',
    tianjin: '天津市公安局',
    hebei: '河北省公安厅',
    shanghai: '上海市公安局',
    jiangsu: '江苏省公安厅',
    zhejiang: '浙江省公安厅',
    fujian: '福建省公安厅',
    hubei: '湖北省公安厅',
    hunan: '湖南省公安厅',
    cpd: '人民公安报'
  };
  return labels[source] || source || '未知来源';
}

function formatDate(value: string | null): string {
  return value ? value.slice(0, 10) : '';
}

function goBack(): void {
  router.replace('/home');
}

async function load(): Promise<void> {
  loading.value = true;
  error.value = '';
  favoriteError.value = '';
  try {
    item.value = await fetchNewsDetail(String(route.params.id));
    if (item.value) {
      await fetchNotes(item.value.id);
      await loadClips();
      await nextTick();
      updateProgress();
    }
  } catch (e) {
    error.value = e instanceof Error ? e.message : '新闻加载失败';
  } finally {
    loading.value = false;
  }
}

function apiFetch(url: string, init?: RequestInit): Promise<Response> {
  const auth = (window as any).__VTJ_AUTH__;
  if (auth?.apiFetch) return auth.apiFetch(url, init);
  return fetch(url, init);
}

async function fetchNotes(newsId: number): Promise<void> {
  try {
    const response = await apiFetch(`/api/news/${newsId}/notes`);
    if (response.ok) {
      const data = await response.json();
      notes.value = data.items || [];
    }
  } catch {
    // 笔记失败不影响正文
  }
}

function handleSelectionChange(): void {
  if (!item.value || !contentEl.value) return;
  const selection = window.getSelection();
  if (!selection) return;
  const text = (selection.toString() || '').trim();
  if (text.length < 2) {
    selectionMenuVisible.value = false;
    return;
  }
  const anchor = selection.anchorNode;
  if (!anchor || !contentEl.value.contains(anchor)) {
    selectionMenuVisible.value = false;
    return;
  }
  selectedText.value = text;
  const range = selection.getRangeAt(0);
  const rect = range.getBoundingClientRect();
  const menuWidth = 230;
  let x = rect.left + rect.width / 2 - menuWidth / 2;
  let y = rect.top - 58;
  if (x < 8) x = 8;
  if (x + menuWidth > window.innerWidth - 8) {
    x = window.innerWidth - menuWidth - 8;
  }
  if (y < 8) y = rect.bottom + 8;
  menuPos.value = { x, y };
  selectionMenuVisible.value = true;
}

function clearSelection(): void {
  selectionMenuVisible.value = false;
  selectedText.value = '';
  window.getSelection()?.removeAllRanges();
}

async function applyHighlight(color: string): Promise<void> {
  if (!selectedText.value || !item.value) return;
  highlightColor.value = color;
  try {
    await apiFetch(`/api/news/${item.value.id}/note`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        note_text: '',
        quote_text: selectedText.value,
        color,
        line_style: lineStyle.value
      })
    });
    clearSelection();
    await fetchNotes(item.value.id);
  } catch {
    // 失败不阻断阅读
  }
}

function openNoteInput(): void {
  if (!selectedText.value) return;
  noteText.value = '';
  selectionMenuVisible.value = false;
  noteInputVisible.value = true;
}

async function saveNote(): Promise<void> {
  const thought = noteText.value.trim();
  if (!thought || !item.value) {
    noteInputVisible.value = false;
    return;
  }
  try {
    await apiFetch(`/api/news/${item.value.id}/note`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        note_text: thought,
        quote_text: selectedText.value,
        color: highlightColor.value,
        line_style: lineStyle.value
      })
    });
    noteInputVisible.value = false;
    noteText.value = '';
    await fetchNotes(item.value.id);
  } catch {
    // 保留输入
  }
}

async function removeNote(noteId: number): Promise<void> {
  try {
    await apiFetch(`/api/news/notes/${noteId}`, { method: 'DELETE' });
    notes.value = notes.value.filter((note) => note.note_id !== noteId);
  } catch {
    // 失败不删除
  }
}

async function loadClips(): Promise<void> {
  try {
    clips.value = (await fetchNewsQuoteClips()).items || [];
  } catch {
    clips.value = [];
  }
}

async function saveSelectedClip(): Promise<void> {
  if (!item.value || !selectedText.value.trim()) return;
  const auth = (window as any).__VTJ_AUTH__;
  if (!auth?.isLoggedIn?.()) {
    ElMessage.warning('请先登录后收藏');
    return;
  }
  try {
    await saveNewsQuoteClip(item.value.id, selectedText.value.trim(), '');
    clipMessage.value = '已加入我的金句库';
    ElMessage.success('✅ 已成功收藏至个人金句库');
    selectionMenuVisible.value = false;
    clearSelection();
    await loadClips();
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '保存失败，请稍后重试');
  }
}

async function downloadClip(clip: NewsQuoteClip): Promise<void> {
  try {
    const blob = await downloadNewsQuoteClip(clip.clip_id);
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement('a');
    anchor.href = url;
    anchor.download = `news-quote-${clip.clip_id}.md`;
    anchor.click();
    URL.revokeObjectURL(url);
  } catch {
    clipMessage.value = '导出失败';
  }
}

async function loadRelated(): Promise<void> {
  if (!item.value) return;
  relatedLoading.value = true;
  relatedMessage.value = '';
  try {
    const result = await fetchRelatedQuestions(item.value.id);
    relatedQuestions.value = result.items || [];
    if (!relatedQuestions.value.length) {
      ElMessage.info('暂无与本文相关的练习题，题库正在扩充中');
      return;
    }
    ElMessage.success(`找到 ${relatedQuestions.value.length} 道相关练习题`);
    relatedVisible.value = true;
  } catch (e) {
    relatedQuestions.value = [];
    ElMessage.error(e instanceof Error ? e.message : '相关题目加载失败');
  } finally {
    relatedLoading.value = false;
  }
}

function renderNoteStyle(note: any): string {
  const color = note.color || '#FFD700';
  if (note.line_style === 'wavy')
    return `text-decoration: underline wavy ${color};`;
  if (note.line_style === 'straight')
    return `text-decoration: underline ${color};`;
  if (note.line_style === 'marker')
    return `background: ${color}40; padding: 0 2px;`;
  return `border-left: 3px solid ${color};`;
}

async function toggleFavorite(): Promise<void> {
  if (!item.value) return;
  favoriteError.value = '';
  const current = item.value;
  try {
    const result = await toggleNewsFavorite(current.id);
    current.is_favorited = result.favorited;
  } catch (e) {
    favoriteError.value =
      e instanceof Error ? e.message : '收藏失败，请稍后重试';
  }
}

onMounted(() => {
  try {
    const savedFont = localStorage.getItem('news-reader-font');
    const savedTheme = localStorage.getItem('news-reader-theme');
    if (savedFont === 'sm' || savedFont === 'md' || savedFont === 'lg') readerFont.value = savedFont;
    if (savedTheme === 'dark' || savedTheme === 'light') readerTheme.value = savedTheme;
  } catch {
    // 忽略隐私模式下的存储异常
  }
  document.addEventListener('selectionchange', handleSelectionChange);
  window.addEventListener('scroll', updateProgress, { passive: true });
  updateProgress();
  void load();
});

onBeforeUnmount(() => {
  document.removeEventListener('selectionchange', handleSelectionChange);
  window.removeEventListener('scroll', updateProgress);
});
</script>

<style scoped>
.news-detail-page {
  max-width: 880px;
  margin: 0 auto;
  padding: 24px 18px 64px;
  min-height: 100vh;
  box-sizing: border-box;
  background: #fbfaf7;
  color: #1f2321;
}

.detail-head {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 18px;
}

.back-btn {
  border: 0;
  background: transparent;
  color: #2f5d50;
  font-size: 22px;
  cursor: pointer;
  padding: 4px 6px;
}

.detail-head h1 {
  margin: 0;
  font-size: 20px;
}

.detail-card {
  padding: 24px;
  border: 1px solid #e6e1d8;
  border-radius: 14px;
  background: #fff;
}

.title-row {
  display: flex;
  align-items: flex-start;
  gap: 12px;
}

.title-row h2 {
  flex: 1;
  margin: 0;
  font-size: 25px;
  line-height: 1.4;
}

.fav-btn {
  flex: 0 0 36px;
  width: 36px;
  height: 36px;
  border: 1px solid #e6e1d8;
  border-radius: 50%;
  background: #fbfaf7;
  color: #8a908b;
  font-size: 18px;
  cursor: pointer;
}

.fav-btn.active {
  color: #c8763f;
  background: #fbf0e7;
  border-color: #e8c3a9;
}

.meta {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  margin-top: 12px;
  color: #8a908b;
  font-size: 13px;
}

.meta-tag {
  padding: 1px 7px;
  border-radius: 999px;
  background: #eef6f1;
  color: #2f5d50;
  font-size: 11px;
}

.meta-tag--region {
  background: #f3f4f6;
  color: #5f6b66;
}

.favorite-error {
  margin: 10px 0 0;
  color: #a33b2d;
  font-size: 13px;
}

.ai-panel {
  margin-top: 20px;
  padding: 16px 18px;
  border: 1px solid #e6e1d8;
  border-radius: 12px;
  background: #faf8f3;
}

.ai-panel__head {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 12px;
}

.ai-panel__label {
  color: #2f5d50;
  font-size: 14px;
  font-weight: 700;
}

.ai-status {
  padding: 2px 7px;
  border-radius: 999px;
  background: #e8f1ec;
  color: #2f5d50;
  font-size: 11px;
}

.ai-block + .ai-block {
  margin-top: 14px;
  padding-top: 12px;
  border-top: 1px solid #eee9df;
}

.ai-block h3 {
  margin: 0 0 6px;
  color: #49524c;
  font-size: 13px;
  font-weight: 700;
}

.ai-block p,
.ai-block ul {
  margin: 0;
  color: #3f4742;
  font-size: 14px;
  line-height: 1.8;
}

.ai-block ul {
  padding-left: 20px;
}

.entity-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.entity-tag {
  padding: 3px 8px;
  border-radius: 6px;
  background: #fff;
  border: 1px solid #e3ddd2;
  color: #535b55;
  font-size: 12px;
}

.entity-tag small {
  margin-right: 4px;
  color: #9aa09c;
  font-size: 10px;
  text-transform: uppercase;
}

.risk-block h3 {
  color: #a33b2d;
}

.risk-block li {
  color: #8e4b3a;
}

.selection-menu {
  position: fixed;
  z-index: 30;
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 7px 9px;
  border: 1px solid #e6e1d8;
  border-radius: 10px;
  background: #fff;
  box-shadow: 0 8px 24px rgba(31, 35, 33, 0.16);
}

.color-dot {
  width: 19px;
  height: 19px;
  padding: 0;
  border: 2px solid #fff;
  border-radius: 50%;
  box-shadow: 0 0 0 1px #e6e1d8;
  cursor: pointer;
}

.note-btn {
  padding: 4px 8px;
  border: 0;
  border-radius: 6px;
  background: #eef3f0;
  color: #2f5d50;
  font-size: 12px;
  cursor: pointer;
}

.note-input {
  margin: 14px 0;
  padding: 12px;
  border: 1px solid #e6e1d8;
  border-radius: 10px;
  background: #faf8f3;
}

.note-input textarea {
  box-sizing: border-box;
  width: 100%;
  padding: 8px;
  border: 1px solid #e3ded4;
  border-radius: 7px;
  outline: none;
  resize: vertical;
  font-size: 13px;
}

.note-input__actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 8px;
}

.note-input__actions button {
  padding: 5px 10px;
  border: 1px solid #d9d3c8;
  border-radius: 6px;
  background: #fff;
  color: #59635c;
  font-size: 12px;
  cursor: pointer;
}

.note-input__actions .save {
  border-color: #2f5d50;
  background: #2f5d50;
  color: #fff;
}

.notes-section {
  margin-top: 20px;
  padding-top: 16px;
  border-top: 1px solid #f1eee7;
}

.notes-section h3 {
  margin: 0 0 10px;
  color: #34413a;
  font-size: 14px;
}

.note-item {
  margin-bottom: 10px;
  padding: 10px 12px;
  border-radius: 8px;
  background: #faf8f3;
}

.note-item blockquote {
  margin: 0 0 5px;
  color: #59635c;
  font-size: 13px;
  line-height: 1.7;
}

.note-item p {
  margin: 0;
  color: #3f4742;
  font-size: 13px;
  line-height: 1.7;
}

.note-delete {
  margin-top: 5px;
  padding: 0;
  border: 0;
  background: transparent;
  color: #a09a90;
  font-size: 12px;
  cursor: pointer;
}

.content {
  margin-top: 22px;
  font-size: 16px;
  line-height: 1.9;
  overflow-wrap: anywhere;
}

.content :deep(img) {
  max-width: 100%;
  height: auto;
  border-radius: 8px;
}

.images {
  display: grid;
  gap: 12px;
  margin-top: 20px;
}

.images img {
  max-width: 100%;
  height: auto;
  border-radius: 8px;
}

.source-link {
  display: inline-block;
  margin-top: 24px;
  color: #2f5d50;
  font-size: 14px;
}

.state {
  padding: 48px 12px;
  text-align: center;
  color: #737a75;
}

.state.error {
  color: #a33b2d;
}

.state.error button {
  margin-top: 10px;
  border: 1px solid #c8763f;
  background: #fff;
  color: #a0522d;
  border-radius: 8px;
  padding: 7px 14px;
  cursor: pointer;
}

@media (max-width: 640px) {
  .news-detail-page {
    padding: 14px 12px 48px;
  }

  .detail-card {
    padding: 16px;
  }

  .title-row h2 {
    font-size: 20px;
  }
}

.clip-btn {
  border: 1px solid #2f5d50;
  border-radius: 6px;
  background: #2f5d50;
  color: #fff;
  padding: 5px 8px;
  font-size: 12px;
  cursor: pointer;
}
.clip-section,
.related-section {
  margin-top: 24px;
  padding-top: 16px;
  border-top: 1px solid #e7ebe9;
}
.section-title {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.section-title h3 {
  margin: 0;
}
.text-btn {
  border: 0;
  background: transparent;
  color: #2f5d50;
  font-size: 12px;
  cursor: pointer;
}
.clip-message,
.muted {
  color: #7a8593;
  font-size: 12px;
}
.clip-item {
  margin-top: 10px;
  padding: 12px;
  border-radius: 8px;
  background: #f7faf8;
}
.clip-item blockquote {
  margin: 0 0 6px;
  color: #3f4d48;
  font-size: 14px;
  line-height: 1.7;
}
.related-btn {
  width: 100%;
  padding: 10px;
  border: 1px solid #2f5d50;
  border-radius: 8px;
  background: #fff;
  color: #2f5d50;
  font-size: 14px;
  cursor: pointer;
}
.related-list {
  padding-left: 20px;
  color: #3f4d48;
  font-size: 14px;
  line-height: 1.7;
}
.related-options {
  display: grid;
  gap: 3px;
  color: #68736e;
}
.related-modal {
  position: fixed;
  inset: 0;
  z-index: 3000;
  display: grid;
  place-items: center;
  padding: 20px;
  background: rgba(16, 28, 24, .42);
}
.related-dialog {
  width: min(620px, 100%);
  max-height: 78vh;
  overflow-y: auto;
  padding: 20px;
  border-radius: 14px;
  background: #fff;
  box-shadow: 0 20px 60px rgba(16, 28, 24, .2);
}
.related-dialog__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 10px;
}
.related-dialog__head h3 {
  margin: 0;
  color: #1a2b5f;
}
.related-dialog__head button {
  border: 0;
  background: transparent;
  color: #7a8593;
  font-size: 24px;
  cursor: pointer;
}
.related-dialog__list {
  padding-left: 20px;
  color: #3f4d48;
  line-height: 1.7;
}
.related-question {
  margin: 12px 0 6px;
}

/* 沉浸式阅读主题 */
.news-detail-page {
  --reader-bg: #f3f0e9;
  --reader-surface: #fffdf8;
  --reader-text: #29332e;
  --reader-muted: #7f8a83;
  --reader-border: #e8e2d6;
  --reader-accent: #2f5d50;
  max-width: 1040px;
  padding: 28px 24px 88px;
  background:
    radial-gradient(circle at 12% 0%, rgba(214, 198, 161, 0.18), transparent 34%),
    var(--reader-bg);
  color: var(--reader-text);
  transition: background 0.3s ease, color 0.3s ease;
}

.reader-progress {
  position: fixed;
  top: 0;
  left: 0;
  right: 0;
  z-index: 100;
  height: 3px;
  background: transparent;
}

.reader-progress span {
  display: block;
  height: 100%;
  background: linear-gradient(90deg, #2f5d50, #c8763f);
  box-shadow: 0 0 12px rgba(200, 118, 63, 0.45);
  transition: width 0.12s linear;
}

.detail-head {
  width: 800px;
  max-width: 100%;
  margin: 0 auto 14px;
}

.detail-card {
  max-width: 800px;
  margin: 0 auto;
  box-sizing: border-box;
  padding: 42px 54px 52px;
  border: 1px solid var(--reader-border);
  border-radius: 20px;
  background: var(--reader-surface);
  box-shadow: 0 18px 55px rgba(45, 54, 45, 0.08);
  transition: background 0.3s ease, border-color 0.3s ease;
}

.title-row h2 {
  color: var(--reader-text);
  font-family: 'Noto Serif SC', 'Songti SC', 'STSong', serif;
  font-size: 36px;
  font-weight: 700;
  line-height: 1.35;
  letter-spacing: 0.01em;
}

.meta {
  color: var(--reader-muted);
}

.back-btn,
.detail-head h1,
.source-link {
  color: var(--reader-accent);
}

.detail-head h1 {
  color: var(--reader-muted);
  font-size: 13px;
  font-weight: 500;
  letter-spacing: 0.14em;
}

.reader-toolbar {
  position: sticky;
  top: 14px;
  z-index: 20;
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 10px;
  width: fit-content;
  max-width: 100%;
  margin: 0 auto 20px;
  padding: 7px 9px;
  border: 1px solid var(--reader-border);
  border-radius: 999px;
  background: color-mix(in srgb, var(--reader-surface) 84%, transparent);
  box-shadow: 0 8px 26px rgba(29, 42, 34, 0.09);
  backdrop-filter: blur(16px);
  -webkit-backdrop-filter: blur(16px);
  color: var(--reader-muted);
  font-size: 12px;
}

.reader-toolbar__time {
  padding: 0 6px;
  white-space: nowrap;
}

.reader-toolbar__divider {
  width: 1px;
  height: 18px;
  background: var(--reader-border);
}

.reader-font-switch {
  display: flex;
  align-items: center;
  gap: 2px;
  padding: 2px;
  border-radius: 999px;
  background: color-mix(in srgb, var(--reader-text) 6%, transparent);
}

.reader-font-switch button {
  width: 28px;
  height: 26px;
  border: 0;
  border-radius: 999px;
  background: transparent;
  color: var(--reader-muted);
  font-size: 12px;
  cursor: pointer;
  transition: background 0.2s ease, color 0.2s ease;
}

.reader-font-switch button.active {
  background: var(--reader-surface);
  color: var(--reader-text);
  box-shadow: 0 2px 7px rgba(30, 40, 32, 0.12);
}

.reader-theme-btn {
  padding: 6px 10px;
  border: 1px solid var(--reader-border);
  border-radius: 999px;
  background: transparent;
  color: var(--reader-text);
  font-size: 12px;
  cursor: pointer;
  white-space: nowrap;
}

.content {
  margin-top: 28px;
  color: var(--reader-text);
  font-family: 'Noto Serif SC', 'Songti SC', 'STSong', serif;
  font-size: 17px;
  line-height: 1.95;
  letter-spacing: 0.02em;
  text-align: justify;
  text-justify: inter-ideograph;
}

.content :deep(p) {
  margin: 0 0 1.35em;
}

.content :deep(p:first-of-type::first-letter) {
  float: left;
  margin: 0.08em 0.12em 0 0;
  color: var(--reader-accent);
  font-size: 3.1em;
  line-height: 0.9;
  font-weight: 700;
}

.content :deep(h2),
.content :deep(h3) {
  margin: 1.6em 0 0.65em;
  color: var(--reader-text);
  font-family: inherit;
}

.content :deep(blockquote) {
  margin: 1.4em 0;
  padding: 0.8em 1.1em;
  border-left: 3px solid var(--reader-accent);
  background: color-mix(in srgb, var(--reader-text) 5%, transparent);
  color: var(--reader-muted);
}

.content :deep(img),
.images img {
  display: block;
  box-sizing: border-box;
  width: auto;
  max-width: 100%;
  height: auto;
  margin: 1.6em auto;
  border-radius: 12px;
  object-fit: contain;
  box-shadow: 0 8px 24px rgba(35, 44, 37, 0.1);
}

.images {
  grid-template-columns: repeat(2, minmax(0, 1fr));
  max-width: 100%;
}

.images img {
  width: 100%;
  margin: 0;
}

.images img:only-child {
  grid-column: 1 / -1;
}

.reader-size-sm .content {
  font-size: 15px;
  line-height: 1.9;
}

.reader-size-md .content {
  font-size: 17px;
  line-height: 1.95;
}

.reader-size-lg .content {
  font-size: 19px;
  line-height: 2.05;
}

.reader-theme-dark {
  --reader-bg: #101713;
  --reader-surface: #18211c;
  --reader-text: #e4ebe5;
  --reader-muted: #99a89f;
  --reader-border: #2d3b33;
  --reader-accent: #91c5ad;
  background:
    radial-gradient(circle at 85% 0%, rgba(73, 110, 88, 0.2), transparent 35%),
    var(--reader-bg);
}

.reader-theme-dark .detail-card {
  box-shadow: 0 18px 55px rgba(0, 0, 0, 0.24);
}

.reader-theme-dark .meta-tag {
  background: #22352b;
  color: #a7d3bd;
}

.reader-theme-dark .meta-tag--region {
  background: #26302b;
  color: #a4b4aa;
}

.reader-theme-dark .fav-btn {
  border-color: var(--reader-border);
  background: #1e2a23;
  color: var(--reader-muted);
}

.reader-theme-dark .fav-btn.active {
  border-color: #8d684e;
  background: #34251d;
  color: #e0a174;
}

.reader-theme-dark .ai-panel,
.reader-theme-dark .note-item,
.reader-theme-dark .clip-item {
  border-color: var(--reader-border);
  background: #1d2922;
  color: var(--reader-text);
}

.reader-theme-dark :deep(.news-ai-card) {
  border-color: var(--reader-border);
  background: #1d2922;
  color: var(--reader-text);
}

.reader-theme-dark :deep(.ai-section h3),
.reader-theme-dark :deep(.ai-summary),
.reader-theme-dark :deep(.exam-point-list li) {
  color: var(--reader-text);
}

.reader-theme-dark :deep(.ai-section) {
  border-bottom-color: var(--reader-border);
}

.reader-theme-dark :deep(.exam-point-list li) {
  background: #22352b;
}

.reader-theme-dark :deep(.entity-tag) {
  border-color: var(--reader-border);
  background: #22352b;
  color: #b8c9c0;
}

.reader-theme-dark .ai-block p,
.reader-theme-dark .ai-block ul,
.reader-theme-dark .note-item p,
.reader-theme-dark .note-item blockquote,
.reader-theme-dark .clip-item blockquote {
  color: var(--reader-text);
}

.reader-theme-dark .selection-menu {
  border-color: var(--reader-border);
  background: #1b2720;
}

@media (max-width: 900px) {
  .detail-card {
    padding: 32px 32px 42px;
  }

  .title-row h2 {
    font-size: 30px;
  }
}

@media (max-width: 640px) {
  .news-detail-page {
    width: 100%;
    padding: 0 0 60px;
    background: var(--reader-bg);
  }

  .detail-head {
    padding: 12px 16px 0;
    margin-bottom: 8px;
  }

  .detail-card {
    width: 100%;
    max-width: none;
    padding: 24px 18px 42px;
    border: 0;
    border-radius: 0;
    box-shadow: none;
  }

  .reader-toolbar {
    top: 8px;
    margin: 8px 14px 18px auto;
    padding: 5px 7px;
  }

  .reader-toolbar__time {
    display: none;
  }

  .title-row h2 {
    font-size: 26px;
    line-height: 1.45;
  }

  .content {
    margin-top: 22px;
    font-size: 17px;
    line-height: 1.9;
    letter-spacing: 0;
  }

  .content :deep(p:first-of-type::first-letter) {
    font-size: 2.7em;
  }

  .images {
    grid-template-columns: 1fr;
  }
}
</style>
