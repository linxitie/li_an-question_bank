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
                v-for="s in subjectOptions"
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
            <!-- 需求2（2026-11-26）：学生自建考试卷一律不限时间、不限次数，去掉时间选择 -->
            <div v-if="paperKind === 'exam'" class="pbu-row">
              <span class="pbu-lab">答案</span>
              <label class="pbu-answer">
                <input type="file" accept=".docx,.pdf" hidden @change="onPickAnswer" :disabled="running" />
                <span>{{ answerFile ? answerFile.name : '上传答案（必填，docx / pdf）' }}</span>
              </label>
              <span class="pbu-tip">{{ answerFile ? '已选答案，上传后自动解析建卷' : '没有答案无法判分，未上传不允许提交' }}</span>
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
            <li v-for="r in rows" :key="r.key" class="pbu-rowitem" :class="[`is-${r.status}`, { 'is-warn': r.warn }]">
              <span class="pbu-rowitem__name" :title="r.name">{{ r.name }}</span>
              <span class="pbu-rowitem__status">{{ statusText(r.status) }}</span>
              <span v-if="r.error" class="pbu-rowitem__err" :title="r.error">{{ r.error }}</span>
            <!-- D86（2026-11-27）：被「答案覆盖率」拦下时，给一个一键出口 —— 用同一批文件改传「资料试卷」 -->
            <button
              v-if="r.canRetryAsMaterial"
              class="pbu-retry-material"
              type="button"
              :disabled="running"
              title="这份卷的答案不完整，学生考不了；改传成「资料试卷」（只留档、不建卷）即可保存这本题本"
              @click="retryAsMaterial"
            >改传为资料试卷</button>
            </li>
          </ul>

          <p class="pbu-hint">
            上传后进入「我的专属资料」，<b>别的账号看不到</b>；老师可以把它发布给自己班的学生。
          </p>
          <!-- D79（2026-11-27）：原工具条上的「解析试卷建卷」与「上传资料」功能重叠约 80%，
               收敛为这里的次要链接：想逐题改答案/删错题走它；日常一步建卷仍走上传。 -->
          <p class="pbu-more">
            <a class="pbu-more__link" @click="emit('open-parse')">解析效果不理想？逐题确认后再建卷 →</a>
            <span class="pbu-more__tip">（三步：选题本+答案 → 逐题确认 → 建卷，可补答案、可删错题）</span>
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
import { isExamPaperSubject } from '@/utils/examPaperSubjects';

const props = withDefaults(
  defineProps<{ open: boolean; subject?: LibrarySubject; defaultType?: 'article' | 'lecture' | 'paper' }>(),
  { subject: 'gongzhuan', defaultType: 'lecture' }
);
const emit = defineEmits<{
  (e: 'close'): void;
  (e: 'done', payload: { created: number }): void;
  /** D79：请求父级关闭本弹窗并打开「解析试卷建卷」三步弹窗 */
  (e: 'open-parse'): void;
}>();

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
/**
 * 2026-11-27（用户要求）：考试试卷只有纯选择题类卷（行测/公专），
 * 选「试卷」时科目里去掉了「申论」；讲义/文章不受影响。
 */
const subjectOptions = computed(() =>
  type.value === 'paper' ? SUBJECTS.filter((s) => isExamPaperSubject(s.value)) : SUBJECTS
);
/** D34/D35：试卷用途与考试时间窗（仅 type=paper 生效） */
const paperKind = ref<'exam' | 'material'>('material');
/** 需求2：考试试卷必传答案文件（docx/pdf），后端解析后直接建卷 */
const answerFile = ref<File | null>(null);
const subject = ref<LibrarySubject>(props.subject);
const files = ref<File[]>([]);
const input = ref<HTMLInputElement | null>(null);
const running = ref(false);
const error = ref('');
type RowStatus = 'waiting' | 'uploading' | 'ok' | 'failed';
type Row = { key: string; name: string; status: RowStatus; error: string; warn?: boolean; canRetryAsMaterial?: boolean };
const rows = reactive<Row[]>([]);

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
    answerFile.value = null;
    rows.splice(0, rows.length);
    error.value = '';
    if (input.value) input.value.value = '';
  }
);

// 先选了「申论」再切成「试卷」时，自动纠正为可用科目（否则提交会被后端拒绝）
watch(type, (t) => {
  if (t === 'paper' && !isExamPaperSubject(subject.value)) {
    subject.value = 'gongzhuan';
  }
});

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

function onPickAnswer(e: Event): void {
  const f = (e.target as HTMLInputElement).files?.[0];
  if (!f) return;
  if (!/\.(docx|pdf)$/i.test(f.name)) {
    error.value = '答案只支持 docx / pdf';
    return;
  }
  error.value = '';
  answerFile.value = f;
}

/**
 * D86（2026-11-27）：一键把「考试试卷」改传为「资料试卷」。
 *
 * 场景：答案覆盖率不足时后端会 400（学生考不了，避免残卷进成绩），用户原来的唯一出路是
 * 自己把「用途」拨回「资料试卷」再点一次上传（3 步）。这里改成点一下：
 *   1) 把 paperKind 切成 material（只留档，不建卷）；
 *   2) 清掉失败行的按钮标记，重跑 start()；
 *   3) start() 会跳过已经成功的行，所以不会和 sha256 去重打架。
 */
async function retryAsMaterial(): Promise<void> {
  if (running.value) return;
  paperKind.value = 'material';
  rows.forEach((r) => { r.canRetryAsMaterial = false; });
  error.value = '';
  await start();
}

function close(): void {
  if (running.value) return;
  emit('close');
}

async function start(): Promise<void> {
  if (!files.value.length || running.value) return;
  // 需求2：考试试卷没有答案文件直接拦下（与后端 400 同口径，提前给提示）
  if (type.value === 'paper' && paperKind.value === 'exam' && !answerFile.value) {
    error.value = '请先上传答案文件：没有答案的试卷无法判分，不予通过';
    return;
  }
  running.value = true;
  let created = 0;
  // 建卷后的提示（缺答案丢题 / 建卷失败）要原样告诉用户，不能只报"上传成功"
  const notes: string[] = [];
  for (let i = 0; i < files.value.length; i += 1) {
    const f = files.value[i];
    const row = rows[i];
    // 重试场景（D86「改传为资料试卷」）：已经成功的行不要重传，否则会命中 sha256 去重报 409
    if (row.status === 'ok') continue;
    row.status = 'uploading';
    // 每轮先清上一轮的提示：否则"改用途后重传成功"的那一行还挂着上一次 400 的报错
    // （2026-11-26 界面走查实测：is-ok 行显示"成功 答案只覆盖 2/3 题…"）
    row.error = '';
    row.warn = false;
    row.canRetryAsMaterial = false;
    try {
      const res = await uploadPrivateMaterial({
        file: f,
        subject: subject.value,
        type: type.value,
        title: f.name.replace(/\.[^.]+$/, ''),
        paperKind: type.value === 'paper' ? paperKind.value : undefined,
        answerFile: type.value === 'paper' && paperKind.value === 'exam' ? (answerFile.value ?? undefined) : undefined
      });
      row.status = 'ok';
      created += 1;
      const dropped = Number(res?.paper?.dropped || 0);
      if (dropped) {
        row.warn = true;
        row.error = `有 ${dropped} 题因缺答案未收录`;
      } else if (res?.paper && res.paper.paper_id === null && res.paper.error) {
        row.warn = true;
        row.error = `建卷失败：${res.paper.error}`;
      }
      if (row.error) notes.push(row.error);
    } catch (e) {
      row.status = 'failed';
      row.error = errorMessage(e, '上传失败');
      // D86：被「答案覆盖率」拦下的行，给一个一键出口（改传「资料试卷」= 只留档不建卷）
      row.canRetryAsMaterial = type.value === 'paper' && paperKind.value === 'exam'
        && /只覆盖|没找到答案|没匹配上/.test(row.error);
    }
  }
  running.value = false;
  if (created) ElMessage.success(`已上传 ${created} 个文件到「我的专属资料」`);
  if (notes.length) ElMessage.warning(notes[0]);
  emit('done', { created });
  // 有失败或有建卷缺项时不要自动关窗：用户得看见那几行提示
  if (!rows.some((r) => r.status === 'failed') && !notes.length) {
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
/* 上传成功但建卷有缺（例如有题缺答案未收录）→ 用琥珀色，别当成失败 */
.pbu-rowitem.is-warn .pbu-rowitem__err {
  color: #b45309;
}
/* 失败/拦截的说明是用户唯一能看到的指引（缺哪几题、怎么改），必须换行显示全，
   不能像普通错误那样单行截断（2026-11-26）。 */
.pbu-rowitem.is-failed .pbu-rowitem__err,
.pbu-rowitem.is-warn .pbu-rowitem__err {
  white-space: normal;
  text-overflow: clip;
  line-height: 1.55;
}
.pbu-answer {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 34px;
  padding: 0 14px;
  border: 1px dashed #cbd5e1;
  border-radius: 9px;
  background: #fbfcff;
  font-size: 12.5px;
  color: #41506a;
  cursor: pointer;
  max-width: 320px;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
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
/* D79：上传弹窗里的「解析试卷建卷」次要入口 */
.pbu-more {
  margin: 2px 0 8px;
  font-size: 12.5px;
  line-height: 1.8;
}
.pbu-more__link {
  color: #2c58be;
  cursor: pointer;
  font-weight: 600;
  text-decoration: underline;
  text-underline-offset: 2px;
}
.pbu-more__link:hover { color: #1a3f9e; }
.pbu-more__tip { margin-left: 6px; color: var(--app-text-sub, #8896ab); font-size: 11.5px; }
/* D86：失败行右侧的「改传为资料试卷」出口 */
.pbu-retry-material {
  flex: none;
  margin-left: 8px;
  padding: 4px 10px;
  font-size: 12px;
  color: #b3261e;
  background: #fff;
  border: 1px solid #f0b8ae;
  border-radius: 8px;
  cursor: pointer;
  white-space: nowrap;
}
.pbu-retry-material:hover { background: #fff6f4; }
.pbu-retry-material:disabled { opacity: 0.55; cursor: not-allowed; }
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
