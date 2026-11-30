<template>
  <div class="radar-page ds-page">
    <header class="radar-head">
      <div>
        <span class="ds-eyebrow">招考信息 · 岗位表</span>
        <h1>警考雷达</h1>
        <p>岗位表与招考公告一一对应，查看学历、专业、人数和报名时间。</p>
      </div>
      <router-link class="home-link" to="/">← 返回首页</router-link>
    </header>

    <EligibilityCard class="radar-elig-card" @saved="onEligibilitySaved" />

    <section class="filters ds-card">
      <select v-model="filters.province" @change="load">
        <option value="">全部地区</option>
        <option v-for="p in provinces" :key="p" :value="p">{{ p }}</option>
      </select>
      <select v-model="filters.education" @change="load">
        <option value="">全部学历</option>
        <option value="大专">大专</option>
        <option value="本科">本科</option>
        <option value="硕士">硕士</option>
        <option value="博士">博士</option>
      </select>
      <input
        v-model="filters.major"
        placeholder="专业关键词"
        @keyup.enter="load" />
      <select v-model="filters.political" @change="load">
        <option value="">政治面貌不限</option>
        <option value="党员">党员</option>
        <option value="团员">团员</option>
      </select>
      <button type="button" class="search-btn" @click="load">筛选</button>
    </section>

    <div class="view-tabs ds-card">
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

    <div class="result-head">
      <span class="hint">
        {{
          activeView === 'pending'
            ? '公告未写明报名截止时间，报名前请核对官方公告'
            : activeView === 'expired'
              ? '报名已结束，保留岗位表供历年考情参考'
              : '岗位条件来自公告解析，最终以招录单位审核为准'
        }}
      </span>
    </div>

    <div v-if="error" class="state error">{{ error }}</div>
    <div v-else-if="loading" class="state">正在加载岗位表...</div>
    <div v-else-if="!items.length" class="state">
      {{
        activeView === 'pending'
          ? '暂无待核实岗位'
          : activeView === 'expired'
            ? '暂无已截止岗位'
            : '暂无可报名岗位'
      }}
    </div>

    <div v-else class="table-wrap ds-card">
      <table class="job-table">
        <thead>
          <tr>
            <th>公告</th>
            <th>招录单位</th>
            <th>岗位</th>
            <th>匹配</th>
            <th>地区</th>
            <th>学历</th>
            <th>专业</th>
            <th>政治面貌</th>
            <th>招录人数</th>
            <th>报名截止</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="item in items" :key="item.post_id">
            <td class="announcement-cell">
              <strong>{{ item.announcement_title || '未关联公告' }}</strong>
              <small>
                {{ item.announcement_source || '来源未注明' }}
                <template v-if="item.announcement_publish_date">
                  · {{ item.announcement_publish_date }}
                </template>
              </small>
            </td>
            <td>{{ item.employer || '未注明' }}</td>
            <td class="job-name">{{ item.job_name }}</td>
            <td class="match-cell">
              <span
                v-if="item.match_level"
                class="match-badge"
                :class="`match-badge--${item.match_level}`">
                {{ item.match_score }} 分
              </span>
              <small
                v-for="reason in item.match_reasons?.filter((row) => row.result !== 'pass') || []"
                :key="reason.field"
                :class="`match-reason match-reason--${reason.result}`">
                {{ reason.label }}：{{ reason.message }}
              </small>
              <small v-if="!item.match_level" class="match-muted">完善资格卡后生成匹配</small>
            </td>
            <td>{{ item.province }}{{ item.city }}</td>
            <td>{{ item.education_req || '未注明' }}</td>
            <td>{{ item.major_req || '未注明' }}</td>
            <td>{{ item.political_req || '未注明' }}</td>
            <td>{{ item.plan_count || '未注明' }}</td>
            <td>
              <span v-if="item.deadline_status === 'unverified'" class="pending-badge">
                待核实
              </span>
              <span v-else-if="item.deadline_status === 'expired'" class="expired-badge">
                已截止 · {{ item.registration_end }}
              </span>
              <template v-else>{{ item.registration_end || '未注明' }}</template>
            </td>
            <td>
              <button
                type="button"
                class="detail-btn"
                @click="openDetail(item)">
                查看详情
              </button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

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

    <div v-if="detail" class="modal-mask" @click.self="detail = null">
      <section class="detail-modal">
        <button class="modal-close" type="button" @click="detail = null">
          ×
        </button>
        <span class="ds-eyebrow">岗位详情</span>
        <h2>{{ detail.job_name }}</h2>
        <p class="job-org">
          {{ detail.employer }} · {{ detail.province }}{{ detail.city }}
        </p>

        <div class="fact-grid">
          <div>
            <span>学历要求</span
            ><strong>{{ detail.education_req || '未注明' }}</strong>
          </div>
          <div>
            <span>专业要求</span
            ><strong>{{ detail.major_req || '未注明' }}</strong>
          </div>
          <div>
            <span>政治面貌</span
            ><strong>{{ detail.political_req || '未注明' }}</strong>
          </div>
          <div>
            <span>应届要求</span
            ><strong>{{ detail.fresh_grad_req || '未注明' }}</strong>
          </div>
          <div>
            <span>招录人数</span
            ><strong>{{ detail.plan_count || '未注明' }}</strong>
          </div>
          <div>
            <span>报名截止</span
            ><strong>
              {{
                detail.deadline_status === 'unverified'
                  ? '待核实（公告未写明）'
                  : detail.deadline_status === 'expired'
                    ? `已截止 · ${detail.registration_end}`
                    : detail.registration_end || '未注明'
              }}
            </strong>
          </div>
        </div>

        <div v-if="detail.match_level" class="detail-match">
          <div class="detail-match__head">
            <strong>资格匹配诊断</strong>
            <span :class="`match-badge match-badge--${detail.match_level}`">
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

        <h3>对应招考公告</h3>
        <p class="announcement-text">
          {{ detail.announcement_title || '未关联公告' }}
        </p>
        <a
          v-if="detail.official_url"
          class="official-link"
          :href="detail.official_url"
          target="_blank"
          rel="noopener">
          查看公告原文
        </a>
        <span v-else class="source-unavailable">原文链接暂不可用</span>

        <h3>关键时间轴</h3>
        <div class="timeline">
          <div
            v-for="node in timeline"
            :key="node.node_type + node.title"
            class="timeline-node">
            <span>{{ node.title }}</span>
            <strong>{{ node.start_at || node.end_at || node.date }}</strong>
          </div>
          <p v-if="!timeline.length" class="muted">
            暂无结构化时间节点，请查看公告原文。
          </p>
        </div>

        <h3>报名材料待办</h3>
        <label v-for="task in tasks" :key="task.task_id" class="task-row">
          <input
            type="checkbox"
            :checked="task.status === 1"
            @change="toggleTask(task)" />
          <span>{{ task.title }}</span>
        </label>
        <p v-if="!tasks.length" class="muted">暂无待办，请按公告准备材料。</p>

        <h3>历年考情</h3>
        <div v-if="history.length" class="history-list">
          <span v-for="h in history" :key="h.year">
            {{ h.year }}：最低 {{ h.min_score ?? '暂无' }} / 报录比
            {{ h.ratio || '暂无' }}
          </span>
        </div>
        <p v-else class="muted">暂无历年数据，以官方公布为准。</p>

        <h3>报名提醒</h3>
        <div class="reminder-row">
          <input
            v-model="reminderAt"
            class="reminder-input"
            type="datetime-local"
            title="选择提醒时间" />
          <button type="button" @click="remind(detail)">设置提醒</button>
        </div>
        <p v-if="reminderMessage" class="reminder-message">
          {{ reminderMessage }}
        </p>
      </section>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue';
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
  recruitment_id: number | null;
  announcement_title: string;
  announcement_url: string;
  announcement_source: string;
  announcement_publish_date: string;
  job_name: string;
  employer: string;
  province: string;
  city: string;
  education_req: string;
  major_req: string;
  political_req: string;
  fresh_grad_req: string;
  registration_end: string;
  deadline_status?: 'open' | 'unverified' | 'expired';
  official_url: string;
  plan_count: number;
  match?: JobMatch | null;
  match_score?: number | null;
  match_level?: string | null;
  match_reasons?: MatchReason[];
}

const items = ref<JobItem[]>([]);
const total = ref(0);
const pendingTotal = ref(0);
const expiredTotal = ref(0);
const activeView = ref<'open' | 'pending' | 'expired'>('open');
const page = ref(1);
const pageSize = 20;
const loading = ref(false);
const error = ref('');
const detail = ref<JobItem | null>(null);
const timeline = ref<any[]>([]);
const tasks = ref<any[]>([]);
const history = ref<any[]>([]);
const reminderAt = ref('');
const reminderMessage = ref('');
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
const filters = reactive({
  province: '',
  education: '',
  major: '',
  political: ''
});

async function request<T>(url: string, config: any = {}) {
  const response = await apiClient.request<T>({ url, baseURL: '', ...config });
  return response.data;
}

async function loadViewCount(view: 'pending' | 'expired'): Promise<number> {
  try {
    const data = await request<any>(`/api/recruitment/radar/${view}`, {
      method: 'GET',
      params: { ...filters, page: 1, page_size: 1 }
    });
    return data.total || 0;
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
    const url =
      activeView.value === 'open'
        ? '/api/recruitment/radar'
        : `/api/recruitment/radar/${activeView.value}`;
    const data = await request<any>(url, {
      method: 'GET',
      params: { ...filters, page: page.value, page_size: pageSize }
    });
    items.value = data.items || [];
    total.value = data.total || 0;
    void loadCounts();
  } catch (e) {
    error.value = e instanceof Error ? e.message : '岗位表加载失败';
  } finally {
    loading.value = false;
  }
}

function toLocalInput(value: string): string {
  const match = String(value || '').match(
    /(20\d{2})[-/年](\d{1,2})[-/月](\d{1,2})/
  );
  if (!match) return '';
  return `${match[1]}-${match[2].padStart(2, '0')}-${match[3].padStart(2, '0')}T09:00`;
}

async function openDetail(item: JobItem): Promise<void> {
  detail.value = item;
  reminderMessage.value = '';
  reminderAt.value = toLocalInput(item.registration_end);
  const [t, taskData, h, reminder] = await Promise.all([
    request<any>(`/api/recruitment/jobs/${item.post_id}/timeline`),
    request<any>(`/api/recruitment/jobs/${item.post_id}/tasks`).catch(() => ({
      items: []
    })),
    request<any>(`/api/recruitment/jobs/${item.post_id}/history`).catch(() => ({
      items: []
    })),
    request<any>(
      `/api/recruitment/jobs/${item.post_id}/reminder-suggestion`
    ).catch(() => null)
  ]);
  timeline.value = t.nodes || [];
  tasks.value = taskData.items || [];
  history.value = h.items || [];
  if (reminder?.suggested_at) {
    reminderAt.value = toLocalInput(reminder.suggested_at);
    reminderMessage.value = reminder.message || '';
  } else {
    reminderAt.value = '';
    reminderMessage.value =
      reminder?.message || '公告未注明报名截止时间，请手动选择提醒日期';
  }
}

async function toggleTask(task: any): Promise<void> {
  try {
    await request(`/api/recruitment/tasks/${task.task_id}`, {
      method: 'PATCH'
    });
    task.status = task.status ? 0 : 1;
  } catch (e) {
    reminderMessage.value = e instanceof Error ? e.message : '待办更新失败';
  }
}

async function remind(item: JobItem): Promise<void> {
  if (!reminderAt.value) {
    reminderMessage.value = '请选择提醒日期和时间';
    return;
  }
  try {
    const data = await request<any>(
      `/api/recruitment/jobs/${item.post_id}/remind`,
      {
        method: 'POST',
        data: { remind_at: reminderAt.value }
      }
    );
    reminderMessage.value = `提醒已设置：${data.remind_at || reminderAt.value}`;
  } catch (e) {
    reminderMessage.value = e instanceof Error ? e.message : '提醒设置失败';
  }
}

function changePage(delta: number): void {
  page.value = Math.max(1, page.value + delta);
  void load();
}

// 资格卡保存后重算岗位匹配（后端按新资料重新生成 match_level/score）
function onEligibilitySaved(): void {
  void load();
}

onMounted(() => {
  void load();
});
</script>

<style scoped>
.radar-page {
  /* 与系统首页 question_bank.vue 统一：深海军蓝主色 + 红色点缀 */
  --ds-navy: #1a2b5f;
  --ds-navy-deep: #1a2b5f;
  --ds-ink: #1a2b5f;
  --ds-ink-deep: #16244e;
  --ds-ink-soft: #eef1fb;
  --ds-muted: #8a8faa;
  --ds-subtle: #b4becb;
  --ds-text: #1a2b5f;
  --ds-bg: #f8f9fc;
  --ds-surface: #ffffff;
  --ds-border: #e8eaf0;
  --ds-radius: 14px;
  --ds-radius-lg: 16px;
  --ds-shadow: 0 2px 12px rgba(26, 43, 95, 0.04);
  --ds-shadow-hover: 0 8px 22px rgba(26, 43, 95, 0.09);
  --ds-transition: all 0.3s;
  box-sizing: border-box;
  max-width: 1400px;
  margin: 0 auto;
  padding: 24px 32px 40px;
  background: linear-gradient(180deg, #f8f9fc 0%, #f1f3f8 100%);
  font-family: 'Noto Sans SC', 'PingFang SC', 'Microsoft YaHei', sans-serif;
}
.radar-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 20px;
}
.radar-elig-card {
  display: block;
  margin-bottom: 16px;
}
.radar-head h1 {
  margin: 4px 0;
  color: var(--ds-navy-deep);
  font-size: 30px;
}
.radar-head p {
  margin: 0;
  color: var(--ds-muted);
  font-size: 13px;
}
.home-link {
  padding: 8px 10px;
  color: var(--ds-ink);
  font-size: 12px;
  text-decoration: none;
  white-space: nowrap;
}
.filters {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  padding: 12px;
  margin-bottom: 14px;
}
.filters select,
.filters input {
  flex: 1 1 130px;
  min-width: 0;
  padding: 8px 10px;
  border: 1px solid #e8eaf0;
  border-radius: 10px;
  background: #fafbfc;
  color: #1a2b5f;
  font-size: 13px;
  outline: none;
  transition: var(--ds-transition);
}
.filters select:focus,
.filters input:focus {
  border-color: #1a2b5f;
  background: #fff;
}
.filters .search-btn {
  flex: 0 0 auto;
  padding: 0 16px;
  border: 0;
  border-radius: 10px;
  background: linear-gradient(135deg, #1a2b5f, #1e3470);
  color: #fff;
  font-weight: 600;
  cursor: pointer;
  transition: var(--ds-transition);
}
.filters .search-btn:hover {
  box-shadow: 0 4px 16px rgba(26, 43, 95, 0.3);
}
.view-tabs {
  display: flex;
  gap: 8px;
  padding: 8px;
  margin-bottom: 12px;
}
.view-tabs button {
  border: 0;
  border-radius: 10px;
  padding: 8px 16px;
  background: transparent;
  color: #5a6488;
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
  transition: var(--ds-transition);
}
.view-tabs button:hover {
  background: #f0f2f5;
}
.view-tabs button.active {
  background: #1a2b5f;
  color: #fff;
  box-shadow: 0 2px 10px rgba(26, 43, 95, 0.3);
}
.pending-badge {
  display: inline-block;
  border-radius: 999px;
  padding: 2px 9px;
  background: #fff7e6;
  color: #d48806;
  font-size: 11px;
  font-weight: 600;
}
.expired-badge {
  display: inline-block;
  border-radius: 999px;
  padding: 2px 9px;
  background: #f5f6fa;
  color: #8a8faa;
  font-size: 11px;
}
.result-head {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 12px;
  color: var(--ds-muted);
  font-size: 12px;
}
.hint {
  color: #8a8faa;
}
.table-wrap {
  padding: 0;
  overflow-x: auto;
}
.job-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12px;
}
.job-table th {
  padding: 11px 10px;
  border-bottom: 1px solid var(--ds-border);
  background: #f8f9fc;
  color: #5a6488;
  font-weight: 600;
  text-align: left;
  white-space: nowrap;
}
.job-table td {
  padding: 12px 10px;
  border-bottom: 1px solid #f0f2f5;
  color: #5a6488;
  vertical-align: top;
}
.job-table tr:last-child td {
  border-bottom: 0;
}
.announcement-cell strong {
  display: block;
  color: var(--ds-navy-deep);
  line-height: 1.5;
}
.announcement-cell small {
  display: block;
  margin-top: 4px;
  color: #8a8faa;
  font-size: 11px;
}
.job-name {
  color: var(--ds-navy-deep);
  font-weight: 600;
}
.detail-btn {
  border: 1px solid #e8eaf0;
  border-radius: 10px;
  background: #fff;
  color: #1a2b5f;
  padding: 5px 11px;
  cursor: pointer;
  white-space: nowrap;
  transition: var(--ds-transition);
}
.detail-btn:hover {
  border-color: #1a2b5f;
  background: #f0f4ff;
}
.pager {
  display: flex;
  justify-content: center;
  gap: 12px;
  margin-top: 18px;
  color: var(--ds-muted);
  font-size: 12px;
}
.pager button {
  border: 1px solid #e8eaf0;
  border-radius: 10px;
  background: #fff;
  color: #1a2b5f;
  padding: 6px 14px;
  cursor: pointer;
  transition: var(--ds-transition);
}
.pager button:hover:not(:disabled) {
  border-color: #1a2b5f;
  background: #f0f4ff;
}
.pager button:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.modal-mask {
  position: fixed;
  inset: 0;
  z-index: 20;
  display: flex;
  justify-content: center;
  align-items: center;
  padding: 20px;
  background: rgba(15, 23, 42, 0.55);
}
.detail-modal {
  position: relative;
  width: min(760px, 100%);
  max-height: 90vh;
  overflow: auto;
  padding: 24px;
  border-radius: 16px;
  background: #fff;
}
.modal-close {
  position: absolute;
  top: 10px;
  right: 14px;
  border: 0;
  background: transparent;
  color: #8a8faa;
  font-size: 24px;
  cursor: pointer;
}
.detail-modal h2 {
  margin: 4px 0 5px;
  color: var(--ds-navy-deep);
}
.detail-modal h3 {
  margin: 20px 0 8px;
  color: #1a2b5f;
  font-size: 14px;
}
.job-org {
  margin: 0;
  color: var(--ds-muted);
  font-size: 12px;
}
.fact-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 8px;
  margin-top: 16px;
}
.fact-grid div {
  padding: 9px;
  border-radius: 8px;
  background: #f8f9fc;
}
.fact-grid span {
  display: block;
  color: #8a8faa;
  font-size: 11px;
}
.fact-grid strong {
  display: block;
  margin-top: 4px;
  color: #5a6488;
  font-size: 12px;
  line-height: 1.5;
}
.announcement-text {
  margin: 0;
  color: #5a6488;
  font-size: 12px;
  line-height: 1.6;
}
.official-link {
  display: inline-block;
  margin-top: 8px;
  color: var(--ds-ink);
  font-size: 12px;
}
.source-unavailable {
  display: inline-block;
  margin-top: 8px;
  color: #8a8faa;
  font-size: 11px;
}
.timeline {
  display: grid;
  gap: 7px;
}
.timeline-node {
  display: flex;
  justify-content: space-between;
  padding: 7px 9px;
  border-left: 3px solid #c41e3a;
  background: #f8f9fc;
  border-radius: 0 8px 8px 0;
  font-size: 12px;
}
.task-row {
  display: flex;
  gap: 7px;
  align-items: center;
  padding: 5px 0;
  color: #5a6488;
  font-size: 13px;
}
.history-list {
  display: grid;
  gap: 5px;
  color: #5a6488;
  font-size: 12px;
}
.muted {
  color: #8a8faa;
  font-size: 12px;
}
.reminder-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
}
.reminder-input {
  padding: 7px 8px;
  border: 1px solid #e8eaf0;
  border-radius: 10px;
  color: #1a2b5f;
  font-size: 12px;
  outline: none;
}
.reminder-input:focus {
  border-color: #1a2b5f;
}
.reminder-row button {
  padding: 7px 14px;
  border: 0;
  border-radius: 10px;
  background: linear-gradient(135deg, #1a2b5f, #1e3470);
  color: #fff;
  font-weight: 600;
  cursor: pointer;
  transition: var(--ds-transition);
}
.reminder-row button:hover {
  box-shadow: 0 4px 16px rgba(26, 43, 95, 0.3);
}
.reminder-message {
  margin: 9px 0 0;
  color: #10b981;
  font-size: 12px;
}
.state {
  padding: 50px;
  text-align: center;
  color: var(--ds-muted);
}
.state.error {
  color: #e8384f;
}
@media (max-width: 760px) {
  .radar-head {
    display: block;
  }
  .home-link {
    display: inline-block;
    margin-top: 10px;
  }
  .job-table {
    min-width: 820px;
  }
  .fact-grid {
    grid-template-columns: 1fr 1fr;
  }
}

.match-cell {
  min-width: 170px;
  max-width: 250px;
}

.match-badge {
  display: inline-block;
  padding: 2px 7px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 700;
  line-height: 1.5;
  white-space: nowrap;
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
  display: block;
  margin-top: 4px;
  color: #d48806;
  font-size: 11px;
  line-height: 1.5;
}

.match-reason--fail {
  color: #e8384f;
}

.match-muted {
  color: #8a8faa;
  font-size: 11px;
}

.detail-match {
  margin-top: 18px;
  padding: 13px 14px;
  border: 1px solid #e8eaf0;
  border-radius: 10px;
  background: #f8f9fc;
}

.detail-match__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 9px;
  color: #1a2b5f;
  font-size: 13px;
}

.detail-match__row {
  display: grid;
  grid-template-columns: 62px minmax(0, 1fr);
  gap: 8px;
  padding: 5px 0;
  border-top: 1px solid #f0f2f5;
  color: #5a6488;
  font-size: 12px;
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
  margin: 8px 0 0;
  color: #8a8faa;
  font-size: 10px;
  line-height: 1.5;
}
</style>
