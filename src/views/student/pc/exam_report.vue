<template>
  <div class="xr-page">
    <header class="xr-head">
      <div>
        <h1>考试情况</h1>
        <p class="xr-sub">
          共 {{ summary.papers }} 套卷 · {{ summary.attempts }} 次作答 · 成绩按每次交卷记录（多次作答取最高分计）
        </p>
      </div>
      <div class="xr-actions">
        <router-link class="xr-btn" to="/materials/gongzhuan">返回备考资料</router-link>
        <router-link class="xr-btn xr-btn--primary" to="/student/wrong-questions">练错题</router-link>
      </div>
    </header>

    <p v-if="loading" class="xr-state">加载中…</p>
    <template v-else>
      <div class="xr-kpis">
        <div class="xr-kpi"><b>{{ summary.avg_score || 0 }}</b><span>平均分</span></div>
        <div class="xr-kpi"><b>{{ summary.best_score || 0 }}</b><span>最高分</span></div>
        <div class="xr-kpi"><b>{{ summary.attempts || 0 }}</b><span>累计作答次数</span></div>
        <div class="xr-kpi"><b>{{ durationText(summary.total_minutes) }}</b><span>累计作答时长</span></div>
      </div>

      <div class="xr-row2">
        <section class="xr-card">
          <h2>得分曲线</h2>
          <p class="xr-card__sub">按交卷时间排列 · 共 {{ series.length }} 次作答</p>
          <div v-if="!series.length" class="xr-empty">还没有交卷记录，去考一套吧。</div>
          <svg v-else viewBox="0 0 620 200" class="xr-chart" role="img" aria-label="得分曲线">
            <g stroke="#eef1f7">
              <line v-for="g in gridLines" :key="g.y" x1="42" :y1="g.y" x2="610" :y2="g.y" />
            </g>
            <g fill="#9aa6b8" font-size="9">
              <text v-for="g in gridLines" :key="`t${g.y}`" x="36" :y="g.y + 3" text-anchor="end">{{ g.v }}</text>
            </g>
            <polyline :points="areaPoints" fill="rgba(44,88,190,.10)" stroke="none" />
            <polyline :points="linePoints" fill="none" stroke="#2c58be" stroke-width="2" />
            <circle v-for="(p, i) in points" :key="i" :cx="p.x" :cy="p.y" r="3.2" fill="#fff" stroke="#2c58be" stroke-width="2" />
          </svg>
        </section>

        <section class="xr-card">
          <h2>错题最多的考点</h2>
          <p class="xr-card__sub">按错题次数排序 · 点「练错题」只练这些</p>
          <div v-if="!weakPoints.length" class="xr-empty">暂时没有错题统计。</div>
          <div v-else class="xr-bars">
            <div v-for="w in weakPoints" :key="w.name" class="xr-bar">
              <span class="xr-bar__name" :title="w.name">{{ w.name }}</span>
              <div class="xr-bar__track">
                <div class="xr-bar__fill" :class="w.tone" :style="{ width: w.percent + '%' }" />
              </div>
              <span class="xr-bar__num">{{ w.count }} 次</span>
            </div>
          </div>
        </section>
      </div>

      <section class="xr-card">
        <h2>每套卷的成绩</h2>
        <p class="xr-card__sub">最高分 = 多次提交里的最好一次</p>
        <div v-if="!papers.length" class="xr-empty">还没有成绩记录。</div>
        <table v-else class="xr-table">
          <thead>
            <tr>
              <th>试卷</th><th>最高分</th><th>最近一次</th><th>作答次数</th><th>累计耗时</th><th>最近交卷</th><th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="p in papers" :key="p.paper_id">
              <td class="xr-name" :title="p.paper_name">{{ p.paper_name }}</td>
              <td><b>{{ p.best_score }}</b> 分</td>
              <td>{{ p.last_score }}</td>
              <td>{{ p.attempts }} 次</td>
              <td>{{ durationText(p.total_minutes) }}</td>
              <td>{{ fmtTime(p.last_submitted_at) }}</td>
              <td><router-link class="xr-link" :to="`/paper-result?paper_id=${p.paper_id}`">看解析</router-link></td>
            </tr>
          </tbody>
        </table>
        <p class="xr-foot">暂退的卷会显示「继续作答」，从上次答到的题接着做，累计时长不清零。</p>
      </section>
    </template>
  </div>
</template>

<script setup lang="ts">
/**
 * 学生「考试情况」看板（T64，2026-11-26）
 *
 * 数据源：
 *   · `GET /api/exams/my-report` —— KPI / 得分曲线 / 每卷汇总（T63 已上线，多次交卷取最高分）
 *   · `GET /api/wrong-questions/point-stats?dimension=point&limit=5` —— 错题最多的考点 TOP5
 *
 * 为什么图表用内联 SVG 而不是引图表库：只有一个折线 + 一组条形，引库要多 100KB+，
 * 而且这页要能在低配机器上秒开；SVG 由数据直接算点，样式可控、可截图验收。
 */
import { computed, onMounted, ref } from 'vue';

interface ReportPaper {
  paper_id: number;
  paper_name: string;
  attempts: number;
  best_score: number;
  last_score: number;
  last_submitted_at: string | null;
  total_minutes: number;
}
interface ReportSeriesItem {
  record_id: number;
  paper_id: number;
  paper_name: string;
  score: number;
  submitted_at: string | null;
  duration_minutes: number;
}
interface ReportData {
  summary: { papers: number; attempts: number; best_score: number; avg_score: number; total_minutes: number };
  papers: ReportPaper[];
  series: ReportSeriesItem[];
}

const loading = ref(true);
const summary = ref<ReportData['summary']>({ papers: 0, attempts: 0, best_score: 0, avg_score: 0, total_minutes: 0 });
const papers = ref<ReportPaper[]>([]);
const series = ref<ReportSeriesItem[]>([]);
const weakPoints = ref<Array<{ name: string; count: number; percent: number; tone: string }>>([]);

function authHeader(): Record<string, string> {
  try {
    const st = JSON.parse(localStorage.getItem('__VTJ_AUTH_STATE__') || 'null');
    return st?.token ? { Authorization: `Bearer ${st.token}` } : {};
  } catch {
    return {};
  }
}

async function getJson<T>(url: string): Promise<T | null> {
  try {
    const res = await fetch(url, { headers: authHeader() });
    if (!res.ok) return null;
    return (await res.json()) as T;
  } catch {
    return null;
  }
}

function durationText(minutes?: number): string {
  const m = Number(minutes || 0);
  if (m < 60) return `${m} 分钟`;
  return `${Math.floor(m / 60)} 小时 ${m % 60} 分`;
}

function fmtTime(iso?: string | null): string {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

/* ---------------- 折线（把分数映射到 620×200 画布） ---------------- */
const CH = { w: 620, h: 200, l: 42, r: 10, t: 12, b: 22 };
const gridLines = computed(() =>
  [0, 25, 50, 75, 100].map((v) => ({ v, y: CH.t + (CH.h - CH.t - CH.b) * (1 - v / 100) }))
);
const points = computed(() => {
  const n = series.value.length;
  if (!n) return [] as Array<{ x: number; y: number }>;
  const iw = CH.w - CH.l - CH.r;
  const ih = CH.h - CH.t - CH.b;
  const step = n > 1 ? iw / (n - 1) : 0;
  return series.value.map((s, i) => ({
    x: CH.l + step * i,
    y: CH.t + ih * (1 - Math.max(0, Math.min(100, Number(s.score) || 0)) / 100)
  }));
});
const linePoints = computed(() => points.value.map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(' '));
const areaPoints = computed(() => {
  if (!points.value.length) return '';
  const baseY = CH.t + (CH.h - CH.t - CH.b);
  const first = points.value[0];
  const last = points.value[points.value.length - 1];
  return `${first.x.toFixed(1)},${baseY} ${linePoints.value} ${last.x.toFixed(1)},${baseY}`;
});

onMounted(async () => {
  const [rep, weak] = await Promise.all([
    getJson<ReportData>('/api/exams/my-report'),
    getJson<{ items?: Array<Record<string, unknown>>; data?: Array<Record<string, unknown>> }>(
      '/api/wrong-questions/point-stats?dimension=point&limit=5'
    )
  ]);
  if (rep) {
    summary.value = rep.summary || summary.value;
    papers.value = rep.papers || [];
    series.value = rep.series || [];
  }
  const items = (weak?.items || weak?.data || []) as Array<Record<string, unknown>>;
  const norm = items
    .map((it) => ({
      name: String(it.name ?? it.point_name ?? it.subcategory ?? it.label ?? '未命名考点'),
      // 口径：优先用 error_count（同一题多次答错的累计次数），退回 wrong_count（错题条数）
      count: Number(it.error_count ?? it.count ?? it.wrong_count ?? it.value ?? 0)
    }))
    .filter((x) => x.count > 0)
    .slice(0, 5);
  const max = Math.max(1, ...norm.map((x) => x.count));
  weakPoints.value = norm.map((x) => ({
    ...x,
    percent: Math.round((x.count / max) * 100),
    tone: x.count >= 6 ? 'is-bad' : x.count >= 4 ? 'is-warn' : ''
  }));
  loading.value = false;
});
</script>

<style scoped>
.xr-page {
  max-width: 1320px;
  margin: 0 auto;
  padding: 22px 24px 48px;
  font-family: var(--app-font, 'Microsoft YaHei', sans-serif);
  color: var(--app-text, #1a2030);
  background: var(--app-bg, #f4f6fa);
}
.xr-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 16px;
  flex-wrap: wrap;
  margin-bottom: 16px;
}
.xr-head h1 {
  margin: 0 0 6px;
  font-size: 20px;
  color: var(--app-brand, #1a2b5f);
}
.xr-sub {
  margin: 0;
  font-size: 12.5px;
  color: var(--app-text-sub, #5f6b80);
}
.xr-actions {
  display: flex;
  gap: 8px;
}
.xr-btn {
  height: 34px;
  padding: 0 16px;
  border-radius: 10px;
  border: 1px solid var(--app-line, #e6eaf2);
  background: #fff;
  color: var(--app-text-sub, #5f6b80);
  font-size: 13px;
  font-weight: 600;
  display: inline-flex;
  align-items: center;
  text-decoration: none;
}
.xr-btn--primary {
  background: var(--app-brand, #1a2b5f);
  border-color: var(--app-brand, #1a2b5f);
  color: #fff;
}
.xr-state {
  padding: 40px 0;
  text-align: center;
  color: var(--app-text-sub, #5f6b80);
  font-size: 13px;
}
.xr-kpis {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 12px;
  margin-bottom: 14px;
}
.xr-kpi {
  background: #fff;
  border: 1px solid var(--app-line, #e6eaf2);
  border-radius: 14px;
  padding: 14px 16px;
  box-shadow: var(--app-shadow-card, 0 2px 12px rgba(16, 42, 71, 0.06));
}
.xr-kpi b {
  display: block;
  font-size: 24px;
  color: var(--app-brand, #1a2b5f);
  line-height: 1.2;
}
.xr-kpi span {
  font-size: 12px;
  color: var(--app-text-sub, #5f6b80);
}
.xr-row2 {
  display: grid;
  grid-template-columns: 1.45fr 1fr;
  gap: 14px;
  margin-bottom: 14px;
}
.xr-card {
  background: #fff;
  border: 1px solid var(--app-line, #e6eaf2);
  border-radius: 14px;
  padding: 16px 18px 18px;
  box-shadow: var(--app-shadow-card, 0 2px 12px rgba(16, 42, 71, 0.06));
}
.xr-card h2 {
  margin: 0 0 4px;
  font-size: 14px;
  color: var(--app-text-mid, #2b3244);
}
.xr-card__sub {
  margin: 0 0 12px;
  font-size: 11.5px;
  color: #8896ab;
}
.xr-chart {
  width: 100%;
  height: auto;
}
.xr-empty {
  padding: 22px 0;
  text-align: center;
  font-size: 12.5px;
  color: #8896ab;
}
.xr-bars {
  display: flex;
  flex-direction: column;
  gap: 9px;
}
.xr-bar {
  display: grid;
  grid-template-columns: 104px 1fr 46px;
  align-items: center;
  gap: 8px;
  font-size: 12px;
}
.xr-bar__name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.xr-bar__track {
  height: 9px;
  background: #eef1f7;
  border-radius: 999px;
  overflow: hidden;
}
.xr-bar__fill {
  height: 100%;
  border-radius: 999px;
  background: #2c58be;
}
.xr-bar__fill.is-warn {
  background: #f59e0b;
}
.xr-bar__fill.is-bad {
  background: #c2410c;
}
.xr-bar__num {
  color: var(--app-text-sub, #5f6b80);
}
.xr-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12.5px;
}
.xr-table th,
.xr-table td {
  text-align: left;
  padding: 9px 10px;
  border-bottom: 1px solid #eef1f7;
}
.xr-table th {
  background: #f7f9fc;
  color: #5f6b80;
  font-weight: 600;
  font-size: 11.5px;
}
.xr-name {
  max-width: 420px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-weight: 600;
}
.xr-link {
  color: var(--app-strong, #2c58be);
  text-decoration: none;
}
.xr-foot {
  margin: 10px 0 0;
  font-size: 11.5px;
  color: #8896ab;
}
@media (max-width: 1000px) {
  .xr-row2,
  .xr-kpis {
    grid-template-columns: 1fr 1fr;
  }
}
@media (max-width: 640px) {
  .xr-row2,
  .xr-kpis {
    grid-template-columns: 1fr;
  }
}
</style>
