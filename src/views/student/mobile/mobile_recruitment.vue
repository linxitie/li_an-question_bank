<template>
  <div class="page">
    <header class="topbar">
      <button class="back-btn" @click="goBack" aria-label="返回">←</button>
      <h1 class="title">资料</h1>
      <span class="spacer"></span>
    </header>

    <!-- 资料一级切换：备考资料 / 招考信息 -->
    <div class="mode-tabs">
      <div class="mode-tab" @click="goMaterials">备考资料</div>
      <div class="mode-tab active">招考信息</div>
    </div>

    <!-- 分类 Tab -->
    <div class="tabs">
      <div
        v-for="cat in categories"
        :key="cat"
        :class="['tab', { active: activeCat === cat }]"
        @click="activeCat = cat">
        {{ cat }}
      </div>
    </div>

    <router-link :to="radarPath" class="radar-link">
      进入警考雷达 · 岗位表 →
    </router-link>

    <main class="list">
      <div
        v-for="item in currentItems"
        :key="item.id"
        class="card"
        @click="toggleDetail(item)">
        <div class="r-title">{{ item.title }}</div>
        <div class="r-meta">
          <span class="status" :style="{ color: item.status_color }">{{
            item.status_label || item.tag
          }}</span>
          <span v-if="item.region" class="region">{{ item.region }}</span>
          <span v-if="item.registration_end" class="date"
            >截止 {{ item.registration_end }}</span
          >
        </div>
        <div v-if="expandedId === item.id" class="detail" @click.stop>
          <div
            class="detail-content"
            v-html="
              renderContent(item.content_html || item.content || '')
            "></div>
          <div v-if="item.contact_info" class="contact">
            联系电话：{{ item.contact_info }}
          </div>
          <a
            v-if="item.source_url || item.url"
            :href="item.source_url || item.url"
            target="_blank"
            rel="noopener"
            class="origin-link"
            >查看原文</a
          >
          <div v-else class="source-invalid">
            ⚠️ 原文链接已失效。来源官网：{{ item.source_name || item.organization || '未知' }}，
            发布时间：{{ item.publish_time || item.publish_date || item.create_time || '未知' }}
          </div>
        </div>
      </div>
      <div v-if="!currentItems.length && !loading" class="empty">
        该分类暂无招考信息
      </div>
      <div v-if="loading" class="empty">加载中...</div>
    </main>
    <MobileTabBar v-if="isMobile" active="materials" />
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted, onBeforeUnmount } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import { storeToRefs } from 'pinia';
import { renderQuestionContent } from '@/utils/questionRender';
import { createRecruitmentRefresher } from '@/utils/recruitmentRefresh';
import { useRecruitmentStore } from '@/modules/recruitment/store';
import MobileTabBar from '@/components/mobile/MobileTabBar.vue';

const router = useRouter();
const route = useRoute();
const devicePrefix = computed(() =>
  route.path.startsWith('/tablet') ? '/tablet' : '/mobile'
);
const radarPath = computed(() => `${devicePrefix.value}/recruitment/radar`);
const isMobile = computed(() => devicePrefix.value === '/mobile');
const goMaterials = () => router.push(`${devicePrefix.value}/materials`);
const recruitmentStore = useRecruitmentStore();

// 招聘正文来自服务端 HTML，此前直接 v-html 输出，缺少白名单清洗。
// 统一收敛到 questionRender 的单一真源。
const renderContent = (text: string) => renderQuestionContent(text);

// 列表 / 分类 / 加载态统一由 recruitment 域 store 提供
const { categories, currentItems, loading } = storeToRefs(recruitmentStore);
// 分类 Tab 沿用 activeCat 命名；写入走 store.setCategory（本地筛选，不重新请求）
const activeCat = computed({
  get: () => recruitmentStore.activeCategory,
  set: (value: string) => recruitmentStore.setCategory(value)
});
const expandedId = ref<number | null>(null);

const goBack = () => {
  if (window.history.length > 1) router.back();
  else router.push(`${devicePrefix.value}/home`);
};

const toggleDetail = (item: any) => {
  expandedId.value = expandedId.value === item.id ? null : item.id;
};

const fetchRecruitment = async (ctx?: any) => {
  // ctx 由统一刷新内核提供：signal 取消过期请求，ts 破缓存（招考每日更新，须禁缓存）
  await recruitmentStore.load({
    limit: 20,
    signal: ctx?.signal,
    ts: ctx?.ts
  });
};

// 统一刷新内核：首屏 + 后端广播 + 可见性/聚焦 + 跨日 + 15 分钟轮询 + 登录态 + 手动
let refresher: any = null;
onMounted(() => {
  refresher = createRecruitmentRefresher({
    fetchFn: (ctx: any) => fetchRecruitment(ctx),
    pollMs: 15 * 60 * 1000
  });
});
onBeforeUnmount(() => {
  if (refresher) {
    refresher.destroy();
    refresher = null;
  }
});
</script>

<style scoped>
.page {
  padding-bottom: 72px;
  min-height: 100vh;
  background: #f5f7fa;
  font-family: 'PingFang SC', 'Microsoft YaHei', 'Noto Sans SC', sans-serif;
  display: flex;
  flex-direction: column;
}
.mode-tabs {
  display: flex;
  gap: 8px;
  padding: 10px 12px 0;
  background: #fff;
}
.mode-tab {
  flex: 1;
  text-align: center;
  padding: 8px 0;
  font-size: 14px;
  color: #5a6488;
  border-bottom: 2px solid transparent;
  cursor: pointer;
}
.mode-tab.active {
  color: #1a2b5f;
  font-weight: 700;
  border-bottom-color: #1a2b5f;
}
.topbar {
  height: 48px;
  background: #fff;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 12px;
  border-bottom: 1px solid #e8ecf1;
}
.back-btn {
  background: none;
  border: none;
  font-size: 22px;
  color: #1a2b5f;
  cursor: pointer;
  padding: 4px 8px;
}
.title {
  font-size: 16px;
  font-weight: 600;
  color: #1a2b5f;
  margin: 0;
}
.spacer {
  width: 32px;
}
.tabs {
  display: flex;
  gap: 8px;
  padding: 10px 12px;
  background: #fff;
  border-bottom: 1px solid #f0f2f5;
  overflow-x: auto;
  white-space: nowrap;
}
.tab {
  flex-shrink: 0;
  padding: 7px 14px;
  border-radius: 18px;
  font-size: 13px;
  color: #5a6488;
  background: #f0f3f7;
  cursor: pointer;
}
.tab.active {
  background: #1a2b5f;
  color: #fff;
}
.radar-link {
  display: block;
  margin: 10px 12px 0;
  padding: 10px 12px;
  border-radius: 9px;
  background: #eef6f1;
  color: #2f5d50;
  font-size: 13px;
  font-weight: 600;
  text-decoration: none;
}
.list {
  flex: 1;
  padding: 12px;
}
.card {
  background: #fff;
  border-radius: 12px;
  padding: 16px;
  margin-bottom: 12px;
  box-shadow: 0 2px 8px rgba(26, 54, 95, 0.04);
  cursor: pointer;
}
.r-title {
  font-size: 15px;
  font-weight: 600;
  color: #1a2b5f;
  line-height: 1.5;
  margin-bottom: 8px;
}
.r-meta {
  display: flex;
  gap: 8px;
  align-items: center;
  flex-wrap: wrap;
}
.status {
  font-size: 12px;
  font-weight: 600;
}
.region,
.date {
  font-size: 12px;
  color: #8899aa;
}
.detail {
  margin-top: 12px;
  padding-top: 12px;
  border-top: 1px solid #f0f2f5;
}
.detail-content :deep(p) {
  font-size: 14px;
  line-height: 1.7;
  color: #1a2a3a;
  margin-bottom: 10px;
}
.detail-content {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.source-invalid {
  margin-top: 10px;
  padding: 9px 10px;
  border-radius: 7px;
  background: #fff7e8;
  color: #9a6226;
  font-size: 12px;
  line-height: 1.6;
}
.contact {
  font-size: 13px;
  color: #5a6488;
  margin-top: 8px;
}
.origin-link {
  display: inline-block;
  margin-top: 10px;
  font-size: 13px;
  color: #1a2b5f;
  text-decoration: none;
}
.empty {
  text-align: center;
  color: #8899aa;
  padding: 40px 0;
}
</style>
