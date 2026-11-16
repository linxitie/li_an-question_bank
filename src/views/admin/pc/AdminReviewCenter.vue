<template>
  <div class="review-center">
    <header class="review-head">
      <div>
        <p class="eyebrow">内容运营</p>
        <h1>审核中心</h1>
        <p class="subtitle">集中查看新闻、金句、招考待审内容。</p>
      </div>
    </header>

    <div v-if="error" class="state error">{{ error }}</div>
    <div v-else class="cards">
      <div class="review-card">
        <span class="review-card__label">今日新增待审核</span>
        <strong>{{ counts.today_new }}</strong>
      </div>
      <div class="review-card">
        <span class="review-card__label">当前待审核总数</span>
        <strong>{{ counts.total }}</strong>
      </div>
      <div class="review-card">
        <span class="review-card__label">新闻 / 金句 / 招考</span>
        <strong>{{ counts.news }} / {{ counts.quotes }} / {{ counts.jobs }}</strong>
      </div>
    </div>

    <div class="review-links">
      <router-link to="/admin/quotes" class="review-link">
        <span>金句审核</span>
        <small>进入现有金句审核页</small>
      </router-link>
      <button class="review-link" type="button" disabled>
        <span>新闻审核</span>
        <small>审核列表将在下一步接入</small>
      </button>
      <button class="review-link" type="button" disabled>
        <span>招考审核</span>
        <small>审核列表将在下一步接入</small>
      </button>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue';

interface Counts {
  news: number;
  quotes: number;
  jobs: number;
  total: number;
  today_new: number;
}

const counts = reactive<Counts>({ news: 0, quotes: 0, jobs: 0, total: 0, today_new: 0 });
const error = ref('');

onMounted(async () => {
  try {
    const auth = (window as any).__VTJ_AUTH__;
    if (!auth) return;
    const response = await auth.apiFetch('/api/admin/review/pending-count');
    if (!response.ok) throw new Error(`加载待审数量失败（${response.status}）`);
    Object.assign(counts, await response.json());
  } catch (e) {
    error.value = e instanceof Error ? e.message : '加载待审数量失败';
  }
});
</script>

<style scoped>
.review-center { max-width: 1100px; margin: 0 auto; }
.review-head { display: flex; justify-content: space-between; align-items: flex-end; gap: 16px; margin-bottom: 20px; }
.eyebrow { margin: 0 0 4px; color: #2f5d50; font-size: 12px; letter-spacing: .16em; }
h1 { margin: 0; color: #1a3c6d; font-size: 26px; }
.subtitle { margin: 6px 0 0; color: #7a8593; font-size: 13px; }
.cards { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 14px; }
.review-card { padding: 18px; border-radius: 14px; background: #fff; border: 1px solid #e7ebe9; box-shadow: 0 6px 18px rgba(31, 43, 44, .05); }
.review-card__label { display: block; color: #7a8593; font-size: 12px; margin-bottom: 8px; }
.review-card strong { color: #1a3c6d; font-size: 26px; }
.review-links { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 14px; margin-top: 18px; }
.review-link { display: flex; flex-direction: column; gap: 5px; padding: 16px; border: 1px solid #e7ebe9; border-radius: 12px; background: #fff; color: #1a3c6d; text-align: left; text-decoration: none; }
.review-link small { color: #7a8593; }
.review-link:disabled { opacity: .65; cursor: not-allowed; }
.state { padding: 20px; border-radius: 10px; background: #fff; color: #7a8593; }
.state.error { color: #c41e3a; background: #fff5f6; }
@media (max-width: 800px) { .cards, .review-links { grid-template-columns: 1fr; } }
</style>
