<template>
  <div class="fav-page">
    <header class="fav-head">
      <button
        type="button"
        class="back-btn"
        aria-label="返回金句库"
        @click="goBack">
        ←
      </button>
      <div>
        <h1>金句收藏</h1>
        <p>你在金句库和每日金句保存的内容</p>
      </div>
      <router-link class="news-fav-link" :to="newsFavoritesPath">
        新闻收藏 →
      </router-link>
    </header>

    <div class="fav-tools">
      <input v-model="keyword" type="search" placeholder="搜索金句内容、作者、来源" aria-label="搜索金句收藏" />
      <div class="category-chips">
        <button type="button" :class="{ active: !category }" @click="category = ''">全部</button>
        <button
          v-for="item in categories"
          :key="item"
          type="button"
          :class="{ active: category === item }"
          @click="category = item">
          {{ item }}
        </button>
      </div>
    </div>

    <div class="type-tabs" role="tablist">
      <button type="button" :class="{ active: activeTab === 'favorites' }" @click="activeTab = 'favorites'">
        金句库收藏
      </button>
      <button type="button" :class="{ active: activeTab === 'clips' }" @click="activeTab = 'clips'">
        我的新闻金句
      </button>
    </div>

    <div v-if="error" class="state error">
      <p>{{ error }}</p>
      <button type="button" @click="load">重试</button>
    </div>
    <div v-else-if="loading" class="state">收藏加载中...</div>

    <section v-else-if="activeTab === 'clips'">
      <div v-if="!filteredClips.length" class="state">暂无新闻金句，去新闻详情划词收藏</div>
      <div v-else class="fav-list">
        <article v-for="clip in filteredClips" :key="clip.clip_id" class="fav-card">
          <div class="fav-card__top">
            <span class="clip-badge">新闻金句</span>
            <router-link class="clip-news" :to="`${devicePrefix}/news/${clip.news_id}`">
              {{ clip.news_title }} →
            </router-link>
          </div>
          <blockquote>{{ clip.quote_text }}</blockquote>
          <footer>
            <span>{{ clip.note || '来自新闻阅读' }}</span>
            <span v-if="clip.create_time">{{ clip.create_time.slice(0, 10) }}</span>
          </footer>
        </article>
      </div>
    </section>

    <section v-else>
      <div v-if="!filteredFavorites.length" class="state">暂无金句收藏</div>
      <div v-else class="fav-list">
        <article
          v-for="item in filteredFavorites"
          :key="item.fav_type + item.fav_id"
          class="fav-card">
          <div class="fav-card__top">
            <QuoteCategoryTag :category="item.category" />
            <button
              type="button"
              class="remove-btn"
              @click="removeFavorite(item)">
              取消收藏
            </button>
          </div>
          <blockquote>{{ item.content }}</blockquote>
          <div v-if="item.translation || item.explanation || item.exam_points?.length" class="quote-reading">
            <div v-if="item.translation" class="quote-reading__row">
              <span class="quote-reading__label">翻译</span>
              <p>{{ item.translation }}</p>
            </div>
            <div v-if="item.explanation" class="quote-reading__row">
              <span class="quote-reading__label">释义</span>
              <p>{{ item.explanation }}</p>
            </div>
            <div v-if="item.exam_points?.length" class="quote-reading__points">
              <span class="quote-reading__label">申论考点</span>
              <span v-for="point in item.exam_points" :key="point" class="quote-point">{{ point }}</span>
            </div>
          </div>
          <footer>
            <span>{{ item.author || item.source || '佚名' }}</span>
            <span v-if="item.author && displaySource(item.author, item.source)">
              · {{ displaySource(item.author, item.source) }}
            </span>
          </footer>
        </article>
      </div>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import { apiClient } from '@/services/api/client';
import { fetchNewsQuoteClips, type NewsQuoteClip } from '@/modules/news/api';
import QuoteCategoryTag from '@/components/quotes/QuoteCategoryTag.vue';

interface QuoteFavorite {
  fav_type: 'quote';
  fav_id: number;
  quote_id: number;
  content: string;
  source: string;
  category: string;
  author: string;
  translation?: string;
  explanation?: string;
  exam_points?: string[];
  obsidian_source?: string;
  create_time: string;
}

interface UserNewsQuote extends NewsQuoteClip {}

const router = useRouter();
const route = useRoute();
const devicePrefix = computed(() =>
  route.path.startsWith('/tablet')
    ? '/tablet'
    : route.path.startsWith('/mobile')
      ? '/mobile'
      : ''
);
const newsFavoritesPath = computed(() =>
  route.path.startsWith('/tablet')
    ? '/tablet/news/favorites'
    : route.path.startsWith('/mobile')
      ? '/mobile/favorites'
      : '/news/favorites'
);
const items = ref<QuoteFavorite[]>([]);
const clips = ref<UserNewsQuote[]>([]);
const loading = ref(false);
const error = ref('');
const keyword = ref('');
const category = ref('');
const activeTab = ref<'favorites' | 'clips'>('clips');

const categories = computed(() =>
  Array.from(new Set(items.value.map((item) => item.category).filter(Boolean)))
);
const filteredFavorites = computed(() => {
  const term = keyword.value.trim().toLowerCase();
  return items.value.filter((item) => {
    if (category.value && item.category !== category.value) return false;
    if (!term) return true;
    return [item.content, item.author, item.source, item.category]
      .filter(Boolean)
      .some((value) => String(value).toLowerCase().includes(term));
  });
});
const filteredClips = computed(() => {
  const term = keyword.value.trim().toLowerCase();
  return clips.value.filter((clip) => {
    if (!term) return true;
    return [clip.quote_text, clip.news_title, clip.note]
      .filter(Boolean)
      .some((value) => String(value).toLowerCase().includes(term));
  });
});

async function load(): Promise<void> {
  loading.value = true;
  error.value = '';
  try {
    const response = await apiClient.request<{ items: QuoteFavorite[] }>({
      url: '/api/collection/news-favorites',
      method: 'GET',
      params: { type: 'quote', page: 1, page_size: 100 },
      baseURL: ''
    });
    items.value = (response.data.items || []).filter(
      (item) => item.fav_type === 'quote'
    );
    try {
      clips.value = (await fetchNewsQuoteClips()).items || [];
    } catch {
      clips.value = [];
    }
  } catch (e) {
    error.value = e instanceof Error ? e.message : '收藏加载失败';
  } finally {
    loading.value = false;
  }
}

async function removeFavorite(item: QuoteFavorite): Promise<void> {
  try {
    if (item.quote_id) {
      await apiClient.request({
        url: `/api/quotes/${item.quote_id}/favorite`,
        method: 'POST',
        baseURL: ''
      });
    } else if (item.obsidian_source) {
      await apiClient.request({
        url: `/api/quotes/obsidian/${encodeURIComponent(item.obsidian_source)}/favorite`,
        method: 'POST',
        baseURL: ''
      });
    }
    items.value = items.value.filter((row) => row.fav_id !== item.fav_id);
  } catch (e) {
    error.value = e instanceof Error ? e.message : '取消收藏失败';
  }
}

function goBack(): void {
  router.replace(
    route.path.startsWith('/tablet')
      ? '/tablet/quotes'
      : route.path.startsWith('/mobile')
        ? '/mobile/quotes'
        : '/quotes'
  );
}

function displaySource(author: string, source: string): string {
  const a = (author || '').trim();
  const s = (source || '').trim();
  if (!a || !s || !s.startsWith(a)) return s;
  return s
    .slice(a.length)
    .replace(/^[\s·•—\-/|:：]+/, '')
    .trim();
}

onMounted(() => {
  void load();
});
</script>

<style scoped>
.fav-page {
  box-sizing: border-box;
  max-width: 900px;
  min-height: 100vh;
  margin: 0 auto;
  padding: 24px 18px 60px;
  background: #fbfaf7;
  color: #1f2321;
}

.fav-head {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  margin-bottom: 22px;
}

.fav-head h1 {
  margin: 0;
  font-size: 24px;
}

.fav-head p {
  margin: 5px 0 0;
  color: #8a928b;
  font-size: 13px;
}

.back-btn {
  padding: 2px 5px;
  border: 0;
  background: transparent;
  color: #2f5d50;
  font-size: 22px;
  cursor: pointer;
}

.news-fav-link {
  margin-left: auto;
  padding-top: 5px;
  color: #2f5d50;
  font-size: 13px;
  text-decoration: none;
}

.fav-list {
  display: grid;
  gap: 10px;
}

.fav-card {
  padding: 18px 20px;
  border: 1px solid #ece8df;
  border-radius: 13px;
  background: #fff;
  box-shadow: 0 5px 16px rgba(31, 35, 33, 0.04);
}

.fav-card__top {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.remove-btn {
  border: 0;
  background: transparent;
  color: #a09a90;
  font-size: 12px;
  cursor: pointer;
}

.fav-card blockquote {
  margin: 13px 0;
  color: #2f3933;
  font-size: 16px;
  line-height: 1.8;
}

.fav-card footer {
  color: #8a928b;
  font-size: 12px;
}

.state {
  padding: 36px 0;
  color: #8a928b;
  text-align: center;
}

.state.error {
  color: #9d4436;
}

.state button {
  margin-top: 8px;
  padding: 6px 13px;
  border: 1px solid #d9d3c8;
  border-radius: 8px;
  background: #fff;
  color: #2f5d50;
  cursor: pointer;
}

@media (max-width: 640px) {
  .fav-page {
    padding: 16px 12px 48px;
  }
}
.fav-tools {
  display: grid;
  gap: 9px;
  margin-bottom: 14px;
}
.fav-tools input {
  width: 100%;
  box-sizing: border-box;
  padding: 9px 11px;
  border: 1px solid #d9d3c8;
  border-radius: 9px;
  background: #fff;
  font-size: 13px;
  outline: none;
}
.fav-tools input:focus {
  border-color: #2f5d50;
}
.category-chips,
.type-tabs {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.category-chips button,
.type-tabs button {
  padding: 5px 10px;
  border: 1px solid #e4e8e4;
  border-radius: 999px;
  background: #fff;
  color: #66716b;
  font-size: 12px;
  cursor: pointer;
}
.category-chips button.active,
.type-tabs button.active {
  border-color: #2f5d50;
  background: #2f5d50;
  color: #fff;
}
.type-tabs {
  margin-bottom: 14px;
}
.clip-badge {
  padding: 3px 7px;
  border-radius: 6px;
  background: #eef6f1;
  color: #2f5d50;
  font-size: 11px;
}
.clip-news {
  margin-left: auto;
  color: #2f5d50;
  font-size: 12px;
  text-decoration: none;
}
/* 与首页深海军蓝 + 公安红统一 */
.fav-page {
  max-width: 1000px;
  background: #f5f7fa;
}
.fav-head {
  align-items: center;
  padding: 20px 22px;
  border-radius: 18px;
  background: linear-gradient(135deg, #1a365d 0%, #2a5298 100%);
  box-shadow: 0 10px 28px rgba(16, 42, 71, 0.14);
}
.fav-head h1,
.fav-head p,
.fav-head .back-btn,
.fav-head .news-fav-link {
  color: #fff;
}
.fav-head p {
  color: rgba(255, 255, 255, 0.78);
}
.fav-head .back-btn {
  background: rgba(255, 255, 255, 0.12);
  border-radius: 50%;
  width: 34px;
  height: 34px;
}
.fav-card {
  border-left: 4px solid #c41e3a;
  border-color: #e5ebf3;
  box-shadow: 0 5px 18px rgba(16, 42, 71, 0.06);
}
.fav-card blockquote {
  color: #1a2b5f;
  font-family: 'Noto Serif SC', 'STSong', 'Songti SC', serif;
}
.category-chips button.active,
.type-tabs button.active {
  border-color: #1a365d;
  background: #1a365d;
}
.clip-badge {
  background: #fff0f2;
  color: #a83246;
}
.quote-reading {
  display: grid;
  gap: 8px;
  margin: 0 0 14px;
  padding: 12px 14px;
  border-radius: 10px;
  background: #f8f6f1;
}
.quote-reading__row {
  display: grid;
  grid-template-columns: 42px minmax(0, 1fr);
  gap: 9px;
  align-items: start;
}
.quote-reading__label {
  color: #8a928b;
  font-size: 11px;
  font-weight: 700;
  line-height: 1.8;
  white-space: nowrap;
}
.quote-reading__row p {
  margin: 0;
  color: #4e5a53;
  font-size: 13px;
  line-height: 1.8;
}
.quote-reading__points {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}
.quote-point {
  padding: 3px 8px;
  border-radius: 999px;
  background: #eaf2ee;
  color: #2f5d50;
  font-size: 11px;
}
</style>
