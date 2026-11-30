<template>
  <div class="job-list-page">
    <header class="job-hero">
      <button type="button" class="back-btn" aria-label="返回首页" @click="goBack">←</button>
      <div class="job-hero__main">
        <span class="ds-eyebrow">招考信息 · 已审核</span>
        <h1>{{ category || '全部招考' }}</h1>
        <p>按发布单位、地区和报名状态筛选，查看公告原文与时间安排。</p>
      </div>
      <span class="job-count">{{ filteredItems.length }} 条</span>
    </header>

    <section class="job-tools ds-card">
      <label class="search-field">
        <span aria-hidden="true">⌕</span>
        <input
          v-model="keyword"
          type="search"
          placeholder="搜索公告标题、发布单位"
          aria-label="搜索招考公告" />
      </label>
      <div class="region-chips" aria-label="地区筛选">
        <button type="button" :class="{ active: !region }" @click="region = ''">全部地区</button>
        <button
          v-for="item in regions"
          :key="item"
          type="button"
          :class="{ active: region === item }"
          @click="region = item">
          {{ item }}
        </button>
      </div>
    </section>

    <div v-if="loading" class="state">招考信息加载中...</div>
    <div v-else-if="error" class="state error">
      <p>{{ error }}</p>
      <button type="button" @click="load">重试</button>
    </div>
    <div v-else-if="!filteredItems.length" class="state">暂无匹配的招考信息</div>

    <section v-else class="job-list">
      <article
        v-for="item in filteredItems"
        :key="item.id"
        class="job-card"
        @click="expandedId = expandedId === item.id ? null : item.id">
        <div class="job-card__top">
          <div>
            <h2>{{ item.title }}</h2>
            <p class="job-meta">
              <span>{{ item.source_name || item.organization || '未知来源' }}</span>
              <span>{{ item.publish_time || item.publish_date || '发布时间未知' }}</span>
            </p>
          </div>
          <div class="job-card__actions">
            <button
              type="button"
              class="fav-btn"
              :class="{ active: item.is_favorited }"
              :aria-label="item.is_favorited ? '取消收藏' : '收藏该招考公告'"
              :title="item.is_favorited ? '取消收藏' : '收藏该招考公告'"
              @click.stop="toggleFavorite(item)">
              {{ item.is_favorited ? '★' : '☆' }}
            </button>
            <span class="status-badge" :style="{ color: item.status_color, background: `${item.status_color}18` }">
              {{ item.status_label || item.tag || '招考信息' }}
            </span>
          </div>
        </div>
        <div class="job-tags">
          <span>{{ item.category }}</span>
          <span v-if="item.region">{{ item.region }}</span>
          <span v-if="item.registration_end">截止 {{ item.registration_end }}</span>
        </div>
        <p class="job-summary">{{ item.content }}</p>

        <div v-if="expandedId === item.id" class="job-detail" @click.stop>
          <p class="job-detail__content">{{ item.content }}</p>
          <a
            v-if="item.link_valid && item.source_url"
            :href="item.source_url"
            target="_blank"
            rel="noopener noreferrer"
            class="source-link">
            查看原文 ↗
          </a>
          <p v-else class="source-warning">
            ⚠️ 原文链接已失效。来源官网：{{ item.source_name || item.organization || '未知' }}，
            发布时间：{{ item.publish_time || item.publish_date || '未知' }}
          </p>
        </div>
      </article>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import { fetchRecruitmentList, type RecruitmentItem } from '@/modules/recruitment/api';

const route = useRoute();
const router = useRouter();
const category = computed(() => String(route.query.category || ''));
const keyword = ref('');
const region = ref('');
const loading = ref(false);
const error = ref('');
const items = ref<RecruitmentItem[]>([]);
const expandedId = ref<number | null>(null);
const isLoggedIn = ref(false);

function auth(): any {
  return (window as any).__VTJ_AUTH__;
}

function authHeaders(): Record<string, string> {
  const a = auth();
  return a && a.isLoggedIn && a.isLoggedIn() && a.getJsonHeaders
    ? a.getJsonHeaders()
    : {};
}

/** 收藏/取消收藏，成功后即时同步卡片状态（不重新拉全量，避免闪烁） */
async function toggleFavorite(item: RecruitmentItem): Promise<void> {
  if (!isLoggedIn.value) {
    router.push({ path: '/login' });
    return;
  }
  try {
    const res = await fetch('/api/collection/favorite', {
      method: 'POST',
      headers: authHeaders(),
      body: JSON.stringify({ type: 'recruitment', id: item.id }),
    });
    if (!res.ok) throw new Error('操作失败');
    const data = await res.json();
    item.is_favorited = !!data.favorited;
  } catch (e) {
    console.warn('[JobList] 收藏操作失败', e);
  }
}

const regions = computed(() =>
  Array.from(new Set(items.value.map((item) => item.region).filter(Boolean)))
);
const filteredItems = computed(() => {
  const term = keyword.value.trim().toLowerCase();
  return items.value.filter((item) => {
    if (region.value && item.region !== region.value) return false;
    if (!term) return true;
    return [item.title, item.source_name, item.organization, item.content]
      .filter(Boolean)
      .some((value) => String(value).toLowerCase().includes(term));
  });
});

async function load(): Promise<void> {
  const a = auth();
  isLoggedIn.value = !!(a && a.isLoggedIn && a.isLoggedIn());
  loading.value = true;
  error.value = '';
  try {
    const result = await fetchRecruitmentList({
      category: category.value || undefined,
      limit: 50
    });
    items.value = Object.values(result.items || {}).flat();
  } catch (e) {
    error.value = e instanceof Error ? e.message : '招考信息加载失败';
  } finally {
    loading.value = false;
  }
}

function goBack(): void {
  router.push(
    route.path.startsWith('/mobile')
      ? '/mobile/home'
      : route.path.startsWith('/tablet')
        ? '/tablet/home'
        : '/home'
  );
}

onMounted(load);
</script>

<style scoped>
.job-list-page {
  box-sizing: border-box;
  width: 100%;
  min-width: 0;
  max-width: 1000px;
  overflow-x: hidden;
  min-height: 100vh;
  margin: 0 auto;
  padding: 30px 24px 70px;
  background: #f5f7fa;
  color: #1f2d3d;
}
.job-hero {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  padding: 22px 24px;
  border-radius: 18px;
  background: linear-gradient(135deg, #1a365d 0%, #2a5298 100%);
  box-shadow: 0 10px 28px rgba(16, 42, 71, 0.14);
}
.job-hero .back-btn {
  width: 34px;
  height: 34px;
  flex: 0 0 auto;
  border: 1px solid rgba(255, 255, 255, 0.22);
  border-radius: 50%;
  background: rgba(255, 255, 255, 0.12);
  color: #fff;
  font-size: 19px;
  cursor: pointer;
}
.job-hero__main { flex: 1; min-width: 0; }
.job-hero h1 { margin: 5px 0 3px; color: #fff; font-size: 27px; }
.job-hero p { margin: 0; color: rgba(255, 255, 255, 0.78); font-size: 13px; }
.job-hero .ds-eyebrow { color: rgba(255, 255, 255, 0.8); }
.job-count { padding-top: 7px; color: rgba(255, 255, 255, 0.8); font-size: 12px; white-space: nowrap; }
.job-tools { display: grid; gap: 10px; margin-top: 16px; padding: 12px; }
.search-field {
  display: flex;
  align-items: center;
  gap: 8px;
  height: 38px;
  padding: 0 11px;
  border: 1px solid #e5ebf3;
  border-radius: 9px;
  background: #fbfcff;
  color: #8492a6;
}
.search-field input { width: 100%; border: 0; outline: 0; background: transparent; font-size: 13px; color: #1f2d3d; }
.region-chips { display: flex; flex-wrap: wrap; gap: 6px; }
.region-chips button {
  padding: 5px 10px;
  border: 1px solid #e5ebf3;
  border-radius: 999px;
  background: #fff;
  color: #68778c;
  font-size: 12px;
  cursor: pointer;
}
.region-chips button.active { border-color: #1a365d; background: #1a365d; color: #fff; }
.job-list { display: grid; gap: 10px; margin-top: 16px; }
.job-card {
  min-width: 0;
  overflow: hidden;
  padding: 16px 18px;
  border: 1px solid #e5ebf3;
  border-left: 4px solid #c41e3a;
  border-radius: 12px;
  background: #fff;
  box-shadow: 0 4px 14px rgba(16, 42, 71, 0.05);
  cursor: pointer;
}
.job-card:hover { box-shadow: 0 8px 22px rgba(16, 42, 71, 0.1); }
.job-card__top { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; min-width: 0; }
.job-card__top > div:first-child { min-width: 0; flex: 1; }
.job-card__actions { display: flex; align-items: center; gap: 8px; flex: 0 0 auto; }
.fav-btn {
  width: 30px;
  height: 30px;
  padding: 0;
  border: 1px solid #e5ebf3;
  border-radius: 8px;
  background: #fff;
  color: #94a3b8;
  font-size: 20px;
  line-height: 1;
  cursor: pointer;
  transition: color 0.18s, border-color 0.18s, background 0.18s;
}
.fav-btn:hover { color: #eab308; border-color: #eab308; }
.fav-btn.active { color: #eab308; border-color: #fde68a; background: #fffbeb; }
.job-card h2 { margin: 0; color: #1a2b5f; font-size: 15px; line-height: 1.5; font-weight: 700; overflow-wrap: anywhere; word-break: break-word; }
.job-meta { display: flex; flex-wrap: wrap; gap: 8px; margin: 5px 0 0; color: #8492a6; font-size: 11px; }
.status-badge { flex: 0 0 auto; padding: 3px 8px; border-radius: 999px; font-size: 11px; white-space: nowrap; }
.job-tags { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 9px; }
.job-tags span { padding: 2px 7px; border-radius: 999px; background: #eef3fb; color: #53657a; font-size: 11px; white-space: normal; overflow-wrap: anywhere; }
.job-summary {
  display: -webkit-box;
  width: 100%;
  min-width: 0;
  margin: 9px 0 0;
  overflow: hidden;
  /* 来源正文常含 &nbsp;/全角空格，单靠 line-clamp 不会断行，必须显式允许任意处折行 */
  white-space: normal;
  word-break: break-all;
  overflow-wrap: anywhere;
  color: #68778c;
  font-size: 12px;
  line-height: 1.65;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
}
.job-detail { margin-top: 12px; padding-top: 12px; border-top: 1px solid #edf1f6; }
.job-detail__content {
  margin: 0;
  color: #3f4d48;
  font-size: 13px;
  line-height: 1.8;
  white-space: pre-wrap;
  word-break: break-all;
  overflow-wrap: anywhere;
}
.job-detail :deep(a),
.job-detail :deep(p),
.job-detail :deep(div) { max-width: 100%; overflow-wrap: anywhere; }
.source-link { display: inline-block; margin-top: 12px; color: #1a365d; font-size: 12px; text-decoration: none; }
.source-warning { margin: 12px 0 0; padding: 9px 10px; border-radius: 7px; background: #fff7e8; color: #9a6226; font-size: 12px; line-height: 1.6; }
.state { padding: 55px 16px; color: #8492a6; text-align: center; font-size: 13px; }
.state.error { color: #a33b2d; }
.state button { margin-top: 10px; padding: 6px 13px; border: 1px solid #d9d3c8; border-radius: 8px; background: #fff; color: #2f5d50; cursor: pointer; }
@media (max-width: 900px) {
  .job-list-page { padding: 20px 16px 60px; }
  .job-card { padding: 14px 15px; }
  .job-card__top { gap: 8px; }
}
@media (max-width: 640px) {
  .job-list-page { padding: 16px 12px 52px; }
  .job-hero { padding: 16px; }
  .job-hero h1 { font-size: 22px; }
  .job-hero p { font-size: 12px; }
  .job-card { padding: 14px; }
  .job-card__top { display: block; }
  .status-badge { display: inline-block; margin-top: 7px; }
}
</style>
