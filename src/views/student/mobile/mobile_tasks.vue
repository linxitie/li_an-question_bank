<!-- 手机端任务列表（v12.1）：每日/随机/周常任务、进度、领取奖励、20:00 提醒开关 -->
<template>
  <div class="page">
    <header class="topbar">
      <button class="back-btn" @click="goBack">←</button>
      <h1 class="title">任务列表</h1>
      <span class="spacer"></span>
    </header>

    <!-- 今日进度环 + 提醒开关 -->
    <section class="overview">
      <div class="ring" :style="{ '--p': dailyPercent }">
        <div class="ring-inner">
          <b>{{ dailyDone }}/{{ dailyTasks.length || 3 }}</b>
          <span>今日完成</span>
        </div>
      </div>
      <div class="overview-main">
        <p class="ov-title">{{ dailyDone >= (dailyTasks.length || 3) ? '今日任务已全部完成' : '完成今日任务，保持节奏' }}</p>
        <p class="ov-sub">
          已连续打卡 {{ checkin?.continuous_days || 0 }} 天 · 今日奖励
          {{ checkin?.today_reward || 0 }} 金币
        </p>
        <label class="remind">
          <input type="checkbox" :checked="remindEnabled" @change="toggleRemind" />
          <span>每日 20:00 提醒（浏览器通知）</span>
        </label>
      </div>
    </section>

    <!-- 每日 / 随机 / 周常 -->
    <nav class="tabs">
      <button
        v-for="tab in tabs"
        :key="tab.key"
        :class="['tab', { active: activeTab === tab.key }]"
        type="button"
        @click="activeTab = tab.key"
      >
        {{ tab.label }}
        <em>{{ tab.items.length }}</em>
      </button>
    </nav>

    <main class="list">
      <div v-for="task in visibleTasks" :key="task.task_id" class="task-card" :class="{ done: task.claimed }">
        <div class="task-head">
          <span class="task-title">{{ task.title }}</span>
          <span class="reward">+{{ task.reward_coins }} 金币</span>
        </div>
        <p v-if="task.description" class="task-desc">{{ task.description }}</p>
        <div class="progress">
          <div class="progress-bar" :style="{ width: task.progressPercent + '%' }"></div>
        </div>
        <div class="task-foot">
          <span class="progress-text">{{ Math.min(task.current, task.threshold) }} / {{ task.threshold }}</span>
          <button v-if="task.claimed" class="btn is-ghost" disabled>已领取</button>
          <button v-else-if="task.current >= task.threshold" class="btn is-primary" @click="claim(task)">领取奖励</button>
          <button v-else class="btn" @click="goPractice">去完成</button>
        </div>
      </div>

      <div v-if="loading" class="state">任务加载中…</div>
      <div v-else-if="error" class="state is-error">{{ error }}</div>
      <div v-else-if="!visibleTasks.length" class="state">当前分组暂无任务，去练几道题就会刷新。</div>
    </main>

    <p class="foot-tip">任务进度由真实做题、签到与阅读自动结算，不需要手动打卡。</p>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue';
import { useRouter } from 'vue-router';
import { ElMessage } from 'element-plus';
import { useGrowthStore } from '@/modules/growth/store';

const router = useRouter();
const growth = useGrowthStore();

const activeTab = ref<'daily' | 'random' | 'weekly'>('daily');
const tabs = computed(() => [
  { key: 'daily' as const, label: '每日任务', items: growth.dailyTasks },
  { key: 'random' as const, label: '随机任务', items: growth.randomTasks },
  { key: 'weekly' as const, label: '周常任务', items: growth.weeklyTasks }
]);

const dailyTasks = computed(() => growth.dailyTasks);
const dailyDone = computed(
  () => dailyTasks.value.filter((t) => t.current >= t.threshold).length
);
const dailyPercent = computed(() => {
  const total = dailyTasks.value.length || 3;
  return Math.round((dailyDone.value / total) * 100);
});
const checkin = computed(() => growth.checkin);
const visibleTasks = computed(() => tabs.value.find((t) => t.key === activeTab.value)?.items || []);
const loading = computed(() => growth.loading);
const error = computed(() => growth.error);

const remindEnabled = ref(false);
const REMIND_KEY = 'la-task-remind';
const NOTIFIED_KEY = 'la-task-notified';
let timer: number | undefined;

const todayKey = () => {
  const d = new Date();
  return `${d.getFullYear()}-${d.getMonth() + 1}-${d.getDate()}`;
};

const maybeNotify = () => {
  if (!remindEnabled.value) return;
  const now = new Date();
  if (now.getHours() < 20) return;
  const key = todayKey();
  if (localStorage.getItem(NOTIFIED_KEY) === key) return;
  const rest = dailyTasks.value.length - dailyDone.value;
  if (rest <= 0) return;
  localStorage.setItem(NOTIFIED_KEY, key);
  if (typeof Notification !== 'undefined' && Notification.permission === 'granted') {
    new Notification('砺安题库 · 任务提醒', {
      body: `今天还有 ${rest} 项任务未完成，去练 20 题就差不多了。`,
      tag: 'la-task-remind'
    });
  }
};

const toggleRemind = async (event: Event) => {
  const checked = (event.target as HTMLInputElement).checked;
  if (checked && typeof Notification !== 'undefined' && Notification.permission === 'default') {
    const permission = await Notification.requestPermission();
    if (permission !== 'granted') {
      ElMessage.info('浏览器未授权通知，提醒会显示在站内收件箱');
    }
  }
  remindEnabled.value = checked;
  localStorage.setItem(REMIND_KEY, checked ? '1' : '0');
};

const claim = async (task: { task_id: number; title: string }) => {
  try {
    const auth = window.__VTJ_AUTH__;
    if (!auth || !auth.apiFetch) throw new Error('未登录');
    const res = await auth.apiFetch(`/api/tasks/${task.task_id}/claim`, { method: 'POST' });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      ElMessage.warning(data.detail || '领取失败，请稍后再试');
      return;
    }
    ElMessage.success(`已领取 ${data.reward_coins || 0} 金币`);
    await growth.load();
  } catch (e) {
    ElMessage.error('领取失败，请检查网络');
  }
};

const goPractice = () => {
  // 任务没有固定题单，统一进入练习中心让用户按考点选择，避免死链
  router.push('/mobile/practice');
};

const goBack = () => router.back();

onMounted(async () => {
  remindEnabled.value = localStorage.getItem(REMIND_KEY) === '1';
  try {
    await growth.load();
  } catch (e) {
    // store 内部已把错误写入 error，这里不重复抛
  }
  maybeNotify();
  timer = window.setInterval(maybeNotify, 60 * 1000);
});

onBeforeUnmount(() => {
  if (timer) window.clearInterval(timer);
});
</script>

<style scoped>
.page {
  min-height: 100vh;
  padding: 0 16px 32px;
  background: #f6f8fb;
  color: #1a2b5f;
}
.topbar {
  display: flex;
  align-items: center;
  gap: 8px;
  height: 52px;
}
.back-btn {
  width: 36px;
  height: 36px;
  border: 0;
  border-radius: 10px;
  background: #fff;
  font-size: 20px;
  color: #1a2b5f;
  cursor: pointer;
}
.title {
  flex: 1;
  margin: 0;
  text-align: center;
  font-size: 17px;
  font-weight: 700;
}
.spacer {
  width: 36px;
}
.overview {
  display: flex;
  gap: 14px;
  align-items: center;
  padding: 16px;
  background: #fff;
  border-radius: 16px;
  box-shadow: 0 2px 8px rgba(15, 23, 42, 0.04);
}
.ring {
  --p: 0;
  width: 76px;
  height: 76px;
  flex: 0 0 auto;
  border-radius: 50%;
  background: conic-gradient(#1a365d calc(var(--p) * 1%), #e8eef7 0);
  display: grid;
  place-items: center;
}
.ring-inner {
  width: 60px;
  height: 60px;
  border-radius: 50%;
  background: #fff;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
}
.ring-inner b {
  font-size: 15px;
}
.ring-inner span {
  font-size: 10px;
  color: #8899aa;
}
.overview-main {
  flex: 1;
  min-width: 0;
}
.ov-title {
  margin: 0 0 4px;
  font-size: 14px;
  font-weight: 600;
}
.ov-sub {
  margin: 0 0 8px;
  font-size: 12px;
  color: #64748b;
}
.remind {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: #475569;
}
.remind input {
  width: 16px;
  height: 16px;
  accent-color: #1a365d;
}
.tabs {
  display: flex;
  gap: 8px;
  margin: 12px 0;
  padding: 4px;
  background: #fff;
  border-radius: 12px;
}
.tab {
  flex: 1;
  border: 0;
  border-radius: 9px;
  padding: 9px 4px;
  background: transparent;
  color: #64748b;
  font-size: 13px;
  cursor: pointer;
}
.tab em {
  font-style: normal;
  margin-left: 3px;
  font-size: 11px;
  color: #94a3b8;
}
.tab.active {
  background: #1a365d;
  color: #fff;
  font-weight: 600;
}
.tab.active em {
  color: #cbd5e1;
}
.list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.task-card {
  padding: 14px;
  background: #fff;
  border-radius: 14px;
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
}
.task-card.done {
  opacity: 0.72;
}
.task-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.task-title {
  font-size: 14px;
  font-weight: 600;
}
.reward {
  flex: 0 0 auto;
  padding: 2px 8px;
  border-radius: 999px;
  background: #fff7ed;
  color: #c2410c;
  font-size: 11px;
}
.task-desc {
  margin: 6px 0 0;
  font-size: 12px;
  color: #64748b;
  line-height: 1.55;
}
.progress {
  height: 6px;
  margin: 10px 0 8px;
  border-radius: 999px;
  background: #eef2f7;
  overflow: hidden;
}
.progress-bar {
  height: 100%;
  border-radius: 999px;
  background: linear-gradient(90deg, #1a365d, #3b82f6);
}
.task-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.progress-text {
  font-size: 12px;
  color: #8899aa;
}
.btn {
  min-height: 32px;
  padding: 0 14px;
  border: 1px solid #cbd5e1;
  border-radius: 999px;
  background: #fff;
  color: #1a365d;
  font-size: 12px;
  cursor: pointer;
}
.btn.is-primary {
  border-color: #c41e3a;
  background: #c41e3a;
  color: #fff;
}
.btn.is-ghost {
  border-color: #e2e8f0;
  background: #f8fafc;
  color: #94a3b8;
  cursor: default;
}
.state {
  padding: 28px 12px;
  text-align: center;
  font-size: 13px;
  color: #8899aa;
  background: #fff;
  border-radius: 14px;
}
.state.is-error {
  color: #b42318;
}
.foot-tip {
  margin: 14px 4px 0;
  font-size: 11px;
  color: #94a3b8;
  text-align: center;
}
@media (max-width: 360px) {
  .page {
    padding: 0 12px 24px;
  }
  .ov-sub {
    font-size: 11px;
  }
  .tab {
    font-size: 12px;
  }
}
</style>
