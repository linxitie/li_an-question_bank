<!--
  考试日历 · 个人收藏版（手写组件，替代 .vtj/vue/exam_calendar_block.vue）
  特性：默认只显示已收藏考试；分类 Tab 过滤；星标收藏即时同步；UI 自适应填满。
  后端：/api/calendar/exams?favorites_only=true  +  /api/collection/favorite (type=exam)
-->
<template>
  <section class="exam-calendar">
    <header class="cal-header">
      <span class="cal-title">考试日历</span>
      <span class="cal-badge">我的收藏</span>
    </header>

    <!-- 分类 Tab -->
    <nav class="cal-tabs" aria-label="考试分类">
      <button
        v-for="tab in tabs"
        :key="tab.key"
        type="button"
        class="cal-tab"
        :class="{ active: activeTab === tab.key }"
        @click="activeTab = tab.key">
        {{ tab.label }}
      </button>
    </nav>

    <!-- 未登录 -->
    <div v-if="!isLoggedIn" class="cal-empty">
      <span class="empty-icon">🔒</span>
      <p>登录后查看你收藏的考试</p>
      <button type="button" class="empty-btn" @click="goLogin">去登录</button>
    </div>

    <!-- 已登录但加载中 -->
    <div v-else-if="loading && !items.length" class="cal-empty">加载中...</div>

    <!-- 已登录但无收藏 -->
    <div v-else-if="!items.length" class="cal-empty">
      <span class="empty-icon">☆</span>
      <p>暂无收藏的考试，快去雷达/招考库挑选吧</p>
    </div>

    <!-- 当前分类下无结果 -->
    <div v-else-if="!visibleItems.length" class="cal-empty">
      <p>该分类下暂无收藏的考试</p>
    </div>

    <!-- 收藏列表：填满剩余空间，可滚动 -->
    <div v-else class="cal-list" ref="listRef">
      <article
        v-for="item in visibleItems"
        :key="item.id"
        class="cal-item"
        @click="openDetail(item)">
        <div class="cal-date">
          <span class="date-day">{{ item.day }}</span>
          <span class="date-month">{{ item.month }}月</span>
        </div>
        <div class="cal-content">
          <!-- 标题完整换行，不省略 -->
          <h3 class="cal-name">{{ item.title }}</h3>
          <div class="cal-meta">
            <span v-if="item.province" class="cal-region">{{ item.province }}</span>
            <span v-if="item.registration_end" class="cal-deadline">
              截止 <b>{{ item.registration_end }}</b>
            </span>
          </div>
        </div>
        <!-- 星标收藏按钮 -->
        <button
          type="button"
          class="cal-star"
          :class="{ active: item.is_favorited }"
          :aria-label="item.is_favorited ? '取消收藏' : '收藏考试'"
          @click.stop="toggleFavorite(item)">
          {{ item.is_favorited ? '★' : '☆' }}
        </button>
      </article>
    </div>

    <!-- 详情弹窗 -->
    <div v-if="selected" class="cal-modal-mask" @click.self="selected = null">
      <div class="cal-modal">
        <header class="cal-modal-head">
          <h2>{{ selected.title }}</h2>
          <button type="button" class="cal-modal-close" @click="selected = null">×</button>
        </header>
        <div class="cal-modal-meta">
          <span v-if="selected.province">{{ selected.province }}</span>
          <span v-if="selected.registration_end">截止 {{ selected.registration_end }}</span>
        </div>
        <div class="cal-modal-body" v-if="selected.content_html" v-html="selected.content_html"></div>
        <div class="cal-modal-body placeholder" v-else>暂无详细内容</div>
        <footer class="cal-modal-foot">
          <a v-if="selected.url" :href="selected.url" target="_blank" rel="noopener">查看原文 ↗</a>
          <button type="button" @click="selected = null">关闭</button>
        </footer>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue';
import { useRouter } from 'vue-router';

interface ExamItem {
  id: number;
  title: string;
  month: string | null;
  day: string | null;
  province: string;
  exam_type: string;
  exam_format: string;
  exam_date: string | null;
  registration_start: string;
  registration_end: string;
  url: string;
  description: string;
  content_html: string;
  status: string;
  status_color: string;
  is_favorited: boolean;
}

type TabKey = 'all' | 'police' | 'sanyi' | 'shiye';

const tabs: { key: TabKey; label: string }[] = [
  { key: 'all', label: '全部收藏' },
  { key: 'police', label: '公安招警' },
  { key: 'sanyi', label: '三支一扶' },
  { key: 'shiye', label: '事业单位' },
];

const router = useRouter();
const items = ref<ExamItem[]>([]);
const activeTab = ref<TabKey>('all');
const loading = ref(false);
const selected = ref<ExamItem | null>(null);
const isLoggedIn = ref(false);

function auth(): any {
  return (window as any).__VTJ_AUTH__;
}

/** 关键词兜底分类：exam_calendar.exam_type 当前全为 NULL，按标题归类 */
function categoryOf(item: ExamItem): TabKey {
  const t = `${item.title || ''} ${item.exam_type || ''}`;
  if (/三支一扶/.test(t)) return 'sanyi';
  if (/公安|警察|招警|交警|狱政|戒毒|司法行政/.test(t)) return 'police';
  if (/事业单位|事业编|事业单位公开/.test(t)) return 'shiye';
  return 'all';
}

const visibleItems = computed(() => {
  if (activeTab.value === 'all') return items.value;
  return items.value.filter((item) => categoryOf(item) === activeTab.value);
});

function authHeaders(): Record<string, string> {
  const a = auth();
  if (a && a.isLoggedIn && a.isLoggedIn()) {
    return a.getJsonHeaders ? a.getJsonHeaders() : {};
  }
  return {};
}

function goLogin(): void {
  router.push({ path: '/login' });
}

async function load(): Promise<void> {
  const a = auth();
  isLoggedIn.value = !!(a && a.isLoggedIn && a.isLoggedIn());
  if (!isLoggedIn.value) {
    items.value = [];
    return;
  }
  loading.value = true;
  try {
    const res = await fetch('/api/calendar/exams?favorites_only=true&limit=50', {
      headers: authHeaders(),
    });
    if (!res.ok) throw new Error('加载失败');
    const data = await res.json();
    items.value = (data.items || []).map((e: any) => ({
      ...e,
      month: e.month || '',
      day: e.day || '',
      registration_end: e.registration_end
        ? e.registration_end.substring(0, 10)
        : '',
    }));
  } catch {
    items.value = [];
  } finally {
    loading.value = false;
  }
}

/** 收藏/取消收藏，成功后同步前端状态（不重新拉全量，避免闪烁） */
async function toggleFavorite(item: ExamItem): Promise<void> {
  if (!isLoggedIn.value) {
    goLogin();
    return;
  }
  try {
    const res = await fetch('/api/collection/favorite', {
      method: 'POST',
      headers: authHeaders(),
      body: JSON.stringify({ type: 'exam', id: item.id }),
    });
    if (!res.ok) throw new Error('操作失败');
    const data = await res.json();
    const nowFav = !!data.favorited;
    if (!nowFav) {
      // 取消收藏：从当前列表移除（本页只展示已收藏）
      items.value = items.value.filter((x) => x.id !== item.id);
    } else {
      item.is_favorited = true;
    }
  } catch {
    // 失败不阻断，保持原状态
  }
}

function openDetail(item: ExamItem): void {
  selected.value = item;
}

onMounted(load);
</script>

<style scoped>
.exam-calendar {
  display: flex;
  flex-direction: column;
  flex: 1;
  width: 100%;
  align-self: stretch;
  min-height: 320px;
  background: #fff;
  border-radius: 18px;
  padding: 22px 20px 20px;
  box-sizing: border-box;
  overflow: hidden;
}
.cal-header {
  display: flex;
  align-items: center;
  gap: 10px;
  padding-bottom: 14px;
  border-bottom: 1px solid #f0f2f5;
  flex-shrink: 0;
}
.cal-title {
  font-size: 20px;
  font-weight: 700;
  color: #1a2a3a;
  flex: 1;
}
.cal-badge {
  font-size: 12px;
  color: #c8161e;
  background: rgba(200, 22, 30, 0.08);
  padding: 3px 12px;
  border-radius: 12px;
  font-weight: 600;
}
.cal-tabs {
  display: flex;
  gap: 6px;
  padding: 12px 0;
  overflow-x: auto;
  flex-shrink: 0;
}
.cal-tab {
  border: none;
  background: #f5f7fa;
  color: #5a6488;
  font-size: 13px;
  padding: 6px 14px;
  border-radius: 16px;
  cursor: pointer;
  white-space: nowrap;
  transition: all 0.2s;
}
.cal-tab.active {
  background: #c8161e;
  color: #fff;
  font-weight: 600;
}
.cal-list {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding-right: 4px;
}
.cal-list::-webkit-scrollbar { width: 5px; }
.cal-list::-webkit-scrollbar-thumb { background: #d0d5e0; border-radius: 3px; }
.cal-item {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  padding: 14px 16px;
  border-radius: 14px;
  background: #fafbfd;
  cursor: pointer;
  border: 1px solid transparent;
  transition: all 0.25s;
  flex-shrink: 0;
}
.cal-item:hover {
  border-color: rgba(200, 22, 30, 0.15);
  background: #fff;
  box-shadow: 0 2px 12px rgba(26, 43, 95, 0.06);
}
.cal-date {
  display: flex;
  flex-direction: column;
  align-items: center;
  min-width: 48px;
  padding: 6px 4px;
  background: linear-gradient(135deg, #fef1f2 0%, #fde8ea 100%);
  border-radius: 10px;
  border: 1px solid rgba(200, 22, 30, 0.15);
  flex-shrink: 0;
}
.date-day {
  font-size: 20px;
  font-weight: 900;
  color: #c8161e;
  line-height: 1.1;
}
.date-month { font-size: 12px; color: #c8161e; margin-top: 1px; }
.cal-content { flex: 1; min-width: 0; }
.cal-name {
  font-size: 16px;
  font-weight: 700;
  color: #1a2b5f;
  line-height: 1.5;
  margin: 0 0 6px;
  /* 不截断：允许完整换行 */
  white-space: normal;
  word-break: break-word;
  overflow: visible;
  display: block;
}
.cal-meta {
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 13px;
  color: #8899aa;
  flex-wrap: wrap;
}
.cal-region { font-size: 12px; }
.cal-deadline { font-size: 12px; color: #8899aa; }
.cal-deadline b {
  color: #c41e3a;
  font-weight: 700;
  margin-left: 2px;
}
.cal-star {
  border: none;
  background: transparent;
  font-size: 22px;
  line-height: 1;
  color: #c8cede;
  cursor: pointer;
  padding: 2px 4px;
  flex-shrink: 0;
  transition: color 0.2s, transform 0.2s;
}
.cal-star:hover { transform: scale(1.15); color: #f5a623; }
.cal-star.active { color: #f5a623; }
.cal-empty {
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 10px;
  color: #a0bcd0;
  font-size: 14px;
  text-align: center;
  padding: 30px 10px;
}
.empty-icon { font-size: 36px; line-height: 1; }
.cal-empty p { margin: 0; }
.empty-btn {
  border: none;
  background: #c8161e;
  color: #fff;
  font-size: 13px;
  padding: 8px 20px;
  border-radius: 8px;
  cursor: pointer;
}
.cal-modal-mask {
  position: fixed;
  inset: 0;
  background: rgba(0, 0, 0, 0.5);
  z-index: 2000;
  display: flex;
  align-items: center;
  justify-content: center;
}
.cal-modal {
  background: #fff;
  border-radius: 16px;
  width: 90vw;
  max-width: 640px;
  max-height: 80vh;
  display: flex;
  flex-direction: column;
  box-shadow: 0 8px 40px rgba(0, 0, 0, 0.2);
}
.cal-modal-head {
  display: flex;
  align-items: flex-start;
  padding: 22px 24px 14px;
  border-bottom: 1px solid #f0f2f5;
  gap: 12px;
}
.cal-modal-head h2 {
  font-size: 18px;
  color: #1a2b5f;
  margin: 0;
  flex: 1;
  line-height: 1.5;
}
.cal-modal-close {
  border: none;
  background: #f8f9fc;
  border-radius: 8px;
  width: 30px;
  height: 30px;
  font-size: 18px;
  color: #8899aa;
  cursor: pointer;
}
.cal-modal-meta {
  display: flex;
  gap: 12px;
  padding: 12px 24px;
  font-size: 13px;
  color: #5a6488;
  border-bottom: 1px solid #f8f9fc;
}
.cal-modal-body {
  flex: 1;
  overflow-y: auto;
  padding: 18px 24px;
  font-size: 14px;
  line-height: 1.8;
  color: #333;
}
.cal-modal-body.placeholder { color: #a0bcd0; text-align: center; }
.cal-modal-foot {
  display: flex;
  justify-content: flex-end;
  gap: 12px;
  padding: 14px 24px 20px;
  border-top: 1px solid #f0f2f5;
}
.cal-modal-foot a,
.cal-modal-foot button {
  font-size: 13px;
  padding: 8px 18px;
  border-radius: 8px;
  text-decoration: none;
  cursor: pointer;
}
.cal-modal-foot a { background: #eff6ff; color: #3b82f6; }
.cal-modal-foot button { border: none; background: #1a2b5f; color: #fff; }
</style>
