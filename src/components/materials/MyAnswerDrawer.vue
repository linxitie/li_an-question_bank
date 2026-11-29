<script setup lang="ts">
/**
 * 补答案抽屉（软门槛 B，2026-11-28）。
 *
 * 为什么单独一个组件：学生端「我的专属资料」卡片上的「补答案」需要一套
 * 三步式布局（上传 → 核对 → 确认），而页面本体已经 1800 行，塞进去会更难维护。
 *
 * 两种可用路径（对应后端两个端点）：
 *   ① 上传答案文件  → POST /api/materials/my/paper/{mid}/answers（append_missing=true）
 *   ② 手动加一行    → POST /api/materials/my/paper/{mid}/answers/patch（只写指定题号）
 * 第 ② 条是给"答案文件里原文就写着「N. 题目缺失」"的卷留的唯一可行入口。
 */
import { computed, reactive, ref, watch } from 'vue';
import { ElMessage } from 'element-plus';

const props = defineProps<{
  open: boolean;
  materialId: number;
  paperId: number | null;
  title: string;
  pendingCount: number | null;
  /** 后端给的提示（缺哪几题），直接透传展示 */
  hint?: string;
}>();

const emit = defineEmits<{
  (e: 'update:open', v: boolean): void;
  (e: 'done', payload: { examReady: boolean; note: string }): void;
}>();

const busy = ref(false);
const pickedName = ref('');
const pickedFile = ref<File | null>(null);
const appendMissing = ref(true);
const manualNo = ref('');
const manualAnswer = ref('');
const result = reactive<{ note: string; missing: number[]; notInPaper: number[]; ready: boolean }>({
  note: '',
  missing: [],
  notInPaper: [],
  ready: false
});

const canSubmitFile = computed(() => !!pickedFile.value && !busy.value);
const canSubmitManual = computed(
  () => /^\d+$/.test(manualNo.value.trim()) && /^[A-Da-d]{1,4}$/.test(manualAnswer.value.trim()) && !busy.value
);

function authHeaders(): Record<string, string> {
  try {
    const st = JSON.parse(localStorage.getItem('__VTJ_AUTH_STATE__') ?? 'null');
    return st?.token ? { Authorization: `Bearer ${st.token}` } : {};
  } catch {
    return {};
  }
}

function close(): void {
  emit('update:open', false);
}

watch(
  () => props.open,
  (v) => {
    if (!v) return;
    pickedName.value = '';
    pickedFile.value = null;
    manualNo.value = '';
    manualAnswer.value = '';
    result.note = '';
    result.missing = [];
    result.notInPaper = [];
    result.ready = false;
  }
);

function onFile(e: Event): void {
  const f = (e.target as HTMLInputElement).files?.[0] ?? null;
  pickedFile.value = f;
  pickedName.value = f?.name ?? '';
}

async function uploadAnswers(): Promise<void> {
  const mid = props.materialId;
  const f = pickedFile.value;
  if (!mid || !f) return;
  busy.value = true;
  try {
    const form = new FormData();
    form.append('answer_file', f, f.name);
    if (appendMissing.value) form.append('append_missing', 'true');
    const res = await fetch(`/api/materials/my/paper/${mid}/answers`, {
      method: 'POST',
      headers: authHeaders(),
      body: form
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data?.detail || `写入失败（${res.status}）`);
    const note = String(data?.note || `已更新 ${data?.changed ?? 0} 题答案`);
    result.note = note;
    result.missing = Array.isArray(data?.missing) ? data.missing : [];
    result.ready = !result.missing.length && Number(data?.exam_open ?? 0) === 1;
    if (result.ready) {
      ElMessage.success('已补齐，这套卷现在可以开考了');
    } else {
      ElMessage.warning(note);
    }
    emit('done', { examReady: result.ready, note });
  } catch (err) {
    ElMessage.error((err as Error)?.message || '写入失败');
  } finally {
    busy.value = false;
  }
}

async function patchOne(): Promise<void> {
  const mid = props.materialId;
  if (!mid) return;
  busy.value = true;
  try {
    const res = await fetch(`/api/materials/my/paper/${mid}/answers/patch`, {
      method: 'POST',
      headers: { ...authHeaders(), 'Content-Type': 'application/json' },
      body: JSON.stringify({
        items: [{ no: Number(manualNo.value.trim()), answer: manualAnswer.value.trim() }]
      })
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data?.detail || `写入失败（${res.status}）`);
    result.note = String(data?.note || '已写入');
    result.missing = Array.isArray(data?.missing) ? data.missing : [];
    result.notInPaper = Array.isArray(data?.not_in_paper) ? data.not_in_paper : [];
    result.ready = Boolean(data?.exam_ready);
    if (result.ready) {
      ElMessage.success('已补齐，这套卷现在可以开考了');
    } else {
      ElMessage.warning(result.note);
    }
    manualNo.value = '';
    manualAnswer.value = '';
    emit('done', { examReady: result.ready, note: result.note });
  } catch (err) {
    ElMessage.error((err as Error)?.message || '写入失败');
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <Teleport to="body">
    <div v-if="open" class="ad-mask" @click.self="close">
      <aside class="ad-drawer" role="dialog" aria-modal="true" aria-label="补答案">
        <header class="ad-head">
          <div>
            <h3>补答案</h3>
            <p class="ad-sub">{{ title }}<span v-if="paperId"> · 卷 #{{ paperId }}</span></p>
          </div>
          <button class="ad-x" aria-label="关闭" @click="close">×</button>
        </header>

        <div class="ad-body">
          <div v-if="pendingCount" class="ad-gap">
            <b>待补答案</b>
            <span class="ad-chip">缺 {{ pendingCount }} 题</span>
            <span v-if="hint" class="ad-gap-hint">{{ hint }}</span>
          </div>

          <!-- ① 上传答案文件 -->
          <section class="ad-step">
            <h4>① 上传一份答案文件 <em>docx / pdf / 扫描件（自动 OCR）</em></h4>
            <label class="ad-drop">
              <input type="file" accept=".docx,.pdf" hidden @change="onFile" />
              <span v-if="!pickedName">点击选择答案文件 · 单文件 ≤ 20MB（PDF ≤ 60MB）</span>
              <span v-else class="ad-file">已选：{{ pickedName }}</span>
              <small>支持：整段答案表「1-5 ABACD」/ 逐题「43.A」/ 解析体「故正确答案为A」</small>
            </label>
            <label class="ad-check">
              <input v-model="appendMissing" type="checkbox" />
              同时把缺的题补建进卷（append_missing）
            </label>
            <div class="ad-actions">
              <button class="ad-btn ad-btn--primary" :disabled="!canSubmitFile" @click="uploadAnswers">
                {{ busy ? '写入中…' : '上传并写入' }}
              </button>
            </div>
          </section>

          <!-- ② 手动加一行 -->
          <section class="ad-step">
            <h4>② 手动补一题 <em>答案文件里写着「题目缺失」时用这个</em></h4>
            <div class="ad-manual">
              <input v-model="manualNo" class="ad-input ad-input--no" type="text" inputmode="numeric" placeholder="题号" />
              <input v-model="manualAnswer" class="ad-input" type="text" placeholder="答案（如 A / ABC）" />
              <button class="ad-btn" :disabled="!canSubmitManual" @click="patchOne">写入这一题</button>
            </div>
          </section>

          <!-- ③ 结果 -->
          <section class="ad-step">
            <h4>③ 校验结果</h4>
            <p v-if="!result.note" class="ad-idle">还没有操作。补齐后这套卷会自动转为可开考。</p>
            <div v-else class="ad-result" :class="{ 'ad-result--ok': result.ready }">
              <b>{{ result.ready ? '✓ 缺口已清零，卷已放行' : (result.notInPaper.length ? '这题不在卷里' : '还差 ' + (result.missing.length || pendingCount || 0) + ' 题') }}</b>
              <span>{{ result.note }}</span>
              <span v-if="result.missing.length" class="ad-missing">
                缺：第 {{ result.missing.slice(0, 8).join('、') }}{{ result.missing.length > 8 ? ' 等' : '' }} 题
              </span>
              <span v-if="result.notInPaper.length" class="ad-missing">
                不在卷里：第 {{ result.notInPaper.join('、') }} 题 —— 需在 ① 里上传答案并勾选「补建进卷」
              </span>
            </div>
          </section>
        </div>

        <footer class="ad-foot">
          <span class="ad-idle">{{ result.ready ? '可以关闭了' : '补齐后会自动变成「可开考」' }}</span>
          <button class="ad-btn" @click="close">关闭</button>
        </footer>
      </aside>
    </div>
  </Teleport>
</template>

<style scoped>
.ad-mask {
  position: fixed;
  inset: 0;
  background: rgba(16, 26, 42, 0.45);
  display: flex;
  justify-content: flex-end;
  z-index: 2600;
}
.ad-drawer {
  width: 560px;
  max-width: 94vw;
  height: 100%;
  background: #fff;
  display: flex;
  flex-direction: column;
  box-shadow: -12px 0 40px rgba(16, 26, 42, 0.18);
}
.ad-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  padding: 16px 18px;
  border-bottom: 1px solid #e5e9f0;
  background: #fbfcfe;
}
.ad-head h3 {
  margin: 0;
  font-size: 15px;
  color: #152c4e;
}
.ad-sub {
  margin: 4px 0 0;
  font-size: 12.5px;
  color: #6b7a90;
}
.ad-x {
  border: 0;
  background: transparent;
  font-size: 20px;
  line-height: 1;
  color: #6b7a90;
  cursor: pointer;
}
.ad-body {
  flex: 1;
  overflow: auto;
  padding: 14px 18px;
  display: grid;
  gap: 14px;
  align-content: start;
}
.ad-gap {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  background: #fff7e6;
  border: 1px solid #f7d68a;
  color: #8a5a00;
  border-radius: 9px;
  padding: 9px 11px;
  font-size: 12.5px;
}
.ad-chip {
  background: #fff;
  border: 1px solid #f0c97a;
  border-radius: 999px;
  padding: 0 8px;
}
.ad-gap-hint {
  color: #9a7420;
}
.ad-step {
  border: 1px solid #e5e9f0;
  border-radius: 10px;
  padding: 12px;
}
.ad-step h4 {
  margin: 0 0 10px;
  font-size: 13px;
  color: #152c4e;
}
.ad-step h4 em {
  font-style: normal;
  font-weight: 400;
  color: #6b7a90;
  font-size: 12px;
  margin-left: 6px;
}
.ad-drop {
  display: flex;
  flex-direction: column;
  gap: 4px;
  align-items: center;
  border: 1.5px dashed #c9d4e5;
  border-radius: 10px;
  padding: 18px 12px;
  color: #6b7a90;
  font-size: 12.5px;
  cursor: pointer;
  text-align: center;
}
.ad-drop:hover {
  border-color: #d7263d;
}
.ad-drop small {
  color: #8a94a6;
  font-size: 11.5px;
}
.ad-file {
  color: #152c4e;
  font-weight: 700;
}
.ad-check {
  display: flex;
  gap: 8px;
  align-items: center;
  margin: 10px 0 0;
  font-size: 12.5px;
  color: #3b4a60;
}
.ad-actions {
  margin-top: 10px;
  display: flex;
  justify-content: flex-end;
}
.ad-manual {
  display: grid;
  grid-template-columns: 92px 1fr auto;
  gap: 8px;
}
.ad-input {
  border: 1px solid #e5e9f0;
  border-radius: 8px;
  padding: 8px 10px;
  font-size: 12.5px;
}
.ad-input--no {
  text-align: center;
}
.ad-btn {
  border: 1px solid #e5e9f0;
  background: #fff;
  color: #152c4e;
  border-radius: 8px;
  padding: 8px 12px;
  font-size: 12.5px;
  cursor: pointer;
}
.ad-btn--primary {
  background: #d7263d;
  border-color: #d7263d;
  color: #fff;
  font-weight: 700;
}
.ad-btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}
.ad-result {
  display: grid;
  gap: 4px;
  border: 1px solid #f7d68a;
  background: #fff7e6;
  color: #8a5a00;
  border-radius: 9px;
  padding: 10px;
  font-size: 12.5px;
}
.ad-result--ok {
  border-color: #a8e3c1;
  background: #eaf9f0;
  color: #0b7a3b;
}
.ad-missing {
  color: #b45309;
}
.ad-idle {
  margin: 0;
  color: #6b7a90;
  font-size: 12.5px;
}
.ad-foot {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 12px 18px;
  border-top: 1px solid #e5e9f0;
  background: #fbfcfe;
}
</style>

