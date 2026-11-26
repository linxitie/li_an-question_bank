<template>
  <Teleport to="body">
    <div v-if="open" class="pbu-mask" @click.self="close">
      <section class="pbu" role="dialog" aria-modal="true" aria-label="上传资料">
        <header class="pbu-head">
          <div>
            <b class="pbu-title">上传资料</b>
            <span class="pbu-badge">只进我的资料库</span>
          </div>
          <button class="pbu-x" type="button" aria-label="关闭" @click="close">✕</button>
        </header>

        <div class="pbu-body">
          <div class="pbu-row">
            <span class="pbu-lab">类型</span>
            <div class="pbu-seg">
              <button
                v-for="t in TYPES"
                :key="t.value"
                type="button"
                class="pbu-seg__btn"
                :class="{ on: type === t.value }"
                :disabled="running"
                @click="type = t.value"
              >{{ t.label }}</button>
            </div>
            <span class="pbu-tip">{{ typeHint }}</span>
          </div>

          <div class="pbu-row">
            <span class="pbu-lab">科目</span>
            <div class="pbu-seg">
              <button
                v-for="s in SUBJECTS"
                :key="s.value"
                type="button"
                class="pbu-seg__btn"
                :class="{ on: subject === s.value }"
                :disabled="running"
                @click="subject = s.value"
              >{{ s.label }}</button>
            </div>
          </div>

          <template v-if="type === 'paper'">
            <div class="pbu-row">
              <span class="pbu-lab">用途</span>
              <div class="pbu-seg">
                <button type="button" class="pbu-seg__btn" :class="{ on: paperKind === 'exam' }" :disabled="running" @click="paperKind = 'exam'">考试试卷</button>
                <button type="button" class="pbu-seg__btn" :class="{ on: paperKind === 'material' }" :disabled="running" @click="paperKind = 'material'">资料试卷</button>
              </div>
              <span class="pbu-tip">{{ paperKind === 'exam' ? '会建可作答卷，学生能考' : '只留档，学生只能看原件' }}</span>
            </div>
            <div v-if="paperKind === 'exam'" class="pbu-row">
              <span class="pbu-lab">开考</span>
              <input v-model="examOpenAt" type="datetime-local" class="pbu-input pbu-input--dt" :disabled="running" />
              <span class="pbu-lab pbu-lab--tight">结束</span>
              <input v-model="examCloseAt" type="datetime-local" class="pbu-input pbu-input--dt" :disabled="running" />
              <span class="pbu-tip">留空 = 不限时间</span>
            </div>
          </template>

          <label class="pbu-drop" :class="{ 'has-file': files.length }">
            <input ref="input" type="file" multiple accept=".docx,.doc,.pdf" hidden @change="onPick" />
            <span class="pbu-drop__main">点击选择，或把文件拖到这里（可多选）</span>
            <span class="pbu-drop__sub">
              docx / pdf · 单文件 ≤20MB（PDF ≤60MB）· 一次最多 {{ MAX_FILES }} 个 · 已选 {{ files.length }}
            </span>
          </label>

          <ul v-if="rows.length" class="pbu-rows">
            <li v-for="r in rows" :key="r.key" class="pbu-rowitem" :class="`is-${r.status}`">
              <span class="pbu-rowitem__name" :title="r.name">{{ r.name }}</span>
              <span class="pbu-rowitem__status">{{ statusText(r.status) }}</span>
              <span v-if="r.error" class="pbu-rowitem__err" :title="r.error">{{ r.error }}</span>
            </li>
          </ul>

          <p class="pbu-hint">
            上传后进入「我的专属资料」，<b>别的账号看不到</b>；老师可以把它发布给自己班的学生。
          </p>
          <p v-if="error" class="pbu-error">{{ error }}</p>
        </div>

        <footer class="pbu-foot">
          <span class="pbu-foot__hint">
            {{ running ? `上传中… ${doneCount}/${rows.length}` : `将上传 ${files.length} 个文件` }}
          </span>
          <button class="pbu-btn pbu-btn--ghost" type="button" :disabled="running" @click="close">取消</button>
          <button class="pbu-btn pbu-btn--primary" type="button" :disabled="!files.length || running" @click="start">
            {{ running ? '上传中…' : '开始上传' }}
          </button>
        </footer>
      </section>
    </div>
  </Teleport>
</template>

<script setup lang="ts">
/**
 * 批量上传「我的资料」（2026-11-25，学生/老师通用）
 *
 * 与管理端「导入资料」对齐：选类型 → 选科目 → 多选文件 → 逐条队列上传 → 结果逐行反馈。
 * 差异只有一处：落库口径是 `visibility=private`（只进本人资料库），由 `/api/materials/my/files` 保证。
 * 为什么逐条上传：单条失败不影响其它、能显示每个文件的成败（与管理端同一套交互理由）。
 */
import { computed, reactive, ref, watch } from 'vue';
import { ElMessage } from 'element-plus';
import { uploadPrivateMaterial, type LibrarySubject } from '@/modules/library/api';
import { errorMessage } from '@/utils/apiError';

const props = withDefaults(
  defineProps<{ open: boolean; subject?: LibrarySubject; defaultType?: 'article' | 'lecture' | 'paper' }>(),
  { subject: 'gongzhuan', defaultType: 'lecture' }
);
const emit = defineEmits<{ (e: 'close'): void; (e: 'done', payload: { created: number }): void }>();

const TYPES = [
  { value: 'lecture' as const, label: '讲义', hint: '只留原件，预览时看原件' },
  { value: 'article' as const, label: '文章', hint: '会解析出正文，便于在线阅读' },
  { value: 'paper' as const, label: '试卷', hint: '整卷留档；私卷不进考试页' }
];
const SUBJECTS = [
  { value: 'xingce' as const, label: '行测' },
  { value: 'shenlun' as const, label: '申论' },
  { value: 'gongzhuan' as const, label: '公专' }
];
const MAX_FILES = 50;

const type = ref<'article' | 'lecture' | 'paper'>(props.defaultType);
/** D34/D35：试卷用途与考试时间窗（仅 type=paper 生效） */
const paperKind = ref<'exam' | 'material'>('material');
const examOpenAt = ref('');
const examCloseAt = ref('');
const subject = ref<LibrarySubject>(props.subject);
const files = ref<File[]>([]);
const input = ref<HTMLInputElement | null>(null);
const running = ref(false);
const error = ref('');
type RowStatus = 'waiting' | 'uploading' | 'ok' | 'failed';
const rows = reactive<Array<{ key: string; name: string; status: RowStatus; error: string }>>([]);

const typeHint = computed(() => TYPES.find((t) => t.value === type.value)?.hint || '');
const doneCount = computed(() => rows.filter((r) => r.status === 'ok' || r.status === 'failed').length);

watch(
  () => props.open,
  (v) => {
    if (!v) return;
    subject.value = props.subject;
    type.value = props.defaultType;
    files.value = [];
    paperKind.value = 'material';
    examOpenAt.value = '';
    examCloseAt.value = '';
    rows.splice(0, rows.length);
    error.value = '';
    if (input.value) input.value.value = '';
  }
);

function statusText(s: RowStatus): string {
  return { waiting: '等待', uploading: '上传中', ok: '成功', failed: '失败' }[s];
}

function onPick(e: Event): void {
  const list = Array.from((e.target as HTMLInputElement).files || []);
  const bad = list.filter((f) => !/\.(docx|doc|pdf)$/i.test(f.name));
  if (bad.length) {
    error.value = `只支持 docx / doc / pdf：${bad.map((b) => b.name).join('、')}`;
    return;
  }
  if (list.length > MAX_FILES) {
    error.value = `一次最多 ${MAX_FILES} 个文件，当前选了 ${list.length} 个`;
    return;
  }
  error.value = '';
  files.value = list;
  rows.splice(0, rows.length, ...list.map((f) => ({
    key: `${f.name}_${f.size}_${f.lastModified}`,
    name: f.name,
    status: 'waiting' as RowStatus,
    error: ''
  })));
}

function close(): void {
  if (running.value) return;
  emit('close');
}

async function start(): Promise<void> {
  if (!files.value.length || running.value) return;
  running.value = true;
  let created = 0;
  for (let i = 0; i < files.value.length; i += 1) {
    const f = files.value[i];
    const row = rows[i];
    row.status = 'uploading';
    try {
      await uploadPrivateMaterial({
        file: f,
        subject: subject.value,
        type: type.value,
        title: f.name.replace(/\.[^.]+$/, ''),
        paperKind: type.value === 'paper' ? paperKind.value : undefined,
        examOpenAt: type.value === 'paper' && paperKind.value === 'exam' ? examOpenAt.value : undefined,
        examCloseAt: type.value === 'paper' && paperKind.value === 'exam' ? examCloseAt.value : undefined
      });
      row.status = 'ok';
      created += 1;
    } catch (e) {
      row.status = 'failed';
      row.error = errorMessage(e, '上传失败');
    }
  }
  running.value = false;
  if (created) ElMessage.success(`已上传 ${created} 个文件到「我的专属资料」`);
  emit('done', { created });
  if (!rows.some((r) => r.status === 'failed')) {
    setTimeout(() => emit('close'), 400);
  }
}
</script>

<style scoped>
.pbu-mask {
  position: fixed;
  inset: 0;
  z-index: 3000;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 20px;
  background: rgba(16, 22, 34, 0.45);
}
.pbu {
  width: min(760px, 96vw);
  max-height: 88vh;
  display: flex;
  flex-direction: column;
  background: #fff;
  border-radius: 16px;
  box-shadow: 0 24px 60px rgba(15, 23, 42, 0.32);
  overflow: hidden;
  font-family: var(--app-font, 'Microsoft YaHei', sans-serif);
}
.pbu-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 14px 18px;
  border-bottom: 1px solid var(--app-line, #e6eaf2);
  background: linear-gradient(180deg, #f7f9fc, #fff);
}
.pbu-title {
  font-size: 16px;
  color: var(--app-brand, #1a2b5f);
}
.pbu-badge {
  margin-left: 8px;
  font-size: 11.5px;
  font-weight: 600;
  color: #b45309;
  background: #fff2e3;
  border: 1px solid #f3d3ab;
  border-radius: 6px;
  padding: 1px 7px;
}
.pbu-x {
  border: 0;
  background: none;
  font-size: 15px;
  color: var(--app-text-weak, #6b7387);
  cursor: pointer;
}
.pbu-body {
  padding: 14px 18px 6px;
  overflow: auto;
}
.pbu-row {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 12px;
  flex-wrap: wrap;
}
.pbu-lab {
  width: 42px;
  flex: none;
  font-size: 13px;
  color: var(--app-text-sub, #5f6b80);
}
.pbu-seg {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}
.pbu-seg__btn {
  padding: 6px 16px;
  border: 1px solid var(--app-line, #e6eaf2);
  border-radius: 999px;
  background: #fff;
  color: var(--app-text-sub, #5f6b80);
  font-size: 13px;
  cursor: pointer;
}
.pbu-seg__btn.on {
  background: var(--app-brand, #1a2b5f);
  border-color: var(--app-brand, #1a2b5f);
  color: #fff;
}
.pbu-tip {
  font-size: 12px;
  color: var(--app-text-weak, #6b7387);
}
.pbu-drop {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 4px;
  min-height: 96px;
  border: 1.5px dashed #cbd5e1;
  border-radius: 12px;
  background: #fbfcff;
  cursor: pointer;
  margin-bottom: 10px;
}
.pbu-drop.has-file {
  border-style: solid;
  border-color: var(--app-brand-line, #d5deec);
  background: #f4f8ff;
}
.pbu-drop__main {
  font-size: 13.5px;
  color: var(--app-text, #1a2030);
}
.pbu-drop__sub {
  font-size: 11.5px;
  color: var(--app-text-weak, #6b7387);
}
.pbu-rows {
  list-style: none;
  margin: 0 0 8px;
  padding: 0;
  max-height: 220px;
  overflow: auto;
}
.pbu-rowitem {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 7px 10px;
  border: 1px solid var(--app-line, #e6eaf2);
  border-radius: 9px;
  margin-bottom: 6px;
  font-size: 12.5px;
}
.pbu-rowitem.is-ok {
  border-color: #bfe6cf;
  background: #f6fdf9;
}
.pbu-rowitem.is-failed {
  border-color: #f5c2b6;
  background: #fff7f4;
}
.pbu-rowitem__name {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--app-text, #1a2030);
}
.pbu-rowitem__status {
  flex: none;
  color: var(--app-text-sub, #5f6b80);
}
.pbu-rowitem__err {
  flex: 1 1 160px;
  color: var(--app-danger, #c2410c);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.pbu-input--dt {
  flex: 0 1 190px;
  height: 34px;
  padding: 0 10px;
  border: 1px solid var(--app-line, #e6eaf2);
  border-radius: 9px;
  font-size: 12.5px;
}
.pbu-lab--tight {
  width: auto;
}
.pbu-hint {
  margin: 4px 0 8px;
  font-size: 12px;
  line-height: 1.7;
  color: var(--app-text-sub, #5f6b80);
}
.pbu-error {
  margin: 0 0 8px;
  font-size: 12.5px;
  color: var(--app-danger, #c2410c);
}
.pbu-foot {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 12px 18px 16px;
  border-top: 1px solid var(--app-line, #e6eaf2);
}
.pbu-foot__hint {
  flex: 1;
  font-size: 12px;
  color: var(--app-text-weak, #6b7387);
}
.pbu-btn {
  height: 36px;
  padding: 0 18px;
  border-radius: 10px;
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
}
.pbu-btn--ghost {
  border: 1px solid var(--app-line, #e6eaf2);
  background: #fff;
  color: var(--app-text-sub, #5f6b80);
}
.pbu-btn--primary {
  border: 0;
  background: var(--app-brand, #1a2b5f);
  color: #fff;
}
.pbu-btn:disabled {
  opacity: 0.55;
  cursor: default;
}
</style>
