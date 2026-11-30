<template>
  <div
    class="mobile-news-page"
    :class="currentNews ? [`reader-theme-${readerTheme}`, `reader-size-${readerFont}`] : []">
    <div v-if="currentNews" class="reader-progress" aria-hidden="true">
      <span :style="{ width: `${progress}%` }"></span>
    </div>
    <!-- 顶部导航 -->
    <header class="topbar">
      <button class="back-btn" @click="goBack" aria-label="返回">←</button>
      <h1 class="title">{{ currentNews ? '新闻详情' : '每日新闻' }}</h1>
      <button v-if="!currentNews" class="timeline-btn" @click="openTimeline">
        时间线/日报
      </button>
      <router-link class="fav-link" :to="favoritesPath">收藏库</router-link>
      <span v-if="currentNews" class="spacer"></span>
    </header>

    <div v-if="route.params.id && detailLoading" class="detail-state">
      新闻详情加载中...
    </div>
    <div v-else-if="route.params.id && detailError" class="detail-state error">
      <span>{{ detailError }}</span>
      <button type="button" @click="loadDetail(String(route.params.id))">
        重试
      </button>
    </div>

    <form
      v-if="!currentNews && !route.params.id"
      class="news-search"
      @submit.prevent="searchNews">
      <input
        v-model="keyword"
        type="search"
        placeholder="搜索标题、来源、AI摘要、申论考点"
        aria-label="搜索新闻" />
      <button type="submit">搜索</button>
      <button
        v-if="keyword"
        type="button"
        class="clear-search"
        @click="clearSearch">
        清除
      </button>
    </form>

    <div
      v-if="!currentNews && !route.params.id"
      class="news-filters">
      <div class="filter-scroll">
        <button
          type="button"
          :class="['filter-chip', { active: !businessCategory }]"
          @click="selectBusiness('')">
          全部
        </button>
        <button
          v-for="category in businessCategories"
          :key="category"
          type="button"
          :class="['filter-chip', { active: businessCategory === category }]"
          @click="selectBusiness(category)">
          {{ category }}
        </button>
      </div>
      <div class="filter-scroll filter-scroll--wrap">
        <button
          type="button"
          :class="['filter-chip', { active: !region }]"
          @click="selectRegion('')">
          全部地域
        </button>
        <button
          v-for="item in visibleRegions"
          :key="item"
          type="button"
          :class="['filter-chip', { active: region === item }]"
          @click="selectRegion(item)">
          {{ item }}
        </button>
        <button
          v-if="regions.length > 8"
          type="button"
          class="filter-toggle"
          @click="regionExpanded = !regionExpanded">
          {{ regionExpanded ? '收起' : '更多地域' }}
        </button>
      </div>
      <label class="unread-toggle">
        <input v-model="unread" type="checkbox" @change="fetchNews" />
        只看未读
      </label>
      <div v-if="topics.length" class="topic-row">
        <span>热门专题</span>
        <button
          v-for="topic in topics"
          :key="topic.name"
          type="button"
          class="topic-chip"
          @click="selectTopic(topic.name)">
          {{ topic.name }}
        </button>
      </div>
    </div>

    <!-- 新闻列表 -->
    <main v-if="!currentNews && !route.params.id" class="news-list">
      <div
        v-for="item in newsList"
        :key="item.id"
        class="news-item"
        :class="{ 'news-item--read': item.is_read }"
        @click="openDetail(item)">
        <div class="news-title" v-html="highlightKeyword(item.title, keyword)"></div>
        <p class="news-summary" v-if="item.ai_summary || item.summary" v-html="highlightKeyword(item.ai_summary || item.summary || '', keyword)"></p>
        <div class="news-meta">
          <span class="tag" v-if="item.business_category">{{ item.business_category }}</span>
          <span class="tag tag--region" v-if="item.region">{{ item.region }}</span>
          <span>{{ item.source || '' }} · {{ formatTime(item.publish_date) }}</span>
        </div>
      </div>
      <div v-if="!newsList.length && !loading" class="empty">暂无新闻</div>
      <div v-if="loading" class="empty">加载中...</div>
    </main>

    <!-- 新闻详情 -->
    <main v-else-if="currentNews" class="news-detail">
      <div class="reader-toolbar" role="toolbar" aria-label="阅读设置">
        <span class="reader-toolbar__time">{{ readingMinutes }} 分钟</span>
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
          {{ readerTheme === 'dark' ? '☀' : '☾' }}
        </button>
      </div>
      <h2 class="detail-title">{{ currentNews.title }}</h2>
      <div class="detail-meta">
        {{ currentNews.source || '' }} ·
        {{ formatTime(currentNews.publish_date) }}
        <span class="detail-tag" v-if="currentNews.business_category">{{ currentNews.business_category }}</span>
        <span class="detail-tag detail-tag--region" v-if="currentNews.region">{{ currentNews.region }}</span>
        <button
          type="button"
          class="detail-favorite"
          :class="{ active: currentNews.is_favorited }"
          :aria-label="currentNews.is_favorited ? '取消收藏' : '收藏新闻'"
          @click="toggleFavorite">
          {{ currentNews.is_favorited ? '★' : '☆' }}
        </button>
      </div>
      <p v-if="favoriteError" class="favorite-error">{{ favoriteError }}</p>
      <NewsAICard
        v-if="hasAi"
        :summary="currentNews.ai_summary"
        :exam-points="currentNews.ai_exam_points"
        :entities="currentNews.ai_entities" />
      <div v-else class="ai-empty">
        <strong>AI 摘要与申论考点</strong>
        <span>该新闻暂无 AI 解析内容。</span>
      </div>
      <div
        ref="contentEl"
        class="detail-content"
        v-html="renderedContent"></div>
      <div
        v-if="displayImages.length && !hasInlineMarkers"
        class="detail-images">
        <img
          v-for="(src, idx) in displayImages"
          :key="src + '-' + idx"
          :src="src"
          :alt="'图片' + (idx + 1)" />
      </div>

      <!-- 选中文字操作菜单（5 色划线 + 想法） -->
      <div
        v-if="selectionMenuVisible"
        class="selection-menu"
        :style="{ top: menuPos.y + 'px', left: menuPos.x + 'px' }"
        @mousedown.prevent
        @touchstart.prevent>
        <button
          v-for="c in colors"
          :key="c"
          class="color-dot"
          :style="{ background: c }"
          @click="applyHighlight(c)" />
        <button class="note-btn" @click="openNoteInput">📝 想法</button>
        <button class="clip-btn" @click="saveSelectedClip">加入金句库</button>
      </div>

      <!-- 想法输入 -->
      <div v-if="noteInputVisible" class="note-input">
        <textarea
          v-model="noteText"
          class="note-textarea"
          placeholder="记录想法…" />
        <div class="note-actions">
          <button class="cancel" @click="cancelNoteInput">取消</button>
          <button class="save" @click="saveNote">保存</button>
        </div>
      </div>

      <!-- 笔记列表 -->
      <div v-if="notes.length" class="notes-section">
        <h4 class="notes-title">我的笔记 ({{ notes.length }})</h4>
        <div v-for="n in notes" :key="n.note_id" class="note-item">
          <blockquote
            v-if="n.quote_text"
            class="note-quote"
            :style="renderNoteStyle(n)">
            {{ n.quote_text }}
          </blockquote>
          <p v-if="n.note_text" class="note-text">{{ n.note_text }}</p>
          <button class="delete-btn" @click="removeNote(n.note_id)">
            删除
          </button>
        </div>
      </div>

      <section class="clip-section">
        <div class="section-title">
          <h4>我的新闻金句（{{ clips.length }}）</h4>
          <button type="button" class="text-btn" @click="loadClips">刷新</button>
        </div>
        <p v-if="clipMessage" class="clip-message">{{ clipMessage }}</p>
        <p v-if="!clips.length" class="muted">选中正文后点击「加入金句库」。</p>
        <div v-for="clip in clips" :key="clip.clip_id" class="clip-item">
          <blockquote>{{ clip.quote_text }}</blockquote>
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
            <div v-if="question.options.length" class="related-options">
              <span v-for="(option, index) in question.options" :key="index">{{ option }}</span>
            </div>
          </li>
        </ol>
      </section>
    </main>

    <div v-if="relatedVisible" class="related-modal" @click.self="relatedVisible = false">
      <div class="related-dialog">
        <header class="related-dialog__head">
          <h4>相关练习</h4>
          <button type="button" aria-label="关闭" @click="relatedVisible = false">×</button>
        </header>
        <ol class="related-dialog__list">
          <li v-for="(question, index) in relatedQuestions" :key="question.question_id">
            <p class="related-question">{{ index + 1 }}. {{ question.content }}</p>
            <div v-if="question.options.length" class="related-options">
              <span v-for="(option, optionIndex) in question.options" :key="optionIndex">{{ option }}</span>
            </div>
          </li>
        </ol>
      </div>
    </div>
    <MobileTabBar active="home" />
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted, onBeforeUnmount } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import { ElMessage } from 'element-plus';
import { renderNewsContent, dedupeNewsImages } from '@/utils/newsRender';
import { highlightKeyword } from '@/utils/newsHighlight';
import { NEWS_BUSINESS_CATEGORIES, NEWS_REGIONS } from '@/constants/newsTaxonomy';
import { useNewsStore } from '@/modules/news/store';
import type { NewsItem } from '@/modules/news/api';
import {
  downloadNewsQuoteClip,
  fetchNewsQuoteClips,
  fetchNewsTopics,
  fetchRelatedQuestions,
  saveNewsQuoteClip,
  toggleNewsFavorite,
  type NewsQuoteClip,
  type NewsTopic,
  type RelatedQuestion
} from '@/modules/news/api';
import NewsAICard from '@/components/news/NewsAICard.vue';
import MobileTabBar from '@/components/mobile/MobileTabBar.vue';

const route = useRoute();
const router = useRouter();
/** 每日新闻域 store：列表 / 详情 / 已读上报统一走本域，不直接摸 window.__VTJ_AUTH__ */
const newsStore = useNewsStore();

/** 列表与详情均以后端数据为准（已读状态来自后端 is_read，不落 localStorage） */
const newsList = computed<NewsItem[]>(() => newsStore.items);
const loading = computed(() => newsStore.loading);

interface NewsImage {
  url?: string;
  order?: number;
  [key: string]: any;
}
const currentNews = computed<NewsItem | null>(() => newsStore.selected);
const hasAi = computed(
  () =>
    !!currentNews.value &&
    Boolean(
      currentNews.value.ai_summary ||
      currentNews.value.ai_exam_points?.length ||
      currentNews.value.ai_entities?.length
    )
);
const notes = ref<any[]>([]);
const clips = ref<NewsQuoteClip[]>([]);
const topics = ref<NewsTopic[]>([]);
const clipMessage = ref('');
const relatedQuestions = ref<RelatedQuestion[]>([]);
const relatedMessage = ref('');
const relatedLoading = ref(false);
const relatedVisible = ref(false);
const favoriteError = ref('');
const detailLoading = ref(Boolean(route.params.id));
const detailError = ref('');
const keyword = ref('');
const businessCategory = ref('');
const region = ref('');
const regionExpanded = ref(false);
const unread = ref(false);
const businessCategories = NEWS_BUSINESS_CATEGORIES;
const regions: readonly string[] = NEWS_REGIONS;
const visibleRegions = computed(() => {
  if (regionExpanded.value) return regions;
  const preview = Array.from(regions).slice(0, 8);
  return region.value && !preview.includes(region.value)
    ? [...preview, region.value]
    : preview;
});
const favoritesPath = computed(() =>
  route.path.startsWith('/tablet')
    ? '/tablet/news/favorites'
    : '/mobile/favorites'
);
/** 正文容器引用：划线时用于判定选区是否落在正文内 */
const contentEl = ref<HTMLElement | null>(null);

/** 阅读时长上报：进入详情记开始时间，离开或切换文章时上报差值 */
let readingNewsId = 0;
let readingStartedAt = 0;

const flushReading = () => {
  if (!readingNewsId || !readingStartedAt) return;
  const seconds = Math.min(3600, Math.round((Date.now() - readingStartedAt) / 1000));
  const newsId = readingNewsId;
  readingNewsId = 0;
  readingStartedAt = 0;
  if (seconds < 3) return; // 秒开秒关不计入，避免污染时长
  const auth = (window as any).__VTJ_AUTH__;
  if (!auth || typeof auth.apiFetch !== 'function') return;
  auth.apiFetch('/api/news/' + newsId + '/reading', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ seconds }),
  }).catch(() => {
    /* 阅读时长是辅助指标，上报失败不打断阅读 */
  });
};

const startReading = (newsId: number) => {
  flushReading();
  if (!newsId) return;
  readingNewsId = newsId;
  readingStartedAt = Date.now();
};

const selectedText = ref('');
const selectionMenuVisible = ref(false);
const menuPos = ref({ x: 0, y: 0 });
const highlightColor = ref('#FFD700');
const lineStyle = ref('wavy');
const noteInputVisible = ref(false);
const noteText = ref('');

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
  const text = String(currentNews.value?.content || '')
    .replace(/<[^>]+>/g, '')
    .replace(/\[\[IMG:\d+\]\]/g, '')
    .trim();
  return Math.max(1, Math.ceil(text.length / 420));
});

const updateProgress = () => {
  const max = document.documentElement.scrollHeight - window.innerHeight;
  progress.value = max > 0 ? Math.min(100, Math.max(0, (window.scrollY / max) * 100)) : 0;
};

const setReaderFont = (value: 'sm' | 'md' | 'lg') => {
  readerFont.value = value;
  try {
    localStorage.setItem('news-reader-font', value);
  } catch {
    // 忽略隐私模式下的存储异常
  }
};

const toggleReaderTheme = () => {
  readerTheme.value = readerTheme.value === 'dark' ? 'light' : 'dark';
  try {
    localStorage.setItem('news-reader-theme', readerTheme.value);
  } catch {
    // 忽略隐私模式下的存储异常
  }
};

const hasInlineMarkers = computed(() => {
  const c = currentNews.value && currentNews.value.content;
  return !!c && /\[\[IMG:\d+\]\]/.test(c);
});

/**
 * 去重后的图片列表（仅在正文无内联标记时作为兜底展示）。
 * 逻辑已下沉到 src/utils/newsRender.js，三端共用同一实现。
 */
const displayImages = computed(() =>
  dedupeNewsImages((currentNews.value && currentNews.value.images) || [])
);

/** 已有划线的笔记 -> 注入正文高亮 */
const highlights = computed(() =>
  notes.value
    .filter((n) => n && n.quote_text)
    .map((n) => ({
      quote_text: n.quote_text,
      color: n.color,
      line_style: n.line_style
    }))
);

/** 正文渲染统一走 newsRender.js（其内部复用 questionRender.js 的 sanitizeHtml） */
const renderedContent = computed(() =>
  renderNewsContent(
    // content 缺失时传空串：renderNewsContent 首行会按空内容返回 ''，避免 string|null 入参
    (currentNews.value && currentNews.value.content) || '',
    (currentNews.value && currentNews.value.images) || [],
    highlights.value
  )
);

const goBack = () => {
  // 详情路由 /mobile/news/:id 下如果只清 selected，列表分支被 route.params.id 挡住、
  // 详情分支又被清空，会渲染成空白页。必须显式回列表路由。
  const inDetailRoute = !!route.params.id;
  if (inDetailRoute) {
    newsStore.clearSelection();
    notes.value = [];
    selectionMenuVisible.value = false;
    selectedText.value = '';
    noteInputVisible.value = false;
    noteText.value = '';
    router.push('/mobile/news');
    return;
  }
  if (newsStore.selected) {
    newsStore.clearSelection();
    notes.value = [];
    selectionMenuVisible.value = false;
    selectedText.value = '';
    noteInputVisible.value = false;
    noteText.value = '';
  } else if (window.history.length > 1) {
    router.back();
  } else {
    router.push('/mobile/home');
  }
};

const openTimeline = () => {
  const target = route.path.startsWith('/tablet')
    ? '/tablet/news/timeline'
    : '/mobile/news/timeline';
  router.push(target);
};

const formatTime = (iso?: string | null) => {
  if (!iso) return '';
  const t = new Date(iso).getTime();
  if (isNaN(t)) return '';
  return new Date(iso).toLocaleDateString();
};

const fetchNews = async () => {
  // 列表只读，不上报阅读；已读标记由后端随列表返回
  await newsStore.search({
    pageSize: 50,
    keyword: keyword.value.trim() || undefined,
    business_category: businessCategory.value || undefined,
    region: region.value || undefined,
    unread: unread.value || undefined
  });
};

const searchNews = async () => {
  await fetchNews();
};

const clearSearch = async () => {
  keyword.value = '';
  businessCategory.value = '';
  region.value = '';
  unread.value = false;
  await fetchNews();
};

const selectBusiness = (value: string) => {
  businessCategory.value = businessCategory.value === value ? '' : value;
  void fetchNews();
};

const selectRegion = (value: string) => {
  region.value = region.value === value ? '' : value;
  void fetchNews();
};

const selectTopic = (name: string) => {
  keyword.value = name;
  void fetchNews();
};

const loadTopics = async () => {
  try {
    topics.value = (await fetchNewsTopics()).topics || [];
  } catch {
    topics.value = [];
  }
};

const loadDetail = async (id: string): Promise<NewsItem | null> => {
  detailLoading.value = true;
  detailError.value = '';
  try {
    const detail = await newsStore.openArticle(id);
    if (!detail) {
      detailError.value = '新闻详情加载失败，请检查网络后重试';
      return null;
    }
    startReading(Number(detail.id));
    return detail;
  } catch (e) {
    detailError.value = e instanceof Error ? e.message : '新闻详情加载失败';
    return null;
  } finally {
    detailLoading.value = false;
  }
};

const openDetail = async (item: NewsItem) => {
  notes.value = [];
  const detail = await loadDetail(String(item.id));
  if (detail) {
    await fetchNotes(detail.id);
    await loadClips();
  }
};

/**
 * 划线：文档级 selectionchange。
 *
 * 原实现绑定 @touchend 后 setTimeout(50) 再读 window.getSelection()。
 * 触屏上 touchend 时刻选区通常尚未提交，getSelection() 返回空，
 * 表现为「长按划线永远不弹菜单」。
 * selectionchange 在选区提交时触发，触屏与鼠标行为统一，无需猜测延时。
 */
const handleSelectionChange = () => {
  if (!currentNews.value || !contentEl.value) return;
  const sel = window.getSelection();
  if (!sel) return;
  const text = (sel.toString() || '').trim();
  if (!text || text.length < 2) return; // 单字误触不弹菜单，也不清空已选内容
  // 仅响应正文内选区，避免选中标题等其它区域时误弹
  const anchor = sel.anchorNode;
  if (!anchor || !contentEl.value.contains(anchor)) {
    selectionMenuVisible.value = false;
    selectedText.value = '';
    return;
  }
  selectedText.value = text;
  // 菜单为 position: fixed，必须用视口坐标；原实现叠加 window.scrollY 会滚动后错位
  const range = sel.getRangeAt(0);
  const rect = range.getBoundingClientRect();
  const menuW = 220;
  let x = rect.left + rect.width / 2 - menuW / 2;
  let y = rect.top - 60;
  if (x < 8) x = 8;
  if (x + menuW > window.innerWidth - 8) x = window.innerWidth - menuW - 8;
  if (y < 8) y = rect.bottom + 8;
  if (y > window.innerHeight - 60) y = window.innerHeight - 60;
  menuPos.value = { x, y };
  selectionMenuVisible.value = true;
};

/** 关闭划线菜单并清空选区 */
const clearSelection = () => {
  selectionMenuVisible.value = false;
  selectedText.value = '';
  const sel = window.getSelection();
  if (sel) sel.removeAllRanges();
};

const applyHighlight = async (color: string) => {
  if (!selectedText.value || !currentNews.value) return;
  highlightColor.value = color;
  const newsId = currentNews.value.id;
  try {
    await (window as any).__VTJ_AUTH__.apiFetch(
      '/api/news/' + newsId + '/note',
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          note_text: '',
          quote_text: selectedText.value,
          color: color,
          line_style: lineStyle.value
        })
      }
    );
    clearSelection();
    await fetchNotes(newsId);
  } catch (e) {
    console.error('保存划线失败:', e);
  }
};

const openNoteInput = () => {
  if (!selectedText.value) return;
  noteText.value = '';
  selectionMenuVisible.value = false;
  noteInputVisible.value = true;
};

const cancelNoteInput = () => {
  noteInputVisible.value = false;
  noteText.value = '';
};

const saveNote = async () => {
  const thought = noteText.value.trim();
  if (!thought || !currentNews.value) {
    cancelNoteInput();
    return;
  }
  const newsId = currentNews.value.id;
  try {
    await (window as any).__VTJ_AUTH__.apiFetch(
      '/api/news/' + newsId + '/note',
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          note_text: thought,
          quote_text: selectedText.value,
          color: highlightColor.value,
          line_style: lineStyle.value
        })
      }
    );
    noteInputVisible.value = false;
    noteText.value = '';
    clearSelection();
    await fetchNotes(newsId);
  } catch (e) {
    console.error('保存想法失败:', e);
    noteInputVisible.value = false;
    noteText.value = '';
  }
};

async function toggleFavorite(): Promise<void> {
  if (!currentNews.value) return;
  favoriteError.value = '';
  try {
    const result = await toggleNewsFavorite(currentNews.value.id);
    currentNews.value.is_favorited = result.favorited;
  } catch (e) {
    favoriteError.value = e instanceof Error ? e.message : '收藏失败';
  }
}

const fetchNotes = async (newsId: number) => {
  try {
    const res = await (window as any).__VTJ_AUTH__.apiFetch(
      '/api/news/' + newsId + '/notes'
    );
    const data = await res.json();
    if (res.ok) notes.value = data.items || [];
  } catch (e) {
    console.error('获取笔记失败:', e);
  }
};

const removeNote = async (noteId: number) => {
  try {
    await (window as any).__VTJ_AUTH__.apiFetch('/api/news/notes/' + noteId, {
      method: 'DELETE'
    });
    notes.value = notes.value.filter((n) => n.note_id !== noteId);
  } catch (e) {
    console.error('删除笔记失败:', e);
  }
};

const loadClips = async () => {
  try {
    clips.value = (await fetchNewsQuoteClips()).items || [];
  } catch {
    clips.value = [];
  }
};

const saveSelectedClip = async () => {
  if (!currentNews.value || !selectedText.value.trim()) return;
  const auth = (window as any).__VTJ_AUTH__;
  if (!auth?.isLoggedIn?.()) {
    ElMessage.warning('请先登录后收藏');
    return;
  }
  try {
    await saveNewsQuoteClip(currentNews.value.id, selectedText.value.trim());
    clipMessage.value = '已加入我的金句库';
    ElMessage.success('✅ 已成功收藏至个人金句库');
    selectionMenuVisible.value = false;
    clearSelection();
    await loadClips();
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '保存失败，请稍后重试');
  }
};

const downloadClip = async (clip: NewsQuoteClip) => {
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
};

const loadRelated = async () => {
  if (!currentNews.value) return;
  relatedLoading.value = true;
  relatedMessage.value = '';
  try {
    const result = await fetchRelatedQuestions(currentNews.value.id);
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
};

const renderNoteStyle = (note: any) => {
  const c = note.color || '#FFD700';
  if (note.line_style === 'wavy')
    return 'text-decoration: underline wavy ' + c + ';';
  if (note.line_style === 'straight')
    return 'text-decoration: underline ' + c + ';';
  if (note.line_style === 'marker')
    return 'background-color: ' + c + '40; padding: 0 2px;';
  return 'border-left: 3px solid ' + c + ';';
};

onMounted(() => {
  try {
    const savedFont = localStorage.getItem('news-reader-font');
    const savedTheme = localStorage.getItem('news-reader-theme');
    if (savedFont === 'sm' || savedFont === 'md' || savedFont === 'lg') readerFont.value = savedFont;
    if (savedTheme === 'dark' || savedTheme === 'light') readerTheme.value = savedTheme;
  } catch {
    // 忽略隐私模式下的存储异常
  }
  // 文档级选区监听：触屏划线唯一可靠入口
  document.addEventListener('selectionchange', handleSelectionChange);
  window.addEventListener('scroll', updateProgress, { passive: true });
  updateProgress();
  const id = route.params.id;
  if (id) {
    // 直接打开指定新闻详情（同样经详情端点上报阅读）
    (async () => {
      const detail = await loadDetail(String(id));
      if (detail) {
        await fetchNotes(detail.id);
        await loadClips();
        updateProgress();
      }
    })();
  } else {
    fetchNews();
    loadTopics();
  }
});

onBeforeUnmount(() => {
  flushReading();
  document.removeEventListener('selectionchange', handleSelectionChange);
  window.removeEventListener('scroll', updateProgress);
});
</script>

<style scoped>
.mobile-news-page {
  min-height: 100vh;
  padding-bottom: 76px;
  box-sizing: border-box;
  background: #f5f7fa;
  font-family: 'PingFang SC', 'Microsoft YaHei', 'Noto Sans SC', sans-serif;
  display: flex;
  flex-direction: column;
}
.topbar {
  height: 48px;
  background: #fff;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 12px;
  border-bottom: 1px solid #e8ecf1;
  position: sticky;
  top: 0;
  z-index: 10;
}
.back-btn {
  background: none;
  border: none;
  font-size: 22px;
  color: #1a2b5f;
  cursor: pointer;
  padding: 4px 8px;
}
.title {
  font-size: 16px;
  font-weight: 600;
  color: #1a2b5f;
  margin: 0;
}
.spacer {
  width: 32px;
}
.timeline-btn {
  border: 1px solid #d6dfea;
  background: #fff;
  color: #1a2b5f;
  border-radius: 7px;
  padding: 5px 9px;
  font-size: 12px;
  cursor: pointer;
  white-space: nowrap;
}
.fav-link {
  padding: 5px 8px;
  color: #1a2b5f;
  font-size: 12px;
  text-decoration: none;
  white-space: nowrap;
}
.detail-state {
  margin: 16px 12px;
  padding: 14px;
  border-radius: 10px;
  background: #fff;
  color: #59635c;
  font-size: 13px;
  text-align: center;
}
.detail-state.error {
  color: #a33b2d;
}
.detail-state button {
  margin-left: 8px;
  border: 1px solid #d6dfea;
  border-radius: 6px;
  background: #fff;
  padding: 4px 8px;
  cursor: pointer;
}
.ai-empty {
  display: grid;
  gap: 4px;
  margin-bottom: 16px;
  padding: 12px 14px;
  border-radius: 10px;
  background: #f7faf8;
  color: #59635c;
  font-size: 12px;
}
.ai-empty strong {
  color: #1a2b5f;
  font-size: 13px;
}
.news-search {
  display: flex;
  gap: 6px;
  padding: 10px 12px 0;
}
.news-search input {
  flex: 1;
  min-width: 0;
  padding: 9px 10px;
  border: 1px solid #d6dfea;
  border-radius: 8px;
  background: #fff;
  color: #1a2b5f;
  font-size: 13px;
}
.news-search button {
  border: 1px solid #1a2b5f;
  border-radius: 8px;
  background: #1a2b5f;
  color: #fff;
  padding: 0 12px;
  font-size: 12px;
  cursor: pointer;
}
.news-search .clear-search {
  border-color: #d6dfea;
  background: #fff;
  color: #59635c;
}
.news-list {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  padding: 12px;
}
.news-item {
  min-width: 0;
  overflow: hidden;
  background: #fff;
  border-radius: 12px;
  padding: 16px;
  margin-bottom: 12px;
  box-shadow: 0 2px 8px rgba(26, 54, 95, 0.04);
  cursor: pointer;
}
.news-title {
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  font-size: 15px;
  font-weight: 600;
  color: #1a2b5f;
  margin-bottom: 6px;
  line-height: 1.4;
  word-break: break-word;
  overflow-wrap: anywhere;
}
.news-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 6px;
  min-width: 0;
  font-size: 12px;
  color: #8899aa;
  word-break: break-word;
  overflow-wrap: anywhere;
}
.empty {
  text-align: center;
  color: #8899aa;
  padding: 40px 0;
}
.news-detail {
  flex: 1;
  padding: 16px;
  background: #fff;
}
.detail-title {
  font-size: 20px;
  font-weight: 700;
  color: #1a2b5f;
  margin: 0 0 8px;
  line-height: 1.4;
}
.detail-meta {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  color: #8899aa;
  margin-bottom: 16px;
  padding-bottom: 12px;
  border-bottom: 1px solid #f0f2f5;
}
.detail-favorite {
  margin-left: auto;
  border: 0;
  background: transparent;
  color: #a0a9b3;
  font-size: 20px;
  cursor: pointer;
}
.detail-favorite.active {
  color: #c8763f;
}
.favorite-error {
  margin: -8px 0 12px;
  color: #a33b2d;
  font-size: 12px;
}
.detail-content :deep(p) {
  font-size: 15px;
  line-height: 1.8;
  color: #1a2a3a;
  margin-bottom: 16px;
  text-indent: 2em;
}
.detail-content :deep(.inline-img) {
  max-width: 100%;
  border-radius: 8px;
  margin: 8px 0;
}
/* 划线回显：用 <span> 而非 <mark>，因为 mark 不在 sanitizeHtml 白名单内 */
.detail-content :deep(.news-hl) {
  border-radius: 2px;
  padding: 0 1px;
}
/* 标记存在但图片已随重复数据被清理时的占位 */
.detail-content :deep(.news-img-missing) {
  color: #8899aa;
  font-size: 13px;
}
.detail-images img {
  max-width: 100%;
  border-radius: 8px;
  margin: 8px 0;
  display: block;
}
.selection-menu {
  position: fixed;
  display: flex;
  gap: 6px;
  align-items: center;
  background: #1a2b5f;
  border-radius: 24px;
  padding: 8px 12px;
  box-shadow: 0 4px 16px rgba(0, 0, 0, 0.25);
  z-index: 100;
}
.color-dot {
  width: 26px;
  height: 26px;
  border-radius: 50%;
  border: 2px solid #fff;
  cursor: pointer;
  padding: 0;
}
.note-btn {
  background: rgba(255, 255, 255, 0.15);
  border: none;
  color: #fff;
  font-size: 13px;
  border-radius: 14px;
  padding: 5px 10px;
  cursor: pointer;
  margin-left: 4px;
}
.note-input {
  position: fixed;
  left: 16px;
  right: 16px;
  bottom: 20px;
  background: #fff;
  border-radius: 12px;
  box-shadow: 0 4px 20px rgba(0, 0, 0, 0.15);
  padding: 12px;
  z-index: 100;
}
.note-textarea {
  width: 100%;
  min-height: 72px;
  border: 1px solid #e8ecf1;
  border-radius: 8px;
  padding: 10px;
  font-size: 14px;
  font-family: inherit;
  outline: none;
  resize: none;
}
.note-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 8px;
}
.note-actions button {
  min-height: 36px;
  padding: 0 16px;
  border-radius: 8px;
  border: none;
  font-size: 14px;
  cursor: pointer;
}
.note-actions .cancel {
  background: #f5f7fa;
  color: #5a6488;
}
.note-actions .save {
  background: linear-gradient(135deg, #1a365d 0%, #2a5298 100%);
  color: #fff;
}
.notes-section {
  margin-top: 24px;
  padding-top: 16px;
  border-top: 1px solid #f0f2f5;
}
.notes-title {
  font-size: 14px;
  color: #5a6488;
  margin: 0 0 12px;
}
.note-item {
  background: #f8f9fc;
  border-radius: 8px;
  padding: 12px;
  margin-bottom: 10px;
  position: relative;
}
.note-quote {
  margin: 0 0 8px;
  padding: 4px 8px;
  font-size: 14px;
  color: #1a2b5f;
  border-radius: 4px;
}
.note-text {
  margin: 0;
  font-size: 13px;
  color: #5a6488;
  line-height: 1.6;
}
.delete-btn {
  position: absolute;
  top: 8px;
  right: 8px;
  background: none;
  border: none;
  color: #c41e3a;
  font-size: 12px;
  cursor: pointer;
}
.news-filters {
  display: grid;
  gap: 7px;
  margin: 0 16px 12px;
}
.filter-scroll {
  display: flex;
  gap: 6px;
  overflow-x: auto;
  padding-bottom: 2px;
}
.filter-scroll--wrap {
  flex-wrap: wrap;
  overflow-x: visible;
}
.filter-toggle {
  border: 0;
  background: transparent;
  color: #2f5d50;
  padding: 4px 4px;
  font-size: 12px;
}
.filter-chip {
  flex: 0 0 auto;
  border: 1px solid #e2e8e5;
  border-radius: 999px;
  background: #fff;
  color: #5f6b66;
  font-size: 12px;
  padding: 4px 9px;
}
.filter-chip.active {
  border-color: #2f5d50;
  background: #2f5d50;
  color: #fff;
}
.unread-toggle {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  color: #68736e;
  font-size: 12px;
}
.topic-row {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
  align-items: center;
  color: #7a8593;
  font-size: 12px;
}
.topic-chip {
  border: 1px solid #f0e0d2;
  border-radius: 999px;
  background: #fff8ef;
  color: #9a5a2c;
  padding: 2px 7px;
  font-size: 11px;
}
.news-summary {
  display: -webkit-box;
  -webkit-line-clamp: 3;
  -webkit-box-orient: vertical;
  overflow: hidden;
  margin: 5px 0;
  color: #697570;
  font-size: 12px;
  line-height: 1.55;
  word-break: break-word;
  overflow-wrap: anywhere;
}
.news-item .tag {
  display: inline-block;
  margin-right: 5px;
  padding: 1px 6px;
  border-radius: 999px;
  background: #eef6f1;
  color: #2f5d50;
  font-size: 11px;
}
.news-item .tag--region {
  background: #f3f4f6;
  color: #5f6b66;
}
.news-item--read .news-title {
  color: #9aa6a1;
}
.detail-tag {
  display: inline-block;
  margin-left: 5px;
  padding: 1px 6px;
  border-radius: 999px;
  background: #eef6f1;
  color: #2f5d50;
  font-size: 11px;
}
.detail-tag--region {
  background: #f3f4f6;
  color: #5f6b66;
}
mark {
  background: #ffe58a;
  color: inherit;
  padding: 0 1px;
  border-radius: 2px;
}
.clip-section,
.related-section {
  margin-top: 22px;
  padding-top: 16px;
  border-top: 1px solid #e7ebe9;
}
.section-title {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.section-title h4 {
  margin: 0;
  font-size: 15px;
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
  padding: 10px;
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
}
.related-list {
  padding-left: 20px;
  color: #3f4d48;
  font-size: 13px;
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
  padding: 16px;
  background: rgba(16, 28, 24, .42);
}
.related-dialog {
  width: 100%;
  max-height: 80vh;
  overflow-y: auto;
  padding: 18px;
  border-radius: 14px;
  background: #fff;
}
.related-dialog__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.related-dialog__head h4 {
  margin: 0;
}
.related-dialog__head button {
  border: 0;
  background: transparent;
  color: #7a8593;
  font-size: 24px;
}
.related-dialog__list {
  padding-left: 18px;
  color: #3f4d48;
  line-height: 1.7;
}
.related-question {
  margin: 12px 0 6px;
}

/* 移动端沉浸式阅读 */
.mobile-news-page {
  --reader-bg: #f4f1ea;
  --reader-surface: #fffdf8;
  --reader-text: #29332e;
  --reader-muted: #7f8a83;
  --reader-border: #e8e2d6;
  --reader-accent: #2f5d50;
  background: var(--reader-bg);
  transition: background 0.3s ease, color 0.3s ease;
}
.reader-progress {
  position: fixed;
  top: 0;
  left: 0;
  right: 0;
  z-index: 200;
  height: 3px;
}
.reader-progress span {
  display: block;
  height: 100%;
  background: linear-gradient(90deg, #2f5d50, #c8763f);
  box-shadow: 0 0 10px rgba(200, 118, 63, 0.45);
  transition: width 0.12s linear;
}
.reader-toolbar {
  position: sticky;
  top: 52px;
  z-index: 9;
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 8px;
  width: fit-content;
  max-width: 100%;
  margin: 0 0 18px auto;
  padding: 5px 7px;
  border: 1px solid var(--reader-border);
  border-radius: 999px;
  background: color-mix(in srgb, var(--reader-surface) 86%, transparent);
  box-shadow: 0 6px 18px rgba(30, 40, 32, 0.08);
  backdrop-filter: blur(14px);
  -webkit-backdrop-filter: blur(14px);
  color: var(--reader-muted);
  font-size: 11px;
}
.reader-toolbar__time {
  padding: 0 4px;
  white-space: nowrap;
}
.reader-font-switch {
  display: flex;
  gap: 2px;
  padding: 2px;
  border-radius: 999px;
  background: color-mix(in srgb, var(--reader-text) 6%, transparent);
}
.reader-font-switch button {
  width: 25px;
  height: 24px;
  border: 0;
  border-radius: 999px;
  background: transparent;
  color: var(--reader-muted);
  font-size: 11px;
}
.reader-font-switch button.active {
  background: var(--reader-surface);
  color: var(--reader-text);
  box-shadow: 0 2px 6px rgba(30, 40, 32, 0.12);
}
.reader-theme-btn {
  width: 28px;
  height: 26px;
  padding: 0;
  border: 1px solid var(--reader-border);
  border-radius: 50%;
  background: transparent;
  color: var(--reader-text);
  font-size: 14px;
  line-height: 1;
}
.news-detail {
  width: 100%;
  max-width: 760px;
  box-sizing: border-box;
  margin: 0 auto;
  padding: 22px 18px 96px;
  background: var(--reader-surface);
  transition: background 0.3s ease;
}
.detail-title {
  color: var(--reader-text);
  font-family: 'Noto Serif SC', 'Songti SC', 'STSong', serif;
  font-size: 27px;
  line-height: 1.42;
  letter-spacing: 0.01em;
}
.detail-meta {
  color: var(--reader-muted);
  border-bottom-color: var(--reader-border);
}
.detail-tag {
  background: color-mix(in srgb, var(--reader-accent) 12%, transparent);
  color: var(--reader-accent);
}
.detail-favorite {
  color: var(--reader-muted);
}
.detail-favorite.active {
  color: #c8763f;
}
.detail-content {
  color: var(--reader-text);
  font-family: 'Noto Serif SC', 'Songti SC', 'STSong', serif;
  font-size: 17px;
  line-height: 1.92;
  text-align: justify;
  text-justify: inter-ideograph;
}
.detail-content :deep(p) {
  margin: 0 0 1.3em;
  color: var(--reader-text);
  font-size: inherit;
  line-height: inherit;
  text-indent: 2em;
}
.detail-content :deep(p:first-of-type) {
  text-indent: 0;
}
.detail-content :deep(p:first-of-type::first-letter) {
  float: left;
  margin: 0.08em 0.12em 0 0;
  color: var(--reader-accent);
  font-size: 3em;
  line-height: 0.9;
  font-weight: 700;
}
.detail-content :deep(h2),
.detail-content :deep(h3) {
  color: var(--reader-text);
  font-family: inherit;
}
.detail-content :deep(blockquote) {
  margin: 1.4em 0;
  padding: 0.8em 1em;
  border-left: 3px solid var(--reader-accent);
  background: color-mix(in srgb, var(--reader-text) 5%, transparent);
  color: var(--reader-muted);
}
.detail-content :deep(.inline-img),
.detail-images img {
  display: block;
  box-sizing: border-box;
  max-width: 100%;
  height: auto;
  margin: 1.4em auto;
  border-radius: 12px;
  object-fit: contain;
  box-shadow: 0 7px 20px rgba(35, 44, 37, 0.1);
}
.detail-images {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
  max-width: 100%;
}
.detail-images img {
  width: 100%;
  margin: 0;
}
.detail-images img:only-child {
  grid-column: 1 / -1;
}
.reader-size-sm .detail-content {
  font-size: 15px;
  line-height: 1.9;
}
.reader-size-md .detail-content {
  font-size: 17px;
  line-height: 1.92;
}
.reader-size-lg .detail-content {
  font-size: 19px;
  line-height: 2.02;
}
.reader-theme-dark {
  --reader-bg: #101713;
  --reader-surface: #18211c;
  --reader-text: #e4ebe5;
  --reader-muted: #99a89f;
  --reader-border: #2d3b33;
  --reader-accent: #91c5ad;
  background: var(--reader-bg);
}
.reader-theme-dark .topbar {
  border-bottom-color: var(--reader-border);
  background: #141d18;
}
.reader-theme-dark .title,
.reader-theme-dark .back-btn,
.reader-theme-dark .fav-link,
.reader-theme-dark .spacer {
  color: #dce7df;
}
.reader-theme-dark .detail-meta {
  color: var(--reader-muted);
}
.reader-theme-dark .detail-tag {
  background: #22352b;
  color: #a7d3bd;
}
.reader-theme-dark .detail-tag--region {
  background: #26302b;
  color: #a4b4aa;
}
.reader-theme-dark .ai-panel {
  border-color: var(--reader-border);
  background: #1d2922;
}
.reader-theme-dark :deep(.news-ai-card) {
  border-color: var(--reader-border);
  background: #1d2922;
  color: var(--reader-text);
}
.reader-theme-dark :deep(.ai-section) {
  border-bottom-color: var(--reader-border);
}
.reader-theme-dark :deep(.ai-section h3),
.reader-theme-dark :deep(.ai-summary),
.reader-theme-dark :deep(.exam-point-list li) {
  color: var(--reader-text);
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
.reader-theme-dark .ai-block ul {
  color: var(--reader-text);
}
.reader-theme-dark .ai-empty {
  border-color: var(--reader-border);
  background: #1d2922;
  color: var(--reader-muted);
}
.reader-theme-dark .note-item,
.reader-theme-dark .clip-item {
  background: #1d2922;
}
.reader-theme-dark .note-item p,
.reader-theme-dark .note-quote,
.reader-theme-dark .clip-item blockquote {
  color: var(--reader-text);
}
.reader-theme-dark .selection-menu {
  background: #24382d;
}
@media (min-width: 768px) {
  .news-detail {
    margin: 20px auto;
    border-radius: 18px;
    box-shadow: 0 16px 45px rgba(29, 42, 34, 0.1);
  }
}
@media (max-width: 420px) {
  .news-detail {
    padding: 18px 16px 92px;
  }
  .detail-title {
    font-size: 24px;
  }
  .reader-toolbar__time {
    display: none;
  }
  .detail-images {
    grid-template-columns: 1fr;
  }
}
</style>
