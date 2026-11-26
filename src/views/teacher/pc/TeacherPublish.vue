<template>
  <div class="tp-page">
    <header class="tp-head">
      <div>
        <h1>发布资料</h1>
        <p class="tp-sub">把「我的资料」发给学生：可发给全体、指定班级，或按班级筛人后勾选具体学生。</p>
      </div>
      <router-link class="tp-back" to="/teacher/materials">← 返回我的资料</router-link>
    </header>

    <div class="tp-grid">
      <!-- 左：选资料 -->
      <section class="tp-panel">
        <h2 class="tp-panel__title">选择资料<span class="tp-panel__hint">可多选；也可先上传本地文件</span></h2>
        <button class="tp-btn tp-btn--line tp-upload" type="button" @click="batchOpen = true">＋ 上传资料</button>
        <p v-if="loadingMine" class="tp-state">加载中…</p>
        <p v-else-if="!mine.length" class="tp-state">还没有资料，先去「我的资料」上传。</p>
        <ul v-else class="tp-list">
          <li v-for="m in mine" :key="m.id" class="tp-list__item" :class="{ on: materialIds.includes(m.id) }">
            <input type="checkbox" :checked="materialIds.includes(m.id)" @change="toggleMaterial(m.id)" />
            <span class="tp-list__tag">{{ typeLabel(m.type) }}</span>
            <span class="tp-list__title" :title="m.title">{{ m.title }}</span>
          </li>
        </ul>
      </section>

      <!-- 右：选范围 -->
      <section class="tp-panel">
        <div class="tp-scopes">
          <label v-for="s in SCOPES" :key="s.value" class="tp-scope" :class="{ on: scope === s.value }">
            <input v-model="scope" type="radio" :value="s.value" />
            <span><b>{{ s.label }}</b><em>{{ s.hint }}</em></span>
          </label>
        </div>

        <template v-if="scope === 'class'">
          <p class="tp-label">选择班级（可多选）</p>
          <p v-if="!classes.length" class="tp-state">还没有班级，先去「班级管理」建班。</p>
          <label v-for="c in classes" :key="c.class_id" class="tp-check">
            <input v-model="classIds" type="checkbox" :value="c.class_id" />
            <span>{{ c.class_name }}</span>
            <em>{{ c.student_count }} 人</em>
          </label>
        </template>

        <template v-if="scope === 'user'">
          <div class="tp-filter">
            <select v-model="filterClass" class="tp-select" @change="loadStudents">
              <option :value="0">全部班级</option>
              <option v-for="c in classes" :key="c.class_id" :value="c.class_id">{{ c.class_name }}</option>
            </select>
            <input v-model="studentKeyword" class="tp-input" placeholder="搜用户名 / 学号" @keyup.enter="loadStudents" />
            <button class="tp-btn tp-btn--line" type="button" @click="loadStudents">筛选</button>
          </div>
          <p v-if="loadingStudents" class="tp-state">加载中…</p>
          <div v-else class="tp-students">
            <label v-for="stu in students" :key="stu.user_id" class="tp-check">
              <input v-model="userIds" type="checkbox" :value="stu.user_id" />
              <span>{{ stu.nickname || stu.username }}</span>
              <em>{{ stu.class_name || '未分班' }}</em>
            </label>
            <p v-if="!students.length" class="tp-state">没有匹配的学生</p>
          </div>
          <p class="tp-hint">已选 {{ userIds.length }} 名学生</p>
        </template>

        <div class="tp-note">
          <div class="tp-window">
            <span class="tp-window__lab">开考时间</span>
            <input v-model="winStart" type="datetime-local" class="tp-input tp-input--dt" />
            <span class="tp-window__lab">结束时间</span>
            <input v-model="winEnd" type="datetime-local" class="tp-input tp-input--dt" />
            <span class="tp-hint">选填；只对试卷生效，会写进可作答卷</span>
          </div>
          <input v-model="note" class="tp-input tp-input--wide" placeholder="给同学留一句话（可选）" />
        </div>

        <p v-if="error" class="tp-error">{{ error }}</p>
        <div class="tp-submit">
          <span class="tp-submit__summary">{{ summary }}</span>
          <button class="tp-btn tp-btn--primary" type="button" :disabled="!canSubmit || busy" @click="submit">
            {{ busy ? '发布中…' : '发布' }}
          </button>
        </div>
      </section>
    </div>

    <!-- 最近发布 -->
    <section class="tp-panel tp-panel--wide">
      <h2 class="tp-panel__title">最近发布</h2>
      <p v-if="!records.length" class="tp-state">还没有发布记录。</p>
      <table v-else class="tp-table">
        <thead>
          <tr><th>资料</th><th>对象</th><th>时间</th><th>状态</th><th>操作</th></tr>
        </thead>
        <tbody>
          <tr v-for="r in records" :key="r.publish_id">
            <td :title="r.title">{{ r.title }}</td>
            <td>{{ targetLabel(r) }}</td>
            <td>{{ r.created_at || '—' }}</td>
            <td>
              <span :class="['tp-badge', r.revoked ? 'is-off' : 'is-on']">{{ r.revoked ? '已撤销' : '进行中' }}</span>
            </td>
            <td>
              <button v-if="!r.revoked" class="tp-btn tp-btn--mini" type="button" @click="revoke(r)">撤销</button>
              <span v-else class="tp-hint">—</span>
            </td>
          </tr>
        </tbody>
      </table>
    </section>

    <PrivateBatchUpload
      :open="batchOpen"
      :subject="'gongzhuan'"
      @close="batchOpen = false"
      @done="onUploaded"
    />
  </div>
</template>

<script setup lang="ts">
/**
 * 独立「发布资料」页（2026-11-25，D30 决议）
 *
 * 为什么单独一页而不是弹窗：老师要"选资料 + 选班级 + 按班筛人勾选"，弹窗里做会挤成一团；
 * 而且发布是低频重操作，值得一个可回看的页面（底部带发布记录与撤销）。
 */
import { computed, onMounted, ref } from 'vue';

import { ElMessage } from 'element-plus';
import {
  fetchLibraryList,
  fetchMyPublishes,
  fetchTeacherClasses,
  fetchTeacherStudents,
  publishMaterial,
  revokePublish,
  type LibraryMaterial,
  type MyPublishItem,
  type TeacherClassItem,
  type TeacherStudentItem
} from '@/modules/library/api';
import PrivateBatchUpload from '@/components/materials/PrivateBatchUpload.vue';
import { errorMessage } from '@/utils/apiError';


const SCOPES = [
  { value: 'all' as const, label: '全体学生', hint: '所有学生都能看到' },
  { value: 'class' as const, label: '指定班级', hint: '选一个或多个班' },
  { value: 'user' as const, label: '指定学生', hint: '按班筛人后勾选' }
];
const SUBJECTS = ['xingce', 'shenlun', 'gongzhuan'] as const;

const mine = ref<LibraryMaterial[]>([]);
const loadingMine = ref(false);
const materialIds = ref<number[]>([]);
const batchOpen = ref(false);
const scope = ref<'all' | 'class' | 'user'>('all');
const classes = ref<TeacherClassItem[]>([]);
const classIds = ref<number[]>([]);
const students = ref<TeacherStudentItem[]>([]);
const userIds = ref<number[]>([]);
const filterClass = ref(0);
const studentKeyword = ref('');
const loadingStudents = ref(false);
const note = ref('');
/** D35：发布时设置开考/结束时间（写进可作答卷，覆盖上传时的窗口） */
const winStart = ref('');
const winEnd = ref('');
const busy = ref(false);
const error = ref('');
const records = ref<MyPublishItem[]>([]);

const typeLabel = (t: string) =>
  ({ article: '文章', lecture: '讲义', paper: '试卷', card: '卡片' } as Record<string, string>)[t] || '资料';

const currentMaterial = computed(() => currentMaterials.value[0] || null);
const currentMaterials = computed(() => mine.value.filter((m) => materialIds.value.includes(m.id)));

function toggleMaterial(id: number): void {
  materialIds.value = materialIds.value.includes(id)
    ? materialIds.value.filter((x) => x !== id)
    : [...materialIds.value, id];
}
const canSubmit = computed(() => {
  if (!materialIds.value.length) return false;
  if (scope.value === 'all') return true;
  if (scope.value === 'class') return classIds.value.length > 0;
  return userIds.value.length > 0;
});
const summary = computed(() => {
  const n = currentMaterials.value.length;
  if (!n) return '先勾选资料，或点「＋ 上传资料」从本地上传';
  if (scope.value === 'all') return `将发布 ${n} 份资料给全体学生`;
  if (scope.value === 'class') return `将发布 ${n} 份资料给 ${classIds.value.length} 个班级`;
  return `将发布 ${n} 份资料给 ${userIds.value.length} 名学生`;
});

async function loadMine(): Promise<void> {
  loadingMine.value = true;
  try {
    const all: LibraryMaterial[] = [];
    for (const s of SUBJECTS) {
      try {
        const res = await fetchLibraryList({ subject: s, scope: 'mine', pageSize: 50 });
        all.push(...(res.items || []));
      } catch {
        /* 单科失败不阻断 */
      }
    }
    mine.value = all;
    materialIds.value = materialIds.value.filter((id) => all.some((m) => m.id === id));
  } finally {
    loadingMine.value = false;
  }
}

async function loadClasses(): Promise<void> {
  try {
    const res = await fetchTeacherClasses();
    classes.value = res.items || [];
  } catch (e) {
    console.warn('[Publish] 班级加载失败', e);
  }
}

async function loadStudents(): Promise<void> {
  loadingStudents.value = true;
  try {
    const res = await fetchTeacherStudents({
      classId: filterClass.value || undefined,
      keyword: studentKeyword.value.trim() || undefined
    });
    students.value = res.items || [];
  } catch (e) {
    console.warn('[Publish] 学生加载失败', e);
  } finally {
    loadingStudents.value = false;
  }
}

async function loadRecords(): Promise<void> {
  try {
    const res = await fetchMyPublishes();
    records.value = res.items || [];
  } catch (e) {
    console.warn('[Publish] 记录加载失败', e);
  }
}

function targetLabel(r: MyPublishItem): string {
  if (r.target_type === 'all') return '全体学生';
  if (r.target_type === 'class') {
    const c = classes.value.find((x) => x.class_id === r.target_id);
    return c ? c.class_name : `班级 #${r.target_id}`;
  }
  return `学生 #${r.target_id}`;
}

async function submit(): Promise<void> {
  if (!materialIds.value.length || !canSubmit.value || busy.value) return;
  busy.value = true;
  error.value = '';
  try {
    for (const mid of materialIds.value) {
      if (scope.value === 'all') {
        await publishMaterial({ materialId: mid, targetType: 'all', note: note.value, startAt: winStart.value, endAt: winEnd.value });
      } else if (scope.value === 'class') {
        for (const cid of classIds.value) {
          await publishMaterial({ materialId: mid, targetType: 'class', targetId: cid, note: note.value, startAt: winStart.value, endAt: winEnd.value });
        }
      } else {
        for (const uid of userIds.value) {
          await publishMaterial({ materialId: mid, targetType: 'user', targetId: uid, note: note.value, startAt: winStart.value, endAt: winEnd.value });
        }
      }
    }
    ElMessage.success('已发布，学生端「老师分享给我的」里能看到');
    note.value = '';
    await loadRecords();
  } catch (e) {
    error.value = errorMessage(e, '发布失败');
  } finally {
    busy.value = false;
  }
}

async function revoke(r: MyPublishItem): Promise<void> {
  try {
    await revokePublish(r.publish_id);
    ElMessage.success('已撤销');
    await loadRecords();
  } catch (e) {
    ElMessage.error(errorMessage(e, '撤销失败'));
  }
}

async function onUploaded(payload: { created: number }): Promise<void> {
  batchOpen.value = false;
  const before = new Set(materialIds.value);
  await loadMine();
  // 新上传的资料自动勾选上，形成"本地上传 + 系统内资料"的组合同步发布
  materialIds.value = Array.from(new Set([...before, ...mine.value.slice(0, payload.created || 0).map((m) => m.id)]));
  ElMessage.success('已加入待发布列表，继续选人后点「发布」');
}

onMounted(async () => {
  await Promise.all([loadMine(), loadClasses(), loadStudents(), loadRecords()]);
});
</script>

<style scoped>
.tp-page {
  max-width: 1180px;
  margin: 0 auto;
  padding: 22px 20px 48px;
  font-family: var(--app-font, 'Microsoft YaHei', sans-serif);
}
.tp-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 16px;
  flex-wrap: wrap;
}
.tp-head h1 {
  margin: 0 0 6px;
  font-size: 20px;
  color: var(--app-brand, #1a2b5f);
}
.tp-sub {
  margin: 0;
  font-size: 12.5px;
  color: var(--app-text-sub, #5f6b80);
}
.tp-back {
  font-size: 13px;
  color: var(--app-strong, #2c58be);
  text-decoration: none;
}
.tp-grid {
  display: grid;
  grid-template-columns: 1fr 1.15fr;
  gap: 16px;
  margin: 16px 0;
}
.tp-panel {
  background: #fff;
  border: 1px solid var(--app-line, #e6eaf2);
  border-radius: 14px;
  box-shadow: var(--app-shadow-card, 0 2px 12px rgba(16, 42, 71, 0.06));
  padding: 14px 16px 16px;
}
.tp-panel--wide {
  margin-top: 6px;
}
.tp-panel__title {
  margin: 0 0 10px;
  font-size: 13.5px;
  font-weight: 700;
  color: var(--app-text-mid, #2b3244);
}
.tp-panel__hint {
  margin-left: 8px;
  font-weight: 400;
  font-size: 11.5px;
  color: var(--app-text-weak, #6b7387);
}
.tp-upload {
  width: 100%;
  justify-content: center;
  margin-bottom: 10px;
}
.tp-state {
  margin: 8px 0;
  font-size: 12.5px;
  color: var(--app-text-sub, #5f6b80);
}
.tp-list {
  list-style: none;
  margin: 0;
  padding: 0;
  max-height: 360px;
  overflow: auto;
}
.tp-list__item {
  display: flex;
  gap: 8px;
  align-items: center;
  padding: 9px 10px;
  border: 1px solid var(--app-line, #e6eaf2);
  border-radius: 10px;
  margin-bottom: 8px;
  cursor: pointer;
}
.tp-list__item.on {
  border-color: var(--app-brand, #1a2b5f);
  background: #f5f8ff;
}
.tp-list__tag {
  flex: none;
  font-size: 11.5px;
  color: var(--app-brand, #1a2b5f);
  background: var(--app-brand-weak, #eef2f9);
  border-radius: 6px;
  padding: 1px 7px;
}
.tp-list__title {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 13px;
  color: var(--app-text, #1a2030);
}
.tp-scopes {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 12px;
}
.tp-scope {
  flex: 1 1 150px;
  display: flex;
  gap: 8px;
  align-items: flex-start;
  padding: 9px 11px;
  border: 1px solid var(--app-line, #e6eaf2);
  border-radius: 10px;
  cursor: pointer;
}
.tp-scope.on {
  border-color: var(--app-brand, #1a2b5f);
  background: #f5f8ff;
}
.tp-scope b {
  display: block;
  font-size: 12.5px;
  color: var(--app-text, #1a2030);
}
.tp-scope em {
  font-style: normal;
  font-size: 11px;
  color: var(--app-text-weak, #6b7387);
}
.tp-label {
  margin: 6px 0 6px;
  font-size: 12px;
  font-weight: 700;
  color: var(--app-text-sub, #5f6b80);
}
.tp-check {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 7px 10px;
  border: 1px solid var(--app-line, #e6eaf2);
  border-radius: 9px;
  margin-bottom: 6px;
  font-size: 12.5px;
  color: var(--app-text, #1a2030);
  cursor: pointer;
}
.tp-check em {
  margin-left: auto;
  font-style: normal;
  font-size: 11.5px;
  color: var(--app-text-weak, #6b7387);
}
.tp-filter {
  display: flex;
  gap: 8px;
  margin-bottom: 8px;
  flex-wrap: wrap;
}
.tp-select,
.tp-input {
  height: 34px;
  padding: 0 10px;
  border: 1px solid var(--app-line, #e6eaf2);
  border-radius: 9px;
  font-size: 12.5px;
  outline: none;
}
.tp-input {
  flex: 1;
  min-width: 120px;
}
.tp-input--wide {
  width: 100%;
  margin-top: 10px;
}
.tp-students {
  max-height: 220px;
  overflow: auto;
}
.tp-hint {
  margin: 6px 0 0;
  font-size: 12px;
  color: var(--app-text-weak, #6b7387);
}
.tp-note {
  margin-top: 8px;
}
.tp-window {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 8px;
}
.tp-window__lab {
  font-size: 12px;
  color: var(--app-text-sub, #5f6b80);
}
.tp-input--dt {
  flex: 0 1 180px;
  height: 34px;
}
.tp-error {
  margin: 8px 0 0;
  font-size: 12.5px;
  color: var(--app-danger, #c2410c);
}
.tp-submit {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-top: 12px;
}
.tp-submit__summary {
  flex: 1;
  font-size: 12px;
  color: var(--app-text-sub, #5f6b80);
}
.tp-btn {
  height: 36px;
  padding: 0 18px;
  border: 1px solid var(--app-line, #e6eaf2);
  border-radius: 10px;
  background: #fff;
  color: var(--app-text, #1a2030);
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
}
.tp-btn--primary {
  background: var(--app-brand, #1a2b5f);
  border-color: var(--app-brand, #1a2b5f);
  color: #fff;
}
.tp-btn--mini {
  height: 28px;
  padding: 0 12px;
  font-size: 12px;
}
.tp-btn:disabled {
  opacity: 0.55;
  cursor: default;
}
.tp-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12.5px;
}
.tp-table th,
.tp-table td {
  border-bottom: 1px solid var(--app-line-soft, #eef1f7);
  padding: 8px 10px;
  text-align: left;
  color: var(--app-text-sub, #5f6b80);
  max-width: 320px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.tp-table th {
  background: #f7f9fc;
  color: var(--app-text, #1a2030);
}
.tp-badge {
  font-size: 11.5px;
  border-radius: 6px;
  padding: 1px 7px;
}
.tp-badge.is-on {
  color: var(--app-ok, #0f7a4d);
  background: #eaf7f0;
}
.tp-badge.is-off {
  color: var(--app-text-weak, #6b7387);
  background: #f0f2f8;
}
@media (max-width: 900px) {
  .tp-grid {
    grid-template-columns: 1fr;
  }
}
</style>
