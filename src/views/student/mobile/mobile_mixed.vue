<template>
  <div class="mx-page">
    <header class="mx-head">
      <button class="mx-back" aria-label="返回" @click="goBack">‹</button>
      <div class="mx-title-wrap">
        <h1>混合练习</h1>
        <p>跨知识点随机组题，一套固定 20 题</p>
      </div>
      <span class="mx-range">本范围 {{ available }} 题</span>
    </header>

    <nav class="mx-subjects" aria-label="科目">
      <button
        v-for="s in subjects"
        :key="s.key"
        class="mx-subject"
        :class="{ 'is-active': s.key === subject }"
        @click="switchSubject(s.key)"
      >
        {{ s.name }}
      </button>
    </nav>

    <section class="mx-card">
      <div class="mx-card-head">
        <h2>选择知识点</h2>
        <span class="mx-picked">已选 {{ selected.length }} 个</span>
      </div>
      <p class="mx-hint">可多选；不选=整个{{ subjectName }}。选中后会合并这些知识点出题。</p>

      <div v-if="loading" class="mx-skeleton">
        <span v-for="n in 6" :key="n" class="mx-skeleton__row"></span>
      </div>
      <div v-else-if="error" class="mx-error">
        <p>{{ error }}</p>
        <button @click="load">重试</button>
      </div>
      <div v-else-if="!items.length" class="mx-empty">该科目暂无可练习的知识点</div>
      <div v-else class="mx-options">
        <button
          v-for="it in items"
          :key="it.id"
          class="mx-chip"
          :class="{ 'is-on': selected.includes(it.id) }"
          :aria-pressed="selected.includes(it.id)"
          @click="toggle(it.id)"
        >
          <span class="mx-chip__name">{{ it.name }}</span>
          <span class="mx-chip__count">{{ it.total_questions }} 题</span>
          <span class="mx-chip__tick" aria-hidden="true">{{ selected.includes(it.id) ? '✓' : '' }}</span>
        </button>
      </div>
    </section>

    <section class="mx-card mx-summary">
      <div class="mx-summary__row">
        <span>已选范围</span>
        <strong>{{ selected.length ? selectedNames.join(' + ') : '整个' + subjectName }}</strong>
      </div>
      <div class="mx-summary__row">
        <span>本套预计</span>
        <strong>20 题 · 约 15 分钟</strong>
      </div>
      <div class="mx-summary__row">
        <span>可用题量</span>
        <strong>{{ available }} 题</strong>
      </div>
      <p v-if="!canStart" class="mx-warn">{{ selected.length ? '所选知识点暂无题目' : '该科目暂无题目' }}</p>
    </section>

    <div class="mx-actions">
      <button class="mx-start" :disabled="!canStart" @click="start">开始混合练习</button>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue';
import { useRoute, useRouter } from 'vue-router';

interface PointNode {
  point_id: number;
  total_questions?: number;
  children?: PointNode[];
}
interface SubCategoryItem {
  id: number;
  name: string;
  total_questions: number;
  knowledge_points?: PointNode[];
}

const route = useRoute();
const router = useRouter();
const subjects = [
  { key: 'xc', name: '行测', subjectId: 1 },
  { key: 'sl', name: '申论', subjectId: 2 },
  { key: 'ga', name: '公安专业', subjectId: 3 }
];
const normalize = (raw: unknown): string => {
  const v = String(raw ?? '').trim();
  if (v === '1') return 'xc';
  if (v === '2') return 'sl';
  if (v === '3') return 'ga';
  return ['xc', 'sl', 'ga'].includes(v) ? v : 'xc';
};

const subject = ref(normalize(route.query.subject));
const items = ref<SubCategoryItem[]>([]);
const selected = ref<number[]>([]);
const loading = ref(true);
const error = ref('');

const subjectId = computed(() => subjects.find(s => s.key === subject.value)?.subjectId || 1);
const subjectName = computed(() => subjects.find(s => s.key === subject.value)?.name || '行测');
const selectedNames = computed(() => items.value.filter(i => selected.value.includes(i.id)).map(i => i.name));
const available = computed(() => {
  const pool = selected.value.length
    ? items.value.filter(i => selected.value.includes(i.id))
    : items.value;
  return pool.reduce((sum, it) => sum + (it.total_questions || 0), 0);
});
const canStart = computed(() => available.value > 0);

const authFetch = (url: string, opts?: any) => {
  const auth = (window as any).__VTJ_AUTH__;
  return auth && auth.apiFetch ? auth.apiFetch(url, opts) : fetch(url, opts);
};

async function load() {
  loading.value = true;
  error.value = '';
  try {
    const res = await authFetch('/api/quick-practice/sub-categories?subjectId=' + subjectId.value);
    const data = await res.json();
    if (!res.ok) throw new Error(data?.detail || '知识点加载失败');
    const list = Array.isArray(data.items) ? data.items : [];
    items.value = list.filter((it: SubCategoryItem) => (it.total_questions || 0) > 0);
    selected.value = selected.value.filter(id => items.value.some(it => it.id === id));
  } catch (e: any) {
    error.value = e?.message || '知识点加载失败，请稍后重试';
    items.value = [];
  } finally {
    loading.value = false;
  }
}

function switchSubject(key: string) {
  if (subject.value === key) return;
  subject.value = key;
  selected.value = [];
  load();
}

function toggle(id: number) {
  selected.value = selected.value.includes(id)
    ? selected.value.filter(v => v !== id)
    : [...selected.value, id];
}

// 把选中的 L2 知识点展开成后端可识别的考点 ID（含 L2 自身，兼容直挂题）
function collectPointIds(): number[] {
  const picked = selected.value.length ? items.value.filter(i => selected.value.includes(i.id)) : items.value;
  const ids: number[] = [];
  picked.forEach(it => {
    (it.knowledge_points || []).forEach(l2 => {
      if (l2.point_id != null) ids.push(l2.point_id);
      (l2.children || []).forEach(l3 => {
        if (l3.point_id != null) ids.push(l3.point_id);
      });
    });
  });
  return Array.from(new Set(ids));
}

function start() {
  const ids = collectPointIds();
  if (!ids.length) return;
  router.push({
    path: '/mobile/answer',
    query: {
      knowledge_point_ids: ids.join(','),
      mode: 'random',
      subjectId: String(subjectId.value)
    }
  });
}

function goBack() {
  if (window.history.length > 1) router.back();
  else router.push('/mobile/practice');
}

onMounted(load);
</script>

<style scoped>
.mx-page { min-height: 100vh; background: #f5f7fb; padding: 0 12px 96px; color: #1a2b4a; }
.mx-head { display: flex; align-items: center; gap: 8px; padding: 14px 2px 10px; }
.mx-back { width: 34px; height: 34px; border: 1px solid #dfe7f2; border-radius: 10px; background: #fff; font-size: 20px; line-height: 1; color: #1a365d; }
.mx-title-wrap { flex: 1; min-width: 0; }
.mx-title-wrap h1 { margin: 0; font-size: 19px; line-height: 1.3; }
.mx-title-wrap p { margin: 3px 0 0; font-size: 12px; color: #7b8aa0; }
.mx-range { flex: none; font-size: 11px; color: #5b6b82; }
.mx-subjects { display: flex; gap: 8px; margin-bottom: 10px; }
.mx-subject { flex: 1; padding: 9px 0; border: 1px solid #dfe7f2; border-radius: 10px; background: #fff; color: #334155; font-size: 13px; font-weight: 600; }
.mx-subject.is-active { background: #1e3a6d; border-color: #1e3a6d; color: #fff; }
.mx-card { background: #fff; border-radius: 14px; padding: 14px; margin-bottom: 10px; box-shadow: 0 2px 10px rgba(23, 43, 77, 0.04); }
.mx-card-head { display: flex; align-items: baseline; justify-content: space-between; }
.mx-card-head h2 { margin: 0; font-size: 15px; }
.mx-picked { font-size: 12px; color: #1d4ed8; }
.mx-hint { margin: 6px 0 12px; font-size: 11px; color: #8493a8; line-height: 1.6; }
.mx-options { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
.mx-chip { display: flex; align-items: center; gap: 6px; min-height: 44px; padding: 8px 10px; border: 1px solid #dfe7f2; border-radius: 10px; background: #fff; text-align: left; }
.mx-chip.is-on { border-color: #1d4ed8; background: #eef4ff; }
.mx-chip__name { flex: 1; min-width: 0; font-size: 12.5px; font-weight: 600; color: #1f2f47; line-height: 1.35; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; word-break: break-all; }
.mx-chip__count { font-size: 11px; color: #8090a6; }
.mx-chip__tick { width: 14px; font-size: 12px; font-weight: 700; color: #1d4ed8; }
.mx-summary__row { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; padding: 7px 0; border-bottom: 1px dashed #eef2f8; font-size: 12px; color: #6b7a90; }
.mx-summary__row:last-of-type { border-bottom: 0; }
.mx-summary__row strong { max-width: 68%; text-align: right; font-size: 13px; color: #1f2f47; font-weight: 700; }
.mx-warn { margin: 6px 0 0; padding: 8px 10px; border-radius: 8px; background: #fffaf0; color: #b45309; font-size: 11px; }
.mx-actions { position: sticky; bottom: 12px; }
.mx-start { width: 100%; min-height: 48px; border: 0; border-radius: 12px; background: #c41e3a; color: #fff; font-size: 15px; font-weight: 700; }
.mx-start:disabled { background: #c7d0dd; color: #fff; }
.mx-skeleton__row { display: block; height: 44px; margin-bottom: 8px; border-radius: 10px; background: linear-gradient(90deg, #f2f5fa 25%, #e9eef6 37%, #f2f5fa 63%); background-size: 400% 100%; animation: mxShimmer 1.2s infinite; }
@keyframes mxShimmer { 0% { background-position: 100% 0; } 100% { background-position: 0 0; } }
.mx-error, .mx-empty { padding: 20px 0; text-align: center; font-size: 13px; color: #7b8aa0; }
.mx-error button { margin-top: 8px; padding: 8px 16px; border-radius: 999px; border: 1px solid #cfdaea; background: #fff; color: #1d4ed8; }
.mx-back:focus-visible, .mx-subject:focus-visible, .mx-chip:focus-visible, .mx-start:focus-visible { outline: 2px solid #1d4ed8; outline-offset: 2px; }
@media (prefers-reduced-motion: reduce) {
  .mx-skeleton__row { animation: none; }
}
@media (max-width: 360px) {
  .mx-options { grid-template-columns: 1fr; }
}
</style>
