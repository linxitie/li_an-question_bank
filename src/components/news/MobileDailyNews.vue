<template>
  <section class="mobile-news-panel">
    <header class="mobile-news-panel__head">
      <div>
        <span class="eyebrow">每日新闻</span>
        <p>权威时政 · 公安要闻</p>
      </div>
      <router-link :to="morePath" class="more-link">更多 →</router-link>
    </header>

    <div v-if="loading" class="state">加载中...</div>
    <div v-else-if="!items.length" class="state">暂无新闻</div>
    <div v-else class="mobile-news-list">
      <article
        v-for="item in items"
        :key="item.id"
        class="mobile-news-item"
        @click="openNews(item)">
        <div class="mobile-news-item__top">
          <h3>{{ item.title }}</h3>
          <button
            type="button"
            class="favorite-btn"
            :class="{ active: item.is_favorited }"
            :aria-label="item.is_favorited ? '取消收藏' : '收藏新闻'"
            @click.stop="toggleFavorite(item)">
            {{ item.is_favorited ? '★' : '☆' }}
          </button>
        </div>
        <p v-if="item.ai_summary || item.summary" class="summary">
          {{ item.ai_summary || item.summary }}
        </p>
        <footer>
          <span>{{ item.category || '新闻' }}</span>
          <span>{{ formatDate(item.publish_date) }}</span>
        </footer>
      </article>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue';
import { useRoute, useRouter } from 'vue-router';

interface MobileNewsItem {
  id: number;
  title: string;
  summary?: string;
  ai_summary?: string;
  category?: string;
  publish_date?: string;
  is_favorited?: boolean;
}

const router = useRouter();
const route = useRoute();
const devicePrefix = computed(() =>
  route.path.startsWith('/tablet') ? '/tablet' : '/mobile'
);
const morePath = computed(() => `${devicePrefix.value}/news`);
const items = ref<MobileNewsItem[]>([]);
const loading = ref(false);

function formatDate(value?: string): string {
  return value ? value.slice(0, 10) : '';
}

function openNews(item: MobileNewsItem): void {
  router.push(`${devicePrefix.value}/news/${item.id}`);
}

function authHeaders(): Record<string, string> {
  const auth = (window as any).__VTJ_AUTH__;
  if (auth && auth.isLoggedIn && auth.isLoggedIn()) {
    return auth.getJsonHeaders ? auth.getJsonHeaders() : {};
  }
  return {};
}

async function toggleFavorite(item: MobileNewsItem): Promise<void> {
  const auth = (window as any).__VTJ_AUTH__;
  if (!auth || !auth.isLoggedIn || !auth.isLoggedIn()) return;
  try {
    const response = await fetch(`/api/news/${item.id}/favorite`, {
      method: 'POST',
      headers: authHeaders()
    });
    if (!response.ok) throw new Error('收藏失败');
    const data = await response.json();
    item.is_favorited = !!data.favorited;
  } catch {
    // 不阻断阅读
  }
}

async function load(): Promise<void> {
  loading.value = true;
  try {
    const response = await fetch('/api/news?limit=5', {
      headers: authHeaders()
    });
    if (!response.ok) throw new Error('获取新闻失败');
    const data = await response.json();
    items.value = data.items || [];
  } catch {
    items.value = [];
  } finally {
    loading.value = false;
  }
}

onMounted(() => {
  void load();
});
</script>

<style scoped>
.mobile-news-panel {
  min-width: 0;
  margin: 18px 16px 0;
}

.mobile-news-panel__head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  margin-bottom: 10px;
}

.eyebrow {
  color: #1a365d;
  font-size: 17px;
  font-weight: 700;
}

.mobile-news-panel__head p {
  margin: 3px 0 0;
  color: #7d8ba0;
  font-size: 11px;
}

.more-link {
  padding-top: 3px;
  color: #c41e3a;
  font-size: 12px;
  text-decoration: none;
}

.mobile-news-list {
  display: grid;
  min-width: 0;
  gap: 9px;
}

.mobile-news-item {
  min-width: 0;
  padding: 14px 15px;
  overflow: hidden;
  border: 1px solid #e5ebf3;
  border-radius: 14px;
  background: #fff;
  box-shadow: 0 4px 14px rgba(16, 42, 71, 0.05);
  transition: border-color .2s, box-shadow .2s, transform .2s;
}

.mobile-news-item:hover {
  border-color: #cbd8e8;
  box-shadow: 0 8px 22px rgba(16, 42, 71, 0.09);
  transform: translateY(-1px);
}

.mobile-news-item__top {
  display: flex;
  align-items: flex-start;
  gap: 8px;
}

.mobile-news-item h3 {
  flex: 1;
  min-width: 0;
  margin: 0;
  color: #1a2b5f;
  font-size: 15px;
  font-weight: 700;
  line-height: 1.5;
  overflow-wrap: anywhere;
}

.favorite-btn {
  flex: 0 0 auto;
  width: 25px;
  height: 25px;
  padding: 0;
  border: 0;
  border-radius: 50%;
  background: #f6f8fb;
  color: #b1bac3;
  font-size: 17px;
  line-height: 1;
}

.favorite-btn.active {
  color: #d9a72d;
}

.summary {
  display: -webkit-box;
  margin: 7px 0 0;
  overflow: hidden;
  color: #68778c;
  font-size: 12px;
  line-height: 1.6;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  overflow-wrap: anywhere;
}

.mobile-news-item footer {
  display: flex;
  flex-wrap: wrap;
  gap: 7px 10px;
  margin-top: 8px;
  color: #8a96a8;
  font-size: 11px;
}

.mobile-news-item footer span:first-child {
  padding: 2px 7px;
  border-radius: 999px;
  background: #edf3fb;
  color: #53657a;
}

.state {
  padding: 24px 0;
  color: #9aa3ad;
  font-size: 13px;
  text-align: center;
}
</style>
