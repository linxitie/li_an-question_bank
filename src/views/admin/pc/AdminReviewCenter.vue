<template>
  <div class="review-center">
    <el-breadcrumb separator="/" class="breadcrumb">
      <el-breadcrumb-item :to="{ path: '/admin/dashboard' }">系统总览</el-breadcrumb-item>
      <el-breadcrumb-item>审核中心</el-breadcrumb-item>
    </el-breadcrumb>

    <header class="review-head">
      <div>
        <p class="eyebrow">CONTENT OPERATIONS</p>
        <h1>审核中心</h1>
        <p class="subtitle">聚合金句、招考待审内容，支持批量审核与 AI 评分筛选。</p>
      </div>
      <div class="head-actions">
        <el-button :loading="loading" @click="loadAll">刷新</el-button>
      </div>
    </header>

    <PendingReviewBanner
      :today-count="stats.today_new"
      :total-count="stats.pending_ratio.total"
      @review="scrollToQueue"
    />

    <el-alert
      v-if="error"
      :title="error"
      type="error"
      show-icon
      :closable="false"
      class="error-alert"
    />

    <!-- 招考来源人工补录提醒：国考（反爬红线不自动采集）与 PDF 职位表解析失败省份需人工上传 -->
    <el-alert
      v-if="showManualUploadHint"
      type="warning"
      show-icon
      closable
      @close="showManualUploadHint = false"
      class="manual-upload-alert"
    >
      <template #title>
        <span>招考公告需人工补录</span>
      </template>
      <div class="manual-upload-body">
        <p>以下来源无法自动采集，请用官方 Excel 职位表走人工导入后返回本页审核：</p>
        <ul>
          <li><strong>国家公务员考试</strong>：站点有 JS 反爬，按合规红线不自动绕过，需人工下载职位表。</li>
          <li><strong>PDF 职位表省份</strong>：公告附件为 PDF 且自动解析失败的，需人工转成 Excel 后导入。</li>
          <li><strong>探测零命中来源</strong>：见 <code>docs/ops/警考雷达_逐省校准台账_v1.md</code> 标注 ⚠️/❌ 的省份。</li>
        </ul>
        <p class="manual-upload-cmd">
          导入命令：<code>python -m scripts.recruitment.import_job_excel --xlsx &lt;官方职位表.xlsx&gt; --apply</code>
          （在 <code>backend/</code> 目录执行；先不带 <code>--apply</code> 可 dry-run 预览）
        </p>
      </div>
    </el-alert>

    <section class="metric-grid">
      <el-card class="metric-card metric-card--blue" shadow="hover">
        <div class="metric-icon">＋</div>
        <div>
          <p>今日新增待审</p>
          <el-statistic :value="stats.today_new" />
        </div>
      </el-card>
      <el-card class="metric-card metric-card--orange" shadow="hover">
        <div class="metric-icon">!</div>
        <div>
          <p>当前待审总数</p>
          <el-statistic :value="stats.pending_ratio.total" />
        </div>
      </el-card>
      <el-card class="metric-card metric-card--green" shadow="hover">
        <div class="metric-icon">✓</div>
        <div>
          <p>今日已审核</p>
          <el-statistic :value="stats.performance.reviewed_today" />
        </div>
      </el-card>
      <el-card class="metric-card metric-card--purple" shadow="hover">
        <div class="metric-icon">⌛</div>
        <div>
          <p>预计剩余处理</p>
          <el-statistic :value="stats.performance.estimated_minutes" suffix=" 分钟" />
        </div>
      </el-card>
    </section>

    <section class="charts-grid">
      <el-card shadow="never" class="chart-card">
        <template #header>
          <div class="card-head">
            <span>近 7 天新增与审核趋势</span>
            <el-tag size="small" effect="plain">按天统计</el-tag>
          </div>
        </template>
        <div ref="trendEl" class="chart chart--line"></div>
      </el-card>
      <el-card shadow="never" class="chart-card">
        <template #header>
          <div class="card-head">
            <span>待审分类占比</span>
            <el-tag size="small" effect="plain">新闻 / 金句 / 招考</el-tag>
          </div>
        </template>
        <div ref="ratioEl" class="chart chart--ratio"></div>
      </el-card>
    </section>

    <section class="workspace">
      <div ref="queueEl" class="review-list-panel">
        <el-tabs v-model="activeType" class="type-tabs" @tab-change="onTabChange">
          <el-tab-pane :label="`金句 (${stats.pending_ratio.quotes})`" name="quote" />
          <el-tab-pane :label="`招考 (${stats.pending_ratio.jobs})`" name="job" />
        </el-tabs>
        <el-card shadow="never">
          <template #header>
            <div class="list-head">
              <div>
                <strong>待审核队列</strong>
                <span class="list-count">{{ items.length }} 条</span>
              </div>
              <div class="filter-row">
                <el-select v-if="activeType !== 'job'" v-model="minScore" size="small" style="width: 170px" @change="loadItems">
                  <el-option label="全部 AI 评分" :value="0" />
                  <el-option label="AI 评分 ≥ 70" :value="70" />
                  <el-option label="AI 评分 ≥ 85" :value="85" />
                </el-select>
                <span class="shortcut-hint">A 通过 · R 拒绝</span>
              </div>
            </div>
          </template>

          <div class="batch-bar">
            <el-checkbox
              :model-value="allSelected"
              :indeterminate="selected.length > 0 && !allSelected"
              @change="toggleAll"
            >
              全选当前页
            </el-checkbox>
            <span class="selected-count">已选 {{ selected.length }} 条</span>
            <el-button size="small" type="success" :disabled="!selected.length" @click="batchReview('approve')">
              批量通过
            </el-button>
            <el-button size="small" type="danger" :disabled="!selected.length" @click="batchReview('reject')">
              批量拒绝
            </el-button>
          </div>

          <div v-if="loading" class="empty-state">正在加载待审内容...</div>
          <div v-else-if="!items.length" class="empty-state">
            暂无待审内容
          </div>
          <div v-else class="review-list">
            <article
              v-for="item in items"
              :key="itemKey(item)"
              class="review-item"
              :class="{ 'review-item--active': activeKey === itemKey(item) }"
              @click="openDetail(item)"
            >
              <el-checkbox
                :model-value="selected.includes(itemKey(item))"
                class="item-check"
                @click.stop
                @change="toggleSelected(item)"
              />
              <div class="item-type" :class="`item-type--${item.type}`">{{ typeLabel(item.type) }}</div>
              <div class="item-main">
                <div class="item-title-row">
                  <h3>{{ item.title }}</h3>
                  <el-tag v-if="item.type === 'job'" size="small" type="info">
                    {{ item.category || '招考' }}
                  </el-tag>
                  <el-tag v-else size="small" :type="scoreTagType(item.ai_score)">
                    {{ item.ai_score === null ? '未评分' : `AI ${item.ai_score} 分` }}
                  </el-tag>
                </div>
                <div v-if="item.type === 'quote'" class="quote-review-card">
                  <template v-if="hasClassicalEnrichment(item)">
                    <div v-if="item.translation?.trim()" class="quote-review-row">
                      <span class="quote-review-label">翻译</span>
                      <p class="quote-review-text">{{ item.translation }}</p>
                    </div>
                    <div v-if="item.explanation?.trim()" class="quote-review-row">
                      <span class="quote-review-label">释义</span>
                      <p class="quote-review-text">{{ item.explanation }}</p>
                    </div>
                  </template>
                  <div class="quote-review-row quote-review-row--tags">
                    <span class="quote-review-label">申论考点</span>
                    <div class="quote-review-points">
                      <el-tag
                        v-for="point in item.exam_points"
                        :key="point"
                        size="small"
                        type="success"
                        effect="plain">
                        {{ point }}
                      </el-tag>
                      <span v-if="!item.exam_points?.length" class="muted">暂无考点</span>
                      <el-button
                        size="small"
                        link
                        type="primary"
                        :loading="generatingPointsKeys.includes(itemKey(item))"
                        @click.stop="generatePoints(item)"
                      >{{ item.exam_points?.length ? '重新识别' : '识别考点' }}</el-button>
                    </div>
                  </div>
                </div>
                <p v-if="item.type === 'job'" class="item-summary">
                  {{ item.organization || item.source || '未知单位' }}
                  <template v-if="item.region"> · {{ item.region }}</template>
                  <template v-if="item.registration_end"> · 截止 {{ item.registration_end }}</template>
                </p>
                <p v-else-if="item.type === 'quote'" class="quote-source-line">
                  {{ item.source || '未知来源' }} · {{ formatDate(item.created_at) }}
                </p>
                <p v-else-if="item.summary_status === 'processing'" class="processing">
                  <span class="pulse-dot"></span>AI 正在火速生成摘要...
                </p>
                <p v-else-if="item.summary_status === 'failed'" class="failed">AI 摘要生成失败，可重试</p>
                <p v-else class="item-summary">{{ item.summary || '暂无摘要' }}</p>
                <div v-if="item.type !== 'quote'" class="item-meta">
                  <span>{{ item.source || '未知来源' }}</span>
                  <span>{{ formatDate(item.created_at) }}</span>
                </div>
              </div>
              <div class="item-actions">
                <el-button size="small" type="success" plain :loading="reviewingKeys.includes(itemKey(item))" @click.stop="handleReview(item, 'approve')">通过</el-button>
                <el-button size="small" type="danger" plain :loading="reviewingKeys.includes(itemKey(item))" @click.stop="handleReview(item, 'reject')">拒绝</el-button>
              </div>
            </article>
          </div>
        </el-card>
      </div>

      <el-card shadow="never" class="performance-panel">
        <template #header>
          <div class="card-head"><span>今日审核绩效</span><span class="live-dot">LIVE</span></div>
        </template>
        <el-statistic title="今日已审核" :value="stats.performance.reviewed_today" />
        <el-divider />
        <el-statistic title="剩余任务" :value="stats.performance.remaining" />
        <el-divider />
        <el-statistic
          title="预计剩余处理时间"
          :value="stats.performance.estimated_minutes"
          suffix=" 分钟"
        />
        <p class="performance-note">按每条平均 2 分钟估算，仅作排期参考。</p>
      </el-card>
    </section>

    <el-drawer v-model="detailVisible" title="审核详情" size="560px" class="review-drawer">
      <template v-if="detailItem">
        <h2 class="detail-title">{{ detailItem.title }}</h2>
        <div class="detail-meta">
          <span>{{ typeLabel(detailItem.type) }}</span>
          <span>{{ detailItem.source || '未知来源' }}</span>
          <span>{{ formatDate(detailItem.created_at) }}</span>
        </div>
        <p v-if="detailItem.url" class="detail-link">
          <a :href="detailItem.url" target="_blank" rel="noopener">打开原文链接 ↗</a>
        </p>

        <h3 class="detail-heading">{{ detailItem.type === 'job' ? '公告详情' : detailItem.type === 'quote' ? '金句加工详情' : 'AI 摘要' }}</h3>
        <template v-if="detailItem.type === 'job'">
          <div class="detail-meta job-meta">
            <span>分类：{{ detailItem.category || '未分类' }}</span>
            <span>地区：{{ detailItem.region || '不限' }}</span>
            <span>单位：{{ detailItem.organization || detailItem.source || '未填写' }}</span>
            <span>报名：{{ detailItem.registration_start || '未公布' }} 至 {{ detailItem.registration_end || '未公布' }}</span>
          </div>
          <p class="detail-summary job-content">{{ detailItem.content || '暂无公告正文' }}</p>
        </template>
        <template v-else-if="detailItem.type === 'quote'">
          <template v-if="hasClassicalEnrichment(detailItem)">
            <div v-if="detailItem?.translation?.trim()" class="detail-quote-block">
              <span class="detail-quote-label">翻译</span>
              <p>{{ detailItem.translation }}</p>
            </div>
            <div v-if="detailItem?.explanation?.trim()" class="detail-quote-block">
              <span class="detail-quote-label">释义</span>
              <p>{{ detailItem.explanation }}</p>
            </div>
          </template>
          <h3 class="detail-heading">申论考点</h3>
          <div class="detail-tags">
            <el-tag v-for="point in detailItem.exam_points" :key="point" type="success" effect="plain">
              {{ point }}
            </el-tag>
            <span v-if="!detailItem.exam_points?.length" class="muted">暂无考点</span>
            <el-button
              size="small"
              link
              type="primary"
              :loading="!!detailItem && generatingPointsKeys.includes(itemKey(detailItem))"
              @click.stop="generatePoints(detailItem)"
            >{{ detailItem.exam_points?.length ? '重新识别' : '识别考点' }}</el-button>
          </div>
        </template>
        <template v-else>
          <p v-if="detailItem.summary_status === 'processing'" class="processing">
            <span class="pulse-dot"></span>AI 正在火速生成摘要...
          </p>
          <p v-else-if="detailItem.summary_status === 'failed'" class="failed">AI 摘要生成失败，可重试</p>
          <p v-else class="detail-summary">{{ detailItem.summary || '暂无 AI 摘要' }}</p>

          <h3 class="detail-heading">申论考点</h3>
          <div class="detail-tags">
            <el-tag v-for="point in detailItem.exam_points" :key="point" type="success" effect="plain">
              {{ point }}
            </el-tag>
            <span v-if="!detailItem.exam_points?.length" class="muted">暂无考点</span>
          </div>
        </template>

        <div class="detail-actions">
          <el-button type="success" :loading="reviewingKeys.includes(itemKey(detailItem))" @click="handleDrawerReview('approve')">通过</el-button>
          <el-button type="danger" :loading="reviewingKeys.includes(itemKey(detailItem))" @click="handleDrawerReview('reject')">拒绝</el-button>
        </div>
      </template>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, reactive, ref, watch } from 'vue';
import {
  ElAlert,
  ElBreadcrumb,
  ElBreadcrumbItem,
  ElButton,
  ElCard,
  ElCheckbox,
  ElDivider,
  ElDrawer,
  ElMessage,
  ElMessageBox,
  ElOption,
  ElSelect,
  ElStatistic,
  ElTabPane,
  ElTabs,
  ElTag
} from 'element-plus';
import 'element-plus/dist/index.css';
import * as echarts from 'echarts';
import PendingReviewBanner from '@/components/admin/PendingReviewBanner.vue';

interface TrendPoint {
  date: string;
  label: string;
  added: number;
  reviewed: number;
}

interface ReviewStats {
  today_new: number;
  trend: TrendPoint[];
  pending_ratio: { news: number; quotes: number; jobs: number; total: number };
  performance: { reviewed_today: number; remaining: number; estimated_minutes: number };
}

type ReviewType = 'news' | 'quote' | 'job';

interface ReviewItem {
  type: ReviewType;
  id: number;
  title: string;
  summary: string;
  summary_status: string;
  source: string;
  url: string;
  content: string;
  translation?: string;
  explanation?: string;
  exam_points: string[];
  category?: string;
  organization?: string;
  region?: string;
  registration_start?: string;
  registration_end?: string;
  deadline?: string;
  ai_score: number | null;
  created_at: string;
}

const emptyStats = (): ReviewStats => ({
  today_new: 0,
  trend: [],
  pending_ratio: { news: 0, quotes: 0, jobs: 0, total: 0 },
  performance: { reviewed_today: 0, remaining: 0, estimated_minutes: 0 }
});

const stats = reactive<ReviewStats>(emptyStats());
const items = ref<ReviewItem[]>([]);
const loading = ref(false);
const error = ref('');
// 招考来源人工补录提醒：默认显示，管理员可关闭（本次会话内）
const showManualUploadHint = ref(true);
const minScore = ref(0);
const selected = ref<string[]>([]);
const reviewingKeys = ref<string[]>([]);
const generatingPointsKeys = ref<string[]>([]);
const activeKey = ref('');
const activeType = ref<ReviewType>('quote');
const detailVisible = ref(false);
const detailItem = ref<ReviewItem | null>(null);
const trendEl = ref<HTMLElement | null>(null);
const ratioEl = ref<HTMLElement | null>(null);
const queueEl = ref<HTMLElement | null>(null);

let trendChart: echarts.ECharts | null = null;
let ratioChart: echarts.ECharts | null = null;

const allSelected = computed(() => items.value.length > 0 && selected.value.length === items.value.length);

function itemKey(item: ReviewItem): string {
  return `${item.type}:${item.id}`;
}

function typeLabel(type: ReviewType): string {
  return { news: '新闻', quote: '金句', job: '招考' }[type];
}

/**
 * 翻译与释义仅由古籍金句导入流程（book_importer → quote_enrich_service）产出，
 * 因此存在加工内容即可识别为古诗/文言文/古文名著金句。
 * 非古文金句不渲染这两项，避免卡片出现「暂无翻译 / 暂无释义」的无效信息。
 */
function hasClassicalEnrichment(item: ReviewItem | null): boolean {
  return Boolean(item?.translation?.trim() || item?.explanation?.trim());
}

function scoreTagType(score: number | null): 'success' | 'warning' | 'info' {
  if (score === null) return 'info';
  if (score >= 85) return 'success';
  if (score >= 70) return 'warning';
  return 'info';
}

function formatDate(value: string): string {
  if (!value) return '';
  return value.replace('T', ' ').slice(0, 16);
}

function openDetail(item: ReviewItem): void {
  activeKey.value = itemKey(item);
  detailItem.value = item;
  detailVisible.value = true;
}

async function handleDrawerReview(action: 'approve' | 'reject'): Promise<void> {
  if (!detailItem.value) return;
  const ok = await handleReview(detailItem.value, action);
  if (ok) detailVisible.value = false;
}

async function api<T>(url: string, options?: RequestInit): Promise<T> {
  const auth = (window as any).__VTJ_AUTH__;
  if (!auth) throw new Error('登录状态已失效');
  const response = await auth.apiFetch(url, options);
  if (!response.ok) {
    const payload = await response.json().catch(() => null);
    throw new Error(payload?.detail || `请求失败（${response.status}）`);
  }
  return response.json();
}

async function loadStats(): Promise<void> {
  const data = await api<ReviewStats>('/api/v1/admin/review/stats');
  Object.assign(stats, data);
  Object.assign(stats.pending_ratio, data.pending_ratio || {});
  Object.assign(stats.performance, data.performance || {});
}

async function loadItems(): Promise<void> {
  const score = activeType.value === 'job' ? 0 : minScore.value;
  const data = await api<{ total: number; items: ReviewItem[] }>(
    `/api/v1/admin/review/items?type=${activeType.value}&min_ai_score=${score}&limit=30`
  );
  items.value = data.items || [];
  if (!items.value.some(item => itemKey(item) === activeKey.value)) {
    activeKey.value = items.value[0] ? itemKey(items.value[0]) : '';
  }
  selected.value = [];
}

async function onTabChange(): Promise<void> {
  activeKey.value = '';
  selected.value = [];
  await loadItems();
  await nextTick();
  renderCharts();
}

function scrollToQueue(): void {
  queueEl.value?.scrollIntoView({ behavior: 'smooth', block: 'start' });
}

async function loadAll(): Promise<void> {
  loading.value = true;
  error.value = '';
  try {
    await Promise.all([loadStats(), loadItems()]);
  } catch (e) {
    error.value = e instanceof Error ? e.message : '加载审核数据失败';
  } finally {
    loading.value = false;
    await nextTick();
    renderCharts();
  }
}

function toggleSelected(item: ReviewItem): void {
  const key = itemKey(item);
  selected.value = selected.value.includes(key)
    ? selected.value.filter(value => value !== key)
    : [...selected.value, key];
}

function toggleAll(checked: boolean | string | number): void {
  selected.value = Boolean(checked) ? items.value.map(itemKey) : [];
}

async function reviewOne(item: ReviewItem, action: 'approve' | 'reject', reason = ''): Promise<boolean> {
  const isNews = item.type === 'news';
  const isJob = item.type === 'job';
  const url = isNews
    ? `/api/admin/news/${item.id}/review`
    : isJob
      ? `/api/admin/jobs/${item.id}/review`
      : `/api/admin/quotes/${item.id}/review`;
  const body = isNews
    ? { action: action === 'approve' ? 'publish' : 'reject', reason }
    : { action: action === 'approve' ? 'approve' : 'reject', reason };
  await api(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body)
  });
  return true;
}

async function reasonForReject(): Promise<string | null> {
  try {
    const result = await ElMessageBox.prompt('请输入拒绝原因', '拒绝审核', {
      inputPlaceholder: '至少填写一条原因',
      inputValidator: value => Boolean(value?.trim()) || '拒绝原因不能为空',
      confirmButtonText: '确认拒绝',
      cancelButtonText: '取消'
    });
    return result.value.trim();
  } catch {
    return null;
  }
}

async function handleReview(item: ReviewItem, action: 'approve' | 'reject'): Promise<boolean> {
  const key = itemKey(item);
  if (reviewingKeys.value.includes(key)) return false;
  const reason = action === 'reject' ? await reasonForReject() : '';
  if (action === 'reject' && reason === null) return false;
  reviewingKeys.value = [...reviewingKeys.value, key];
  try {
    await reviewOne(item, action, reason || '');
    ElMessage.success(action === 'approve' ? '已通过' : '已拒绝');
    await loadAll();
    return true;
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '审核失败');
    // 状态可能已被其他管理员改变，刷新一次避免继续操作旧卡片。
    await loadAll();
    return false;
  } finally {
    reviewingKeys.value = reviewingKeys.value.filter(value => value !== key);
  }
}

async function generatePoints(item: ReviewItem): Promise<void> {
  const key = itemKey(item);
  if (generatingPointsKeys.value.includes(key)) return;
  generatingPointsKeys.value = [...generatingPointsKeys.value, key];
  try {
    const data = await api<{ exam_points: string[] }>(
      `/api/v1/admin/review/quotes/${item.id}/exam-points`,
      { method: 'POST' }
    );
    const points = data.exam_points || [];
    item.exam_points = points;
    if (detailItem.value && itemKey(detailItem.value) === key) {
      detailItem.value.exam_points = points;
    }
    ElMessage.success(points.length ? '考点已生成' : '未识别到考点');
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '考点识别失败');
  } finally {
    generatingPointsKeys.value = generatingPointsKeys.value.filter(value => value !== key);
  }
}

async function batchReview(action: 'approve' | 'reject'): Promise<void> {
  const targets = items.value.filter(item => selected.value.includes(itemKey(item)));
  if (!targets.length) return;
  const reason = action === 'reject' ? await reasonForReject() : '';
  if (action === 'reject' && reason === null) return;
  let ok = 0;
  let failed = 0;
  for (const item of targets) {
    try {
      if (await reviewOne(item, action, reason || '')) ok++;
      else failed++;
    } catch {
      failed++;
    }
  }
  ElMessage.success(`批量完成：成功 ${ok} 条，失败 ${failed} 条`);
  await loadAll();
}

function onKeydown(event: KeyboardEvent): void {
  const target = event.target as HTMLElement | null;
  if (target && ['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName)) return;
  const key = event.key.toLowerCase();
  if (key !== 'a' && key !== 'r') return;
  const current = items.value.find(item => itemKey(item) === activeKey.value);
  if (!current) return;
  event.preventDefault();
  void handleReview(current, key === 'a' ? 'approve' : 'reject');
}

function renderCharts(): void {
  if (!trendEl.value || !ratioEl.value) return;
  trendChart ||= echarts.init(trendEl.value);
  ratioChart ||= echarts.init(ratioEl.value);
  const data = stats;
  trendChart.setOption({
    tooltip: { trigger: 'axis' },
    legend: { data: ['新增', '已审核'], bottom: 0 },
    grid: { left: 36, right: 18, top: 24, bottom: 48 },
    xAxis: { type: 'category', data: data.trend.map(point => point.label), axisLine: { lineStyle: { color: '#dfe5e2' } } },
    yAxis: { type: 'value', splitLine: { lineStyle: { color: '#eef2f0' } } },
    series: [
      {
        name: '新增',
        type: 'line',
        smooth: true,
        symbolSize: 6,
        data: data.trend.map(point => point.added),
        lineStyle: { color: '#2f5d50', width: 2 },
        itemStyle: { color: '#2f5d50' },
        areaStyle: { color: 'rgba(47,93,80,.10)' }
      },
      {
        name: '已审核',
        type: 'line',
        smooth: true,
        symbolSize: 6,
        data: data.trend.map(point => point.reviewed),
        lineStyle: { color: '#c8763f', width: 2 },
        itemStyle: { color: '#c8763f' }
      }
    ]
  });
  ratioChart.setOption({
    tooltip: { trigger: 'item' },
    legend: { bottom: 0 },
    series: [{
      type: 'pie',
      radius: ['46%', '70%'],
      center: ['50%', '44%'],
      avoidLabelOverlap: true,
      label: { formatter: '{b}\n{d}%' },
      data: [
        { value: data.pending_ratio.news, name: '新闻', itemStyle: { color: '#2f5d50' } },
        { value: data.pending_ratio.quotes, name: '金句', itemStyle: { color: '#5b7fa3' } },
        { value: data.pending_ratio.jobs, name: '招考', itemStyle: { color: '#c8763f' } }
      ]
    }]
  });
}

function onResize(): void {
  trendChart?.resize();
  ratioChart?.resize();
}

onMounted(async () => {
  await loadAll();
  window.addEventListener('keydown', onKeydown);
  window.addEventListener('resize', onResize);
});

onUnmounted(() => {
  window.removeEventListener('keydown', onKeydown);
  window.removeEventListener('resize', onResize);
  trendChart?.dispose();
  ratioChart?.dispose();
  trendChart = null;
  ratioChart = null;
});

watch(stats, async () => {
  await nextTick();
  renderCharts();
});
</script>

<style scoped>
.review-center { max-width: 1380px; margin: 0 auto; color: #1f2b2c; }
.breadcrumb { margin-bottom: 14px; }
.review-head { display: flex; justify-content: space-between; align-items: flex-end; gap: 20px; margin-bottom: 20px; }
.eyebrow { margin: 0 0 5px; color: #2f5d50; font-size: 11px; font-weight: 700; letter-spacing: .18em; }
h1 { margin: 0; color: #163a5f; font-size: 30px; letter-spacing: -.03em; }
.subtitle { margin: 7px 0 0; color: #7a8593; font-size: 13px; }
.head-actions { display: flex; align-items: center; gap: 12px; }
.error-alert { margin-bottom: 16px; }
.manual-upload-alert { margin-bottom: 16px; }
.manual-upload-body { font-size: 12px; line-height: 1.7; }
.manual-upload-body p { margin: 4px 0; }
.manual-upload-body ul { margin: 6px 0; padding-left: 20px; }
.manual-upload-body li { margin: 2px 0; }
.manual-upload-body code { padding: 1px 5px; border-radius: 4px; background: rgba(0,0,0,.05); font-size: 11px; }
.manual-upload-cmd { margin-top: 8px !important; }
.metric-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 14px; }
.metric-card { border: 0; border-radius: 16px; overflow: hidden; background: #fff; }
.metric-card :deep(.el-card__body) { display: flex; gap: 14px; align-items: center; padding: 18px; }
.metric-card--blue { background: linear-gradient(135deg, #eef5ff, #fff); }
.metric-card--orange { background: linear-gradient(135deg, #fff5ed, #fff); }
.metric-card--green { background: linear-gradient(135deg, #eef9f2, #fff); }
.metric-card--purple { background: linear-gradient(135deg, #f5f0ff, #fff); }
.metric-icon { width: 44px; height: 44px; display: grid; place-items: center; border-radius: 13px; color: #fff; font-size: 24px; font-weight: 800; box-shadow: 0 8px 18px rgba(22, 58, 95, .18); animation: metric-float 3s ease-in-out infinite; }
.metric-card--blue .metric-icon { background: linear-gradient(135deg, #2f5d50, #6b9b8a); }
.metric-card--orange .metric-icon { background: linear-gradient(135deg, #c8763f, #e8a46f); }
.metric-card--green .metric-icon { background: linear-gradient(135deg, #2d7a56, #70b58d); }
.metric-card--purple .metric-icon { background: linear-gradient(135deg, #5d4b8c, #9a86c7); }
.metric-card p { margin: 0 0 4px; color: #7a8593; font-size: 12px; }
.metric-card :deep(.el-statistic__number) { color: #163a5f; font-size: 25px; font-weight: 800; }
.metric-card :deep(.el-statistic__suffix) { color: #7a8593; font-size: 12px; }
@keyframes metric-float { 0%,100% { transform: translateY(0); } 50% { transform: translateY(-3px); } }
.charts-grid { display: grid; grid-template-columns: minmax(0, 1.65fr) minmax(300px, 1fr); gap: 14px; margin-top: 16px; }
.chart-card { border-radius: 16px; border: 1px solid #e7ebe9; }
.card-head { display: flex; justify-content: space-between; align-items: center; color: #163a5f; font-weight: 700; }
.chart { width: 100%; height: 290px; }
.workspace { display: grid; grid-template-columns: minmax(0, 1fr) 290px; gap: 14px; margin-top: 16px; align-items: start; }
.review-list-panel :deep(.el-card), .performance-panel { border-radius: 16px; border: 1px solid #e7ebe9; }
.list-head { display: flex; justify-content: space-between; align-items: center; gap: 12px; }
.list-count { margin-left: 8px; color: #7a8593; font-size: 12px; font-weight: 400; }
.filter-row { display: flex; align-items: center; gap: 12px; }
.shortcut-hint { color: #9aa6a1; font-size: 11px; white-space: nowrap; }
.batch-bar { display: flex; align-items: center; gap: 14px; padding: 10px 12px; margin-bottom: 12px; border-radius: 10px; background: #f7faf8; }
.selected-count { color: #7a8593; font-size: 12px; margin-right: auto; }
.review-list { display: flex; flex-direction: column; gap: 10px; }
.review-item { display: flex; align-items: flex-start; gap: 10px; padding: 14px; border: 1px solid #e7ebe9; border-radius: 12px; background: #fff; cursor: pointer; transition: border-color .2s, box-shadow .2s, transform .2s; }
.review-item:hover { transform: translateY(-1px); box-shadow: 0 7px 18px rgba(31,43,44,.06); }
.review-item--active { border-color: #2f5d50; box-shadow: 0 0 0 2px rgba(47,93,80,.12); }
.item-check { margin-top: 3px; }
.item-type { flex: 0 0 auto; padding: 4px 8px; border-radius: 6px; font-size: 11px; color: #2f5d50; background: #eef6f1; }
.item-type--quote { color: #4c628f; background: #eef3ff; }
.item-type--job { color: #9a5a2c; background: #fff3e7; }
.item-main { flex: 1; min-width: 0; }
.item-title-row { display: flex; gap: 10px; align-items: center; justify-content: space-between; }
.item-title-row h3 { margin: 0; color: #1f2b2c; font-size: 14px; line-height: 1.45; }
.item-summary { margin: 6px 0; color: #697570; font-size: 12px; line-height: 1.55; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.processing, .failed { margin: 6px 0; font-size: 12px; }
.processing { color: #b06a3b; }
.failed { color: #c41e3a; }
.pulse-dot { display: inline-block; width: 7px; height: 7px; margin-right: 6px; border-radius: 50%; background: #c8763f; animation: pulse 1.2s infinite; }
@keyframes pulse { 0%,100% { opacity: .35; transform: scale(.8); } 50% { opacity: 1; transform: scale(1.15); } }
.item-meta { display: flex; gap: 14px; color: #9aa6a1; font-size: 11px; }
.item-actions { display: flex; gap: 6px; flex: 0 0 auto; }
.performance-panel { background: linear-gradient(160deg, #f7fbf8, #fff); }
.performance-panel :deep(.el-statistic__number) { color: #163a5f; font-size: 22px; }
.performance-note { margin: 16px 0 0; color: #9aa6a1; font-size: 11px; line-height: 1.5; }
.live-dot { color: #2f5d50; font-size: 10px; font-weight: 700; letter-spacing: .12em; }
.empty-state { padding: 34px 10px; text-align: center; color: #9aa6a1; font-size: 13px; }
.detail-title { margin: 0 0 10px; color: #163a5f; font-size: 22px; line-height: 1.4; }
.detail-meta { display: flex; flex-wrap: wrap; gap: 8px 16px; color: #7a8593; font-size: 12px; }
.detail-link { margin: 14px 0; font-size: 13px; }
.detail-link a { color: #2f5d50; text-decoration: none; }
.detail-link a:hover { text-decoration: underline; }
.detail-heading { margin: 22px 0 8px; color: #163a5f; font-size: 14px; }
.detail-summary { margin: 0; padding: 14px; border-radius: 10px; background: #f7faf8; color: #3f4d48; font-size: 14px; line-height: 1.8; white-space: pre-wrap; }
.detail-tags { display: flex; flex-wrap: wrap; gap: 8px; }
.job-meta { margin-top: 8px; padding: 12px; border-radius: 8px; background: #fff8ef; color: #8a5a37; gap: 6px 18px; }
.job-content { max-height: 52vh; overflow-y: auto; }
.muted { color: #9aa6a1; font-size: 12px; }
.detail-actions { display: flex; gap: 10px; margin-top: 28px; padding-top: 18px; border-top: 1px solid #e7ebe9; }
@media (max-width: 1100px) { .charts-grid, .workspace { grid-template-columns: 1fr; } .performance-panel { order: -1; } }
@media (max-width: 800px) { .metric-grid { grid-template-columns: repeat(2, 1fr); } .review-head { align-items: flex-start; flex-direction: column; } }
.quote-review-card {
  display: grid;
  gap: 7px;
  margin-top: 10px;
  padding: 10px 12px;
  border: 1px solid #e8edf3;
  border-radius: 9px;
  background: #fbfcff;
}
.quote-review-row {
  display: grid;
  grid-template-columns: 58px minmax(0, 1fr);
  gap: 9px;
  align-items: start;
}
.quote-review-row--tags {
  align-items: center;
}
.quote-review-label {
  color: #7a8593;
  font-size: 11px;
  font-weight: 700;
  line-height: 1.7;
  white-space: nowrap;
}
.quote-review-text {
  margin: 0;
  color: #33413a;
  font-size: 12px;
  line-height: 1.7;
  overflow-wrap: anywhere;
}
.quote-review-points {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}
.quote-source-line {
  margin: 7px 0 0;
  color: #9aa6a1;
  font-size: 11px;
}
.detail-quote-block {
  display: grid;
  grid-template-columns: 44px minmax(0, 1fr);
  gap: 10px;
  margin: 0 0 12px;
  padding: 12px;
  border-radius: 9px;
  background: #f7faf8;
}
.detail-quote-label {
  color: #2f5d50;
  font-size: 12px;
  font-weight: 700;
  line-height: 1.8;
}
.detail-quote-block p {
  margin: 0;
  color: #3f4d48;
  font-size: 14px;
  line-height: 1.8;
  white-space: pre-wrap;
}
</style>
