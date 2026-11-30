<template>
  <div class="tq-workspace">
    <TeacherNavHeader activeNav="questions" />

    <main class="tq-main">
      <nav class="tq-tabs" aria-label="题目管理分区">
        <button
          v-for="tab in tabs"
          :key="tab.key"
          type="button"
          :class="['tq-tab', { 'is-active': activeKey === tab.key }]"
          @click="go(tab)"
        >
          {{ tab.label }}
          <span v-if="tab.hint" class="tq-tab__hint">{{ tab.hint }}</span>
        </button>
        <a class="tq-guide" href="#/teacher/import-guide" target="_blank" rel="noopener">
          ? 导入格式说明
        </a>
      </nav>

      <div class="tq-body">
        <!-- 默认页签直接嵌入原题库页，避免多一层空子路由；复核/修复走 router-view。 -->
        <TeacherQuestions v-if="activeKey === 'questions'" />
        <router-view v-else />
      </div>
    </main>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import TeacherNavHeader from '$vtj/vue/TeacherNavHeader.vue';
import TeacherQuestions from '$vtj/vue/teacher_questions.vue';

interface WorkspaceTab {
  key: string;
  label: string;
  path: string;
  hint?: string;
}

const tabs: WorkspaceTab[] = [
  { key: 'questions', label: '题库', path: '/teacher/questions' },
  { key: 'review', label: '考点复核', path: '/teacher/questions/review' },
  { key: 'repair', label: '内容修复', path: '/teacher/questions/repair' },
];

const route = useRoute();
const router = useRouter();

// 旧入口 /teacher/point-review 与 /teacher/content-repair 会带 ?tab= 重定向到这里；
// 这里再兜一次，避免历史书签落到默认题库页。
const activeKey = computed(() => {
  if (route.path.endsWith('/review')) return 'review';
  if (route.path.endsWith('/repair')) return 'repair';
  return 'questions';
});

function go(tab: WorkspaceTab): void {
  if (route.path !== tab.path) router.push(tab.path);
}
</script>

<style scoped>
.tq-workspace {
  min-height: 100vh;
  background: #f5f7fb;
}

.tq-main {
  max-width: 1480px;
  margin: 0 auto;
}

.tq-tabs {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 10px 24px 0;
  border-bottom: 1px solid #e5e9f2;
  background: #fff;
}

.tq-tab {
  position: relative;
  padding: 11px 18px 12px;
  border: 0;
  background: transparent;
  color: #5b647a;
  font-size: 14px;
  font-weight: 600;
  cursor: pointer;
}

.tq-tab::after {
  content: '';
  position: absolute;
  left: 16px;
  right: 16px;
  bottom: -1px;
  height: 2px;
  border-radius: 2px;
  background: transparent;
}

.tq-tab.is-active {
  color: #1d4ed8;
}

.tq-tab.is-active::after {
  background: #2563eb;
}

.tq-tab__hint {
  margin-left: 5px;
  color: #98a2b3;
  font-size: 12px;
  font-weight: 400;
}

.tq-guide {
  margin-left: auto;
  padding: 6px 10px;
  border: 1px solid #d6dded;
  border-radius: 999px;
  color: #3563a9;
  font-size: 12px;
  text-decoration: none;
}

.tq-guide:hover,
.tq-guide:focus-visible {
  border-color: #2563eb;
  color: #1d4ed8;
}

.tq-guide:focus-visible {
  outline: 2px solid #2563eb;
  outline-offset: 2px;
}

.tq-body {
  padding: 0;
}

/* 子页各自带 TeacherNavHeader；合并后只保留壳页这一份，避免双导航。 */
.tq-body :deep(.teacher-nav-header) {
  display: none !important;
}
</style>
