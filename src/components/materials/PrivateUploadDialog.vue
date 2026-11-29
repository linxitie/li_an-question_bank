<template>
  <Teleport to="body">
    <div v-if="open" class="pu-mask" @click.self="close">
      <section class="pu" role="dialog" aria-modal="true" aria-label="上传我的资料">
        <header class="pu-head">
          <div>
            <b class="pu-title">上传我的资料</b>
            <span class="pu-badge">仅自己可见</span>
          </div>
          <button class="pu-x" type="button" aria-label="关闭" @click="close">✕</button>
        </header>

        <div class="pu-body">
          <div class="pu-row">
            <span class="pu-lab">类型</span>
            <div class="pu-seg">
              <button
                v-for="t in TYPES"
                :key="t.value"
                type="button"
                class="pu-seg__btn"
                :class="{ on: form.type === t.value }"
                :disabled="busy"
                @click="form.type = t.value"
              >{{ t.label }}</button>
            </div>
          </div>

          <div class="pu-row">
            <span class="pu-lab">科目</span>
            <div class="pu-seg">
              <button
                v-for="s in subjectOptions"
                :key="s.value"
                type="button"
                class="pu-seg__btn"
                :class="{ on: form.subject === s.value }"
                :disabled="busy"
                @click="form.subject = s.value"
              >{{ s.label }}</button>
            </div>
          </div>

          <div class="pu-row">
            <span class="pu-lab">文件</span>
            <label class="pu-drop" :class="{ 'has-file': !!file }">
              <input ref="fileInput" type="file" accept=".docx,.doc,.pdf" hidden @change="onPick" />
              <template v-if="!file">
                <span class="pu-drop__main">点击选择，或把文件拖到这里</span>
                <span class="pu-drop__sub">docx / pdf · 单文件 ≤20MB（PDF ≤60MB）</span>
              </template>
              <template v-else>
                <span class="pu-drop__main">{{ file.name }}</span>
                <span class="pu-drop__sub">{{ humanSize(file.size) }} · 点击可更换</span>
              </template>
            </label>
          </div>

          <div class="pu-row">
            <span class="pu-lab">标题</span>
            <input v-model="form.title" class="pu-input" :disabled="busy" placeholder="留空则用文件名" />
          </div>

          <p class="pu-hint">
            上传后进入「我的专属资料」，**别的账号看不到**；老师只能看到你分享/发布的内容。
          </p>
          <p v-if="error" class="pu-error">{{ error }}</p>
        </div>

        <footer class="pu-foot">
          <button class="pu-btn pu-btn--ghost" type="button" :disabled="busy" @click="close">取消</button>
          <button class="pu-btn pu-btn--primary" type="button" :disabled="!file || busy" @click="submit">
            {{ busy ? '上传中…' : '上传到我的资料库' }}
          </button>
        </footer>
      </section>
    </div>
  </Teleport>
</template>

<script setup lang="ts">
/**
 * 上传「我的资料」（2026-11-25，专属资料库 S3）
 *
 * 与建卡页的区别：这里传的是**文章/讲义/试卷原件**，落 `visibility=private`，
 * 只有本人（和知道 id 的管理员审计）可见；学生与老师共用。
 * 为什么做成独立弹窗：备考资料页要能"就地传"，跳页面会丢失科目与滚动位置。
 */
import { computed, reactive, ref, watch } from 'vue';
import { ElMessage } from 'element-plus';
import { uploadPrivateMaterial, type LibrarySubject } from '@/modules/library/api';
import { errorMessage } from '@/utils/apiError';
import { isExamPaperSubject } from '@/utils/examPaperSubjects';

const props = withDefaults(
  defineProps<{ open: boolean; subject?: LibrarySubject }>(),
  { subject: 'gongzhuan' }
);
const emit = defineEmits<{ (e: 'close'): void; (e: 'done', payload: { materialId: number; type: string }): void }>();

const TYPES = [
  { value: 'lecture' as const, label: '讲义' },
  { value: 'article' as const, label: '文章' },
  { value: 'paper' as const, label: '试卷' }
];
const SUBJECTS = [
  { value: 'xingce' as const, label: '行测' },
  { value: 'shenlun' as const, label: '申论' },
  { value: 'gongzhuan' as const, label: '公专' }
];

/**
 * 2026-11-27（用户要求）：考试试卷只有纯选择题类卷（行测/公专），
 * 选「试卷」时科目里去掉了「申论」；讲义/文章/卡片不受影响。
 */
const subjectOptions = computed(() =>
  form.type === 'paper' ? SUBJECTS.filter((s) => isExamPaperSubject(s.value)) : SUBJECTS
);

const form = reactive({
  type: 'lecture' as 'article' | 'lecture' | 'paper',
  subject: props.subject as LibrarySubject,
  title: ''
});
const fileInput = ref<HTMLInputElement | null>(null);
const file = ref<File | null>(null);
const busy = ref(false);
const error = ref('');

watch(
  () => props.open,
  (v) => {
    if (!v) return;
    form.subject = props.subject;
    form.title = '';
    file.value = null;
    error.value = '';
    if (fileInput.value) fileInput.value.value = '';
  }
);

// 先选了「申论」再切成「试卷」时，自动纠正为可用科目（否则提交会被后端拒绝）
watch(
  () => form.type,
  (t) => {
    if (t === 'paper' && !isExamPaperSubject(form.subject)) {
      form.subject = 'gongzhuan';
    }
  }
);

function humanSize(n: number): string {
  if (n < 1024 * 1024) return `${Math.max(1, Math.round(n / 1024))} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

function onPick(e: Event): void {
  const f = (e.target as HTMLInputElement).files?.[0];
  if (!f) return;
  if (!/\.(docx|doc|pdf)$/i.test(f.name)) {
    error.value = '只支持 docx / doc / pdf';
    return;
  }
  error.value = '';
  file.value = f;
  if (!form.title) form.title = f.name.replace(/\.[^.]+$/, '');
}

function close(): void {
  if (busy.value) return;
  emit('close');
}

async function submit(): Promise<void> {
  if (!file.value || busy.value) return;
  busy.value = true;
  error.value = '';
  try {
    const res = await uploadPrivateMaterial({
      file: file.value,
      subject: form.subject,
      type: form.type,
      title: form.title.trim() || undefined
    });
    ElMessage.success('已存入「我的专属资料」，只有你自己能看到');
    emit('done', { materialId: res.material_id, type: res.type });
    emit('close');
  } catch (e) {
    error.value = errorMessage(e, '上传失败，请稍后重试');
  } finally {
    busy.value = false;
  }
}
</script>

<style scoped>
.pu-mask {
  position: fixed;
  inset: 0;
  z-index: 3000;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 20px;
  background: rgba(16, 22, 34, 0.45);
}
.pu {
  width: min(640px, 96vw);
  max-height: 88vh;
  display: flex;
  flex-direction: column;
  background: #fff;
  border-radius: 16px;
  box-shadow: 0 24px 60px rgba(15, 23, 42, 0.32);
  overflow: hidden;
  font-family: var(--app-font, 'Microsoft YaHei', sans-serif);
}
.pu-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 14px 18px;
  border-bottom: 1px solid var(--app-line, #e6eaf2);
  background: linear-gradient(180deg, #f7f9fc, #fff);
}
.pu-title {
  font-size: 16px;
  color: var(--app-brand, #1a2b5f);
}
.pu-badge {
  margin-left: 8px;
  font-size: 11.5px;
  font-weight: 600;
  color: #b45309;
  background: #fff2e3;
  border: 1px solid #f3d3ab;
  border-radius: 6px;
  padding: 1px 7px;
}
.pu-x {
  border: 0;
  background: none;
  font-size: 15px;
  color: var(--app-text-weak, #6b7387);
  cursor: pointer;
}
.pu-body {
  padding: 14px 18px 6px;
  overflow: auto;
}
.pu-row {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 12px;
}
.pu-lab {
  width: 42px;
  flex: none;
  font-size: 13px;
  color: var(--app-text-sub, #5f6b80);
}
.pu-seg {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}
.pu-seg__btn {
  padding: 6px 16px;
  border: 1px solid var(--app-line, #e6eaf2);
  border-radius: 999px;
  background: #fff;
  color: var(--app-text-sub, #5f6b80);
  font-size: 13px;
  cursor: pointer;
}
.pu-seg__btn.on {
  background: var(--app-brand, #1a2b5f);
  border-color: var(--app-brand, #1a2b5f);
  color: #fff;
}
.pu-drop {
  flex: 1;
  min-height: 88px;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 4px;
  border: 1.5px dashed #cbd5e1;
  border-radius: 12px;
  background: #fbfcff;
  cursor: pointer;
}
.pu-drop.has-file {
  border-style: solid;
  border-color: var(--app-brand-line, #d5deec);
  background: #f4f8ff;
}
.pu-drop__main {
  font-size: 13.5px;
  color: var(--app-text, #1a2030);
  word-break: break-all;
  text-align: center;
  padding: 0 10px;
}
.pu-drop__sub {
  font-size: 11.5px;
  color: var(--app-text-weak, #6b7387);
}
.pu-input {
  flex: 1;
  height: 36px;
  padding: 0 12px;
  border: 1px solid var(--app-line, #e6eaf2);
  border-radius: 10px;
  font-size: 13px;
  outline: none;
}
.pu-hint {
  margin: 4px 0 8px;
  font-size: 12px;
  line-height: 1.7;
  color: var(--app-text-sub, #5f6b80);
}
.pu-error {
  margin: 0 0 8px;
  font-size: 12.5px;
  color: var(--app-danger, #c2410c);
}
.pu-foot {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
  padding: 12px 18px 16px;
  border-top: 1px solid var(--app-line, #e6eaf2);
}
.pu-btn {
  height: 36px;
  padding: 0 18px;
  border-radius: 10px;
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
}
.pu-btn--ghost {
  border: 1px solid var(--app-line, #e6eaf2);
  background: #fff;
  color: var(--app-text-sub, #5f6b80);
}
.pu-btn--primary {
  border: 0;
  background: var(--app-brand, #1a2b5f);
  color: #fff;
}
.pu-btn:disabled {
  opacity: 0.55;
  cursor: default;
}
</style>
