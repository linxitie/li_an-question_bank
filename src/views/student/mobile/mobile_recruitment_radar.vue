<template>
  <div class="mobile-radar-page">
    <header class="topbar">
      <button class="back-btn" type="button" @click="goBack" aria-label="返回">
        ←
      </button>
      <h1>招考雷达</h1>
      <button class="filter-btn" type="button" @click="filterOpen = true">
        筛选
      </button>
    </header>

    <form class="search-row" @submit.prevent="search">
      <input
        v-model="keyword"
        type="search"
        placeholder="搜索岗位、单位、专业"
        aria-label="搜索岗位" />
      <button type="submit">搜索</button>
    </form>

    <EligibilityCard class="radar-elig-card" @saved="onEligibilitySaved" />

    <div class="result-meta">
      <span
        v-if="filters.province || filters.education || filters.major"
        class="active-filter">
        已筛选
        <button type="button" @click="resetFilters">重置</button>
      </span>
    </div>

    <div class="view-tabs">
      <button
        type="button"
        :class="{ active: activeView === 'open' }"
        @click="switchView('open')">
        可报名
      </button>
      <button
        type="button"
        :class="{ active: activeView === 'pending' }"
        @click="switchView('pending')">
        待核实
      </button>
      <button
        type="button"
        :class="{ active: activeView === 'expired' }"
        @click="switchView('expired')">
        已截止
      </button>
    </div>

    <div v-if="error" class="state error">{{ error }}</div>
    <div v-else-if="loading" class="state">岗位加载中...</div>
    <div v-else-if="!items.length" class="state">
      {{
        activeView === 'pending'
          ? '暂无待核实岗位'
          : activeView === 'expired'
            ? '暂无已截止岗位'
            : '暂无可报名岗位'
      }}
    </div>

    <main v-else class="job-list">
      <article
        v-for="item in items"
        :key="item.post_id"
        class="job-card"
        @click="openDetail(item)">
        <div class="job-card__top">
          <span
            class="condition-badge"
            :class="{ warning: !item.education_req }">
            {{ item.education_req || '学历未注明' }}
          </span>
          <span class="plan-count"
            >招 {{ item.plan_count || '未注明' }} 人</span
          >
        </div>
        <h2>{{ item.job_name }}</h2>
        <p class="employer">{{ item.employer }}</p>
        <p class="region">{{ item.province }}{{ item.city }}</p>
        <div v-if="item.match_level" class="match-summary">
          <span class="match-badge" :class="`match-badge--${item.match_level}`">
            {{ item.match_score }} 分
          </span>
          <span
            v-for="reason in item.match_reasons?.filter((row) => row.result !== 'pass') || []"
            :key="reason.field"
            class="match-reason"
            :class="`match-reason--${reason.result}`">
            {{ reason.label }}：{{ reason.message }}
          </span>
        </div>
        <div class="chips">
          <span>专业：{{ item.major_req || '未注明' }}</span>
          <span>政治面貌：{{ item.political_req || '未注明' }}</span>
        </div>
        <p v-if="item.deadline_status === 'unverified'" class="deadline pending">
          报名截止：待核实
        </p>
        <p v-else-if="item.deadline_status === 'expired'" class="deadline expired">
          已截止：{{ item.registration_end }}
        </p>
        <p v-else-if="item.registration_end" class="deadline">
          报名截止：{{ item.registration_end }}
        </p>
        <p class="announcement">
          公告：{{ item.announcement_title || '未关联公告' }}
        </p>
      </article>
    </main>

    <div v-if="total > pageSize" class="pager">
      <button type="button" :disabled="page <= 1" @click="changePage(-1)">
        上一页
      </button>
      <span>{{ page }} / {{ Math.ceil(total / pageSize) }}</span>
      <button
        type="button"
        :disabled="page >= Math.ceil(total / pageSize)"
        @click="changePage(1)">
        下一页
      </button>
    </div>

    <MobileTabBar active="recruitment" />

    <div v-if="filterOpen" class="mask" @click.self="filterOpen = false">
      <aside class="filter-drawer">
        <h2>筛选岗位</h2>
        <label
          >地区
          <select v-model="filters.province">
            <option value="">全部地区</option>
            <option v-for="p in provinces" :key="p" :value="p">{{ p }}</option>
          </select>
        </label>
        <label
          >学历
          <select v-model="filters.education">
            <option value="">全部学历</option>
            <option value="大专">大专</option>
            <option value="本科">本科</option>
            <option value="硕士">硕士</option>
            <option value="博士">博士</option>
          </select>
        </label>
        <label
          >专业关键词
          <input v-model="filters.major" placeholder="例如：法学" />
        </label>
        <div class="drawer-actions">
          <button type="button" @click="resetFilters">重置</button>
          <button type="button" class="primary" @click="applyFilters">
            应用筛选
          </button>
        </div>
      </aside>
    </div>

    <div v-if="detail" class="mask" @click.self="detail = null">
      <section class="detail-modal">
        <button class="close-btn" type="button" @click="detail = null">
          ×
        </button>
        <h2>{{ detail.job_name }}</h2>
        <p class="employer">{{ detail.employer }}</p>
        <dl class="facts">
          <div>
            <dt>地区</dt>
            <dd>{{ detail.province }}{{ detail.city }}</dd>
          </div>
          <div>
            <dt>学历</dt>
            <dd>{{ detail.education_req || '未注明' }}</dd>
          </div>
          <div>
            <dt>专业</dt>
            <dd>{{ detail.major_req || '未注明' }}</dd>
          </div>
          <div>
            <dt>政治面貌</dt>
            <dd>{{ detail.political_req || '未注明' }}</dd>
          </div>
          <div>
            <dt>招录人数</dt>
            <dd>{{ detail.plan_count || '未注明' }}</dd>
          </div>
          <div>
            <dt>报名截止</dt>
            <dd>
              {{
                detail.deadline_status === 'unverified'
                  ? '待核实（公告未写明）'
                  : detail.deadline_status === 'expired'
                    ? `已截止 · ${detail.registration_end}`
                    : detail.registration_end || '未注明'
              }}
            </dd>
          </div>
        </dl>
        <div v-if="detail.match_level" class="detail-match">
          <div class="detail-match__head">
            <strong>资格匹配诊断</strong>
            <span class="match-badge" :class="`match-badge--${detail.match_level}`">
              {{ detail.match_score }} 分
            </span>
          </div>
          <div
            v-for="reason in detail.match_reasons || []"
            :key="reason.field"
            class="detail-match__row"
            :class="`detail-match__row--${reason.result}`">
            <span class="detail-match__label">{{ reason.label }}</span>
            <span>{{ reason.message }}</span>
          </div>
          <p class="detail-match__note">{{ detail.match?.disclaimer }}</p>
        </div>
        <h3>对应公告</h3>
        <p class="announcement">
          {{ detail.announcement_title || '未关联公告' }}
        </p>
        <a
          v-if="detail.official_url"
          :href="detail.official_url"
          target="_blank"
          rel="noopener">
          查看公告原文
        </a>
        <span v-else class="unavailable">原文链接暂不可用</span>
      </section>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue';
import { useRouter } from 'vue-router';
import MobileTabBar from '@/components/mobile/MobileTabBar.vue';
import { apiClient } from '@/services/api/client';
import EligibilityCard from '@/components/recruitment/EligibilityCard.vue';

interface MatchReason {
  field: string;
  label: string;
  result: 'pass' | 'risk' | 'fail';
  required: string;
  actual: string;
  message: string;
}

interface JobMatch {
  level: 'green' | 'yellow' | 'red';
  score: number;
  reasons: MatchReason[];
  disclaimer: string;
}

interface JobItem {
  post_id: number;
  job_name: string;
  employer: string;
  province: string;
  city: string;
  education_req: string;
  major_req: string;
  political_req: string;
  plan_count: number;
  registration_end: string;
  deadline_status?: 'open' | 'unverified' | 'expired';
  official_url: string;
  announcement_title: string;
  match?: JobMatch | null;
  match_score?: number | null;
  match_level?: string | null;
  match_reasons?: MatchReason[];
}

const router = useRouter();
const items = ref<JobItem[]>([]);
const total = ref(0);
const pendingTotal = ref(0);
const expiredTotal = ref(0);
const activeView = ref<'open' | 'pending' | 'expired'>('open');
const page = ref(1);
const pageSize = 20;
const loading = ref(false);
const error = ref('');
const filterOpen = ref(false);
const detail = ref<JobItem | null>(null);
const keyword = ref('');
const filters = reactive({ province: '', education: '', major: '' });
const provinces = [
  '北京',
  '天津',
  '河北',
  '山西',
  '内蒙古',
  '辽宁',
  '吉林',
  '黑龙江',
  '上海',
  '江苏',
  '浙江',
  '安徽',
  '福建',
  '江西',
  '山东',
  '河南',
  '湖北',
  '湖南',
  '广东',
  '广西',
  '海南',
  '重庆',
  '四川',
  '贵州',
  '云南',
  '西藏',
  '陕西',
  '甘肃',
  '青海',
  '宁夏',
  '新疆'
];

function goBack(): void {
  router.push('/mobile/home');
}

function requestParams(targetPage: number) {
  return {
    keyword: keyword.value.trim() || undefined,
    province: filters.province || undefined,
    education: filters.education || undefined,
    major: filters.major || undefined,
    page: targetPage,
    page_size: pageSize
  };
}

async function loadViewCount(view: 'pending' | 'expired'): Promise<number> {
  try {
    const response = await apiClient.request<any>({
      url: `/api/recruitment/radar/${view}`,
      method: 'GET',
      baseURL: '',
      params: { ...requestParams(1), page_size: 1 }
    });
    return response.data.total || 0;
  } catch {
    return 0;
  }
}

async function loadCounts(): Promise<void> {
  const [pending, expired] = await Promise.all([
    loadViewCount('pending'),
    loadViewCount('expired')
  ]);
  pendingTotal.value = pending;
  expiredTotal.value = expired;
}

function switchView(view: 'open' | 'pending' | 'expired'): void {
  if (activeView.value === view) return;
  activeView.value = view;
  page.value = 1;
  void load();
}

async function load(): Promise<void> {
  loading.value = true;
  error.value = '';
  try {
    const response = await apiClient.request<any>({
      url:
        activeView.value === 'open'
          ? '/api/recruitment/radar'
          : `/api/recruitment/radar/${activeView.value}`,
      method: 'GET',
      baseURL: '',
      params: requestParams(page.value)
    });
    items.value = response.data.items || [];
    total.value = response.data.total || 0;
    void loadCounts();
  } catch (e) {
    error.value = e instanceof Error ? e.message : '岗位加载失败';
  } finally {
    loading.value = false;
  }
}

function search(): void {
  page.value = 1;
  void load();
}

function applyFilters(): void {
  filterOpen.value = false;
  page.value = 1;
  void load();
}

function resetFilters(): void {
  filters.province = '';
  filters.education = '';
  filters.major = '';
  filterOpen.value = false;
  page.value = 1;
  void load();
}

function changePage(delta: number): void {
  page.value = Math.max(1, page.value + delta);
  void load();
}

function onEligibilitySaved(): void {
  void load();
}

function openDetail(item: JobItem): void {
  detail.value = item;
}

onMounted(() => {
  void load();
});
</script>

<style scoped>
.mobile-radar-page {
  min-height: 100vh;
  padding-bottom: 76px;
  background: #f5f7fa;
}
.radar-elig-card {
  display: block;
  margin: 10px 12px 0;
}
.topbar {
  position: sticky;
  top: 0;
  z-index: 5;
  display: flex;
  align-items: center;
  gap: 8px;
  height: 48px;
  padding: 0 12px;
  background: #fff;
  border-bottom: 1px solid #e8eaf0;
}
.topbar h1 {
  flex: 1;
  margin: 0;
  color: #1a2b5f;
  font-size: 17px;
  text-align: center;
}
.back-btn,
.filter-btn {
  border: 0;
  background: transparent;
  color: #1a2b5f;
  font-size: 14px;
  cursor: pointer;
}
.back-btn {
  font-size: 22px;
  padding: 4px 8px;
}
.search-row {
  display: flex;
  gap: 8px;
  padding: 10px 12px 0;
}
.search-row input {
  flex: 1;
  min-width: 0;
  padding: 9px 10px;
  border: 1px solid #e8eaf0;
  border-radius: 8px;
  background: #fff;
  font-size: 13px;
}
.search-row button,
.pager button {
  border: 1px solid #1a2b5f;
  border-radius: 8px;
  background: #1a2b5f;
  color: #fff;
  padding: 0 12px;
  font-size: 12px;
  cursor: pointer;
}
.result-meta {
  display: flex;
  justify-content: space-between;
  padding: 10px 12px;
  color: #8a8faa;
  font-size: 12px;
}
.active-filter button {
  border: 0;
  background: transparent;
  color: #1a2b5f;
  cursor: pointer;
}
.view-tabs {
  display: flex;
  gap: 8px;
  padding: 0 12px 10px;
}
.view-tabs button {
  flex: 1;
  border: 1px solid #e8eaf0;
  border-radius: 18px;
  padding: 7px 10px;
  background: #fff;
  color: #5a6488;
  font-size: 12px;
}
.view-tabs button.active {
  border-color: #1a2b5f;
  background: #1a2b5f;
  color: #fff;
}
.deadline.pending {
  color: #d48806;
  font-weight: 600;
}
.deadline.expired {
  color: #8a8faa;
  font-weight: 600;
}
.job-list {
  display: grid;
  gap: 10px;
  padding: 0 12px 12px;
}
.job-card {
  padding: 14px;
  border-radius: 12px;
  background: #fff;
  box-shadow: 0 2px 12px rgba(26, 43, 95, 0.04);
  cursor: pointer;
  transition: all 0.3s;
}
.job-card:hover {
  box-shadow: 0 8px 22px rgba(26, 43, 95, 0.09);
}
.job-card__top {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  align-items: center;
}
.condition-badge {
  padding: 3px 8px;
  border-radius: 999px;
  background: #eef1fb;
  color: #1a2b5f;
  font-size: 11px;
}
.condition-badge.warning {
  background: #fff7e6;
  color: #d48806;
}
.plan-count {
  color: #8a8faa;
  font-size: 11px;
}
.job-card h2 {
  margin: 9px 0 4px;
  color: #1a2b5f;
  font-size: 17px;
  line-height: 1.4;
}
.employer {
  margin: 0;
  color: #5a6488;
  font-size: 12px;
}
.region {
  margin: 5px 0 0;
  color: #8a8faa;
  font-size: 12px;
}
.chips {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
  margin-top: 9px;
}
.chips span {
  padding: 3px 7px;
  border-radius: 6px;
  background: #f0f4f8;
  color: #5a6488;
  font-size: 11px;
}
.deadline {
  margin: 9px 0 0;
  color: #d48806;
  font-size: 12px;
}
.announcement {
  margin: 9px 0 0;
  color: #8a8faa;
  font-size: 11px;
  line-height: 1.5;
}
.pager {
  display: flex;
  justify-content: center;
  gap: 12px;
  align-items: center;
  margin: 8px 0 16px;
  color: #8a8faa;
  font-size: 12px;
}
.pager button {
  padding: 6px 10px;
}
.pager button:disabled {
  opacity: 0.4;
  cursor: default;
}
.state {
  padding: 50px 20px;
  text-align: center;
  color: #8a8faa;
  font-size: 13px;
}
.state.error {
  color: #e8384f;
}
.mask {
  position: fixed;
  inset: 0;
  z-index: 30;
  background: rgba(15, 23, 42, 0.55);
  display: flex;
  justify-content: center;
  align-items: flex-end;
}
.filter-drawer {
  width: 100%;
  max-height: 80vh;
  overflow: auto;
  padding: 20px 16px 28px;
  border-radius: 18px 18px 0 0;
  background: #fff;
}
.filter-drawer h2,
.detail-modal h2 {
  margin: 0 0 14px;
  color: #1a2b5f;
}
.filter-drawer label {
  display: block;
  margin: 12px 0;
  color: #5a6488;
  font-size: 12px;
}
.filter-drawer select,
.filter-drawer input {
  display: block;
  width: 100%;
  box-sizing: border-box;
  margin-top: 6px;
  padding: 9px;
  border: 1px solid #e8eaf0;
  border-radius: 8px;
  background: #fff;
}
.drawer-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 18px;
}
.drawer-actions button {
  padding: 8px 12px;
  border: 1px solid #e8eaf0;
  border-radius: 8px;
  background: #fff;
  cursor: pointer;
}
.drawer-actions .primary {
  border-color: #1a2b5f;
  background: #1a2b5f;
  color: #fff;
}
.detail-modal {
  width: 100%;
  max-height: 88vh;
  overflow: auto;
  padding: 22px 16px 28px;
  border-radius: 18px 18px 0 0;
  background: #fff;
  position: relative;
}
.close-btn {
  position: absolute;
  top: 8px;
  right: 14px;
  border: 0;
  background: transparent;
  color: #8a8faa;
  font-size: 24px;
  cursor: pointer;
}
.facts {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px;
  margin: 16px 0;
}
.facts div {
  padding: 8px;
  border-radius: 8px;
  background: #f8f9fc;
}
.facts dt {
  color: #8a8faa;
  font-size: 11px;
}
.facts dd {
  margin: 4px 0 0;
  color: #1a2b5f;
  font-size: 12px;
}
.detail-modal h3 {
  margin: 16px 0 6px;
  color: #1a2b5f;
  font-size: 13px;
}
.unavailable {
  color: #8a8faa;
  font-size: 11px;
}
@media (min-width: 720px) {
  .mobile-radar-page {
    max-width: 760px;
    margin: 0 auto;
  }
}

.match-summary {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 5px;
  margin-top: 8px;
}

.match-badge {
  display: inline-block;
  padding: 2px 7px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 700;
  line-height: 1.5;
}

.match-badge--green {
  background: #ecfdf5;
  color: #10b981;
}

.match-badge--yellow {
  background: #fff7e6;
  color: #d48806;
}

.match-badge--red {
  background: #fef0f0;
  color: #e8384f;
}

.match-reason {
  flex-basis: 100%;
  color: #d48806;
  font-size: 11px;
  line-height: 1.5;
}

.match-reason--fail {
  color: #e8384f;
}

.detail-match {
  margin: 14px 0;
  padding: 12px;
  border: 1px solid #e8eaf0;
  border-radius: 10px;
  background: #f8f9fc;
}

.detail-match__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 7px;
  color: #1a2b5f;
  font-size: 12px;
}

.detail-match__row {
  display: grid;
  grid-template-columns: 58px minmax(0, 1fr);
  gap: 7px;
  padding: 5px 0;
  border-top: 1px solid #f0f2f5;
  color: #5a6488;
  font-size: 11px;
  line-height: 1.6;
}

.detail-match__row--fail {
  color: #e8384f;
}

.detail-match__label {
  color: #1a2b5f;
  font-weight: 700;
}

.detail-match__note {
  margin: 7px 0 0;
  color: #8a8faa;
  font-size: 10px;
  line-height: 1.5;
}
</style>
