<!-- 手机端收藏（按类型分类：新闻收藏 / 典题收藏 / 全部） -->
<template>
  <div class="page">
    <header class="topbar">
      <button class="back-btn" @click="goBack" aria-label="返回">←</button>
      <h1 class="title">收藏与笔记</h1>
      <button class="notes-link" @click="router.push('/mobile/notes')">我的笔记</button>
    </header>

    <!-- 类型分类：后端已把新闻收藏(NewsFavorite)与典题收藏(FavoriteQuestion)分表存储，
         原实现按「科目」过滤属于误用 —— 科目不是收藏的类型维度。 -->
    <div class="type-tabs">
      <div
        v-for="t in TYPE_TABS"
        :key="t.key"
        :class="['type-tab', { active: currentType === t.key }]"
        @click="selectType(t.key)"
      >{{ t.name }}</div>
    </div>

    <main class="list">
      <div
        v-for="item in filteredItems"
        :key="item.key"
        class="card"
        :class="{ 'is-clickable': item.type === 'news' }"
        :role="item.type === 'news' ? 'button' : undefined"
        :tabindex="item.type === 'news' ? 0 : undefined"
        @click="openItem(item)"
        @keydown.enter="openItem(item)"
      >
        <div class="q-title">{{ item.title }}</div>
        <span v-if="item.type === 'news'" class="card-arrow" aria-hidden="true">›</span>
        <div class="q-meta" v-if="item.metaTags.length">
          <span class="tag" :class="{ news: item.type === 'news' }">{{ item.typeLabel }}</span>
          <span class="tag" v-for="(t, i) in item.metaTags" :key="i">{{ t }}</span>
        </div>
        <div class="q-answer" v-if="item.answer">答案：{{ item.answer }}</div>
        <div class="card-metrics" v-if="item.readingSeconds || item.noteCount">
          <span>{{ item.type === 'news' ? '阅读' : '作答' }} {{ formatDuration(item.readingSeconds) }}</span>
          <span class="dot">·</span>
          <span>{{ item.noteCount || 0 }} 条笔记</span>
        </div>
        <div class="card-foot">
          <span class="fav-date">收藏于 {{ formatDate(item.createTime) }}</span>
          <button class="unfav-btn" @click.stop="removeFav(item)">取消收藏</button>
        </div>
      </div>
      <div v-if="!filteredItems.length && !loading" class="empty">{{ emptyText }}</div>
      <div v-if="loading" class="empty">加载中...</div>
    </main>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted } from 'vue';
import { useRouter } from 'vue-router';
import { renderQuestionSummary } from '@/utils/questionRender';
import { useNotesStore } from '@/modules/notes/store';

const router = useRouter();
const store = useNotesStore();

const loading = computed(() => store.loading);
const currentType = ref<'news' | 'question' | 'all'>('all');

// 新闻收藏与典题收藏是后端两张不同的表，字段结构也不同，
// 这里归一化成同一形状供列表渲染，避免模板里到处做类型判断。
type FavItem = {
  key: string;
  type: 'news' | 'question';
  typeLabel: string;
  favId: number;
  title: string;
  metaTags: string[];
  answer?: string;
  createTime: string;
  newsId?: number;
  readingSeconds?: number;
  noteCount?: number;
};

const newsItems = computed<FavItem[]>(() =>
  store.newsFavorites
    .filter((it) => it.fav_type === 'news')
    .map((it) => ({
      key: 'n_' + it.fav_id,
      type: 'news' as const,
      typeLabel: '新闻',
      favId: it.fav_id,
      title: it.title || it.content || '未命名新闻',
      metaTags: [it.source, it.category].filter(Boolean) as string[],
      createTime: it.create_time || '',
      newsId: it.news_id || it.fav_id,
      readingSeconds: Number(it.reading_seconds || 0),
      noteCount: Number(it.note_count || 0),
    }))
);

const questionItems = computed<FavItem[]>(() =>
  store.questionFavorites.map((it) => ({
    key: 'q_' + it.fav_id,
    type: 'question' as const,
    typeLabel: '典题',
    favId: it.fav_id,
    title: renderQuestionSummary(it.question_content),
    metaTags: [it.subject_name, it.subcategory].filter(Boolean) as string[],
    answer: it.answer || '',
    createTime: it.create_time || '',
    readingSeconds: Number(it.reading_seconds || 0),
    noteCount: Number(it.note_count || 0),
  }))
);

const TYPE_TABS = [
  { key: 'news', name: '新闻收藏' },
  { key: 'question', name: '典题收藏' },
  { key: 'all', name: '全部' },
] as const;

const filteredItems = computed<FavItem[]>(() => {
  if (currentType.value === 'news') return newsItems.value;
  if (currentType.value === 'question') return questionItems.value;
  return [...newsItems.value, ...questionItems.value].sort((a, b) =>
    String(b.createTime).localeCompare(String(a.createTime))
  );
});

const emptyText = computed(() => {
  if (currentType.value === 'news') return '暂无新闻收藏';
  if (currentType.value === 'question') return '暂无典题收藏';
  return '暂无收藏';
});

const formatDuration = (seconds?: number) => {
  const value = Number(seconds || 0);
  if (value <= 0) return '不足 1 分钟';
  if (value < 60) return value + ' 秒';
  return Math.round(value / 60) + ' 分钟';
};

const formatDate = (raw: string) => {
  if (!raw) return '未知时间';
  const d = new Date(raw.replace(' ', 'T'));
  if (Number.isNaN(d.getTime())) return raw.slice(0, 16);
  const pad = (n: number) => String(n).padStart(2, '0');
  return d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate()) + ' ' + pad(d.getHours()) + ':' + pad(d.getMinutes());
};

const openItem = (item: FavItem) => {
  // 典题暂不单独跳题（手机端没有独立题目详情路由），新闻直接进正文
  if (item.type !== 'news' || !item.newsId) return;
  router.push('/mobile/news/' + item.newsId);
};

const goBack = () => {
  if (window.history.length > 1) router.back();
  else router.push('/mobile/home');
};

const selectType = (key: 'news' | 'question' | 'all') => {
  currentType.value = key;
};

const fetchFavorites = async () => {
  try {
    await store.loadFavorites();
    if (store.error) console.error('获取收藏失败:', store.error);
  } catch (e) {
    console.error('获取收藏失败:', e);
  }
};

const removeFav = async (item: FavItem) => {
  try {
    await store.removeFavorite(item.favId, item.type);
  } catch (e) {
    console.error('取消收藏失败:', store.error || e);
  }
};

onMounted(fetchFavorites);
</script>

<style scoped>
.page {
  min-height: 100vh;
  background: #F5F7FA;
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
.back-btn { background: none; border: none; font-size: 22px; color: #1a2b5f; cursor: pointer; padding: 4px 8px; }
.title { font-size: 16px; font-weight: 600; color: #1a2b5f; margin: 0; }
.notes-link { border: 0; background: none; font-size: 12px; color: #1d4ed8; padding: 6px 4px; }

.type-tabs { display: flex; gap: 8px; padding: 12px 12px 0; }
.type-tab { flex-shrink: 0; padding: 6px 14px; font-size: 13px; color: #5a6488; background: #fff; border-radius: 16px; cursor: pointer; }
.type-tab.active { background: #1A365D; color: #fff; }

.list { flex: 1; padding: 12px; }
.card { background: #fff; border-radius: 12px; padding: 16px; margin-bottom: 12px; box-shadow: 0 2px 8px rgba(26, 54, 95, 0.04); }
.card { position: relative; }
.card.is-clickable { cursor: pointer; }
.card-arrow { position: absolute; right: 12px; top: 12px; font-size: 20px; line-height: 1; color: #a9b6c8; }
.card.is-clickable .q-title { padding-right: 18px; }
.card.is-clickable:active { background: #f8faff; }
.card-metrics { display: flex; align-items: center; gap: 6px; margin-top: 8px; font-size: 12px; color: #5b6b82; }
.card-metrics .dot { color: #b9c4d4; }
.card-foot { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
.fav-date { font-size: 11px; color: #8b99ad; }
.q-title { font-size: 15px; font-weight: 600; color: #1a2b5f; line-height: 1.5; margin-bottom: 8px; }
.q-meta { display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 8px; }
.tag { font-size: 12px; color: #5a6488; background: #f0f3f7; padding: 3px 8px; border-radius: 6px; }
.tag.news { color: #1A365D; background: #e8eefc; }
.q-answer { font-size: 13px; color: #5a6488; margin-bottom: 8px; }
.unfav-btn { min-height: 36px; padding: 0 16px; border: 1px solid #ffccc7; background: #fff2f0; color: #c41e3a; border-radius: 8px; font-size: 13px; cursor: pointer; }
.empty { text-align: center; color: #8899aa; padding: 40px 0; }
</style>