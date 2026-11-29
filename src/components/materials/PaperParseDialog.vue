<template>
  <Teleport to="body">
    <div v-if="open" class="pp-mask" @click.self="close">
      <section class="pp">
        <header class="pp-hd">
          <div>
            <b class="pp-title">解析试卷建卷</b>
            <span class="pp-step">{{ stepText }}</span>
          </div>
          <button class="pp-x" type="button" @click="close">✕</button>
        </header>

        <!-- 第 1 步：选文件 -->
        <div v-if="step === 'pick'" class="pp-bd">
          <div class="pp-row">
            <span class="pp-lab">科目</span>
            <div class="pp-seg">
              <button
                v-for="s in SUBJECTS" :key="s.value" type="button"
                class="pp-seg__btn" :class="{ on: subject === s.value }"
                :disabled="busy" @click="subject = s.value"
              >{{ s.label }}</button>
            </div>
          </div>

          <label class="pp-drop" :class="{ 'has-file': !!qFile }">
            <input type="file" accept=".docx,.pdf" hidden @change="onPickQ" />
            <span class="pp-drop__main">{{ qFile ? qFile.name : '选择题本 docx / pdf（题干 + 选项）' }}</span>
            <span class="pp-drop__sub">{{ qFile ? humanSize(qFile.size) : '支持 .docx / .pdf；推荐 Word（PDF 扫描件要 OCR，较慢）' }}</span>
          </label>

          <label class="pp-drop pp-drop--sm" :class="{ 'has-file': !!aFile }">
            <input type="file" accept=".docx,.pdf" hidden @change="onPickA" />
            <span class="pp-drop__main">{{ aFile ? aFile.name : '选择答案 docx / pdf（可选）' }}</span>
            <span class="pp-drop__sub">{{ aFile ? '将按题号回填答案' : '不传的话，下一步可以逐题手填答案；仍推荐 Word' }}</span>
          </label>

          <p class="pp-hint">
            解析只做"切题 + 认选项 + 找答案"，**不会直接入库**；下一步逐题确认后才建卷。
            格式上优先 <b>Word（.docx）</b>：秒级解析；扫描版 PDF 走 OCR，20 页约 20–30 秒。
          </p>
          <!-- T107：扫描件（图片型 PDF）自动 OCR，识别期间在这里显示进度 -->
          <p v-if="ocrHint" class="pp-err" style="color:#2563eb">{{ ocrHint }}</p>
          <p v-if="error" class="pp-err">{{ error }}</p>
        </div>

        <!-- 第 2 步：逐题确认 -->
        <div v-else-if="step === 'review'" class="pp-bd pp-bd--review">
          <div class="pp-stat">
            共 <b>{{ list.length }}</b> 题 · 有答案 <b>{{ answeredCount }}</b> 题
            <span v-if="list.length - answeredCount" class="pp-stat__warn">
              （{{ list.length - answeredCount }} 题缺答案，可逐题补）
            </span>
          </div>
          <ul class="pp-list">
            <li v-for="q in list" :key="q.index" class="pp-item" :class="{ 'is-missing': !q.answer }">
              <div class="pp-item__hd">
                <span class="pp-no">#{{ q.index }}</span>
                <span class="pp-conf" :class="`is-${q.confidence}`">{{ confText(q.confidence) }}</span>
                <span class="pp-opts">{{ (q.options || []).length }} 个选项</span>
                <button class="pp-del" type="button" @click="drop(q)">删除</button>
              </div>
              <p class="pp-stem">{{ q.stem }}</p>
              <div class="pp-item__ft">
                <span class="pp-lab2">答案</span>
                <input
                  v-model="q.answer"
                  class="pp-input"
                  maxlength="4"
                  placeholder="A/B/C/D"
                  @input="q.answer = (q.answer || '').toUpperCase()"
                />
                <span v-if="!q.answer" class="pp-missing">缺答案</span>
              </div>
            </li>
          </ul>
          <p v-if="error" class="pp-err">{{ error }}</p>
        </div>

        <!-- 第 3 步：完成 -->
        <div v-else class="pp-bd pp-done">
          <div class="pp-done__icon">✓</div>
          <b>已建卷，可以考试了</b>
          <p class="pp-done__sub">
            共 {{ doneCount }} 题 · 卷号 {{ doneCode || '—' }} · 已放进「我的专属资料」
          </p>
        </div>

        <footer class="pp-ft">
          <span class="pp-ft__hint">{{ busy ? '处理中…' : footerHint }}</span>
          <button v-if="step !== 'done'" class="pp-btn pp-btn--ghost" type="button" :disabled="busy" @click="close">取消</button>
          <button v-if="step === 'pick'" class="pp-btn pp-btn--primary" type="button" :disabled="!qFile || busy" @click="doParse">
            {{ busy ? '解析中…' : '开始解析' }}
          </button>
          <button v-else-if="step === 'review'" class="pp-btn pp-btn--primary" type="button" :disabled="!list.length || busy" @click="doConfirm">
            {{ busy ? '建卷中…' : `确认建卷（${list.length} 题）` }}
          </button>
          <button v-if="step === 'done'" class="pp-btn pp-btn--primary" type="button" @click="close">知道了</button>
        </footer>
      </section>
    </div>
  </Teleport>
</template>

<script setup lang="ts">
/**
 * 解析试卷建卷（T70 / B4，2026-11-26）
 *
 * 三步：选题本(+答案) → 逐题确认（缺答案可手填、可删题）→ 确认建卷。
 * 直接对接 T68/T69 的接口：
 *   POST /api/materials/my/paper/parse            （解析落草稿）
 *   PATCH /api/materials/my/paper/parse/{job}     （补答案/删题落库）
 *   POST /api/materials/my/paper/parse/{job}/confirm （建题+建卷+建私有资料）
 * 为什么每一步都落库：老师可能中途去看别的页面，回来还能接着改，不用重传。
 */
import { computed, ref, watch } from 'vue';
import { ElMessage } from 'element-plus';

const props = withDefaults(defineProps<{ open: boolean; subject?: 'xingce' | 'shenlun' | 'gongzhuan' }>(),
  { subject: 'gongzhuan' });
const emit = defineEmits<{ (e: 'close'): void; (e: 'done', payload: { paperId: number; materialId: number; count: number }): void }>();

interface ParsedQ {
  index: number;
  stem: string;
  options: Array<{ label: string; text: string }>;
  answer: string;
  explanation?: string;
  confidence: 'high' | 'mid' | 'low';
}

/**
 * 2026-11-27（用户要求）：本弹窗只用于「解析试卷建卷」，产物是可作答的考试试卷。
 * 现有试卷只有纯选择题类（行测/公专）；申论是主观题、没有可自动判分的客观题，
 * 故这里直接去掉「申论」，不参与建卷。
 */
const SUBJECTS = [
  { value: 'xingce' as const, label: '行测' },
  { value: 'gongzhuan' as const, label: '公专' }
];

const step = ref<'pick' | 'review' | 'done'>('pick');
const subject = ref(props.subject);
const qFile = ref<File | null>(null);
const aFile = ref<File | null>(null);
const jobId = ref<number | null>(null);
const list = ref<ParsedQ[]>([]);
const busy = ref(false);
const error = ref('');
const doneCount = ref(0);
const doneCode = ref('');

const answeredCount = computed(() => list.value.filter((q) => q.answer).length);
const stepText = computed(() => ({ pick: '第 1 步 / 共 3 步 · 选文件', review: '第 2 步 / 共 3 步 · 逐题确认', done: '已完成' }[step.value]));
const footerHint = computed(() =>
  step.value === 'pick' ? '只解析，不入库' : step.value === 'review' ? `${list.value.length} 题待确认` : ''
);

watch(() => props.open, (v) => {
  if (!v) return;
  step.value = 'pick';
  subject.value = props.subject;
  qFile.value = null;
  aFile.value = null;
  jobId.value = null;
  list.value = [];
  dropped.value = [];
  error.value = '';
  doneCount.value = 0;
  doneCode.value = '';
});

function humanSize(n: number): string {
  return n < 1024 * 1024 ? `${Math.max(1, Math.round(n / 1024))} KB` : `${(n / 1024 / 1024).toFixed(1)} MB`;
}
function confText(c: string): string {
  return { high: '完整', mid: '待补', low: '可疑' }[c] || c;
}
function onPickQ(e: Event): void {
  const f = (e.target as HTMLInputElement).files?.[0];
  if (!f) return;
  // 需求3（2026-11-26）：后端解析已支持 pdf（extract_lines_any），前端不再拦
  if (!/\.(docx|pdf)$/i.test(f.name)) { error.value = '题本只支持 .docx / .pdf'; return; }
  error.value = '';
  qFile.value = f;
}
function onPickA(e: Event): void {
  const f = (e.target as HTMLInputElement).files?.[0];
  if (!f) return;
  if (!/\.(docx|pdf)$/i.test(f.name)) { error.value = '答案文件只支持 .docx / .pdf'; return; }
  aFile.value = f;
}

function authHeader(): Record<string, string> {
  try {
    const st = JSON.parse(localStorage.getItem('__VTJ_AUTH_STATE__') || 'null');
    return st?.token ? { Authorization: `Bearer ${st.token}` } : {};
  } catch { return {}; }
}

/** T107（2026-11-27）：扫描件（图片型 PDF）走后台 OCR，需要轮询任务进度。
 *  为什么要轮询：24/48 页扫描件在本机 OCR 要 2.5–4.5 分钟，不能把一次 HTTP 请求
 *  挂那么久（网关 60s 就掐断），后端因此立刻返回 `status=parsing` + job_id。 */
const ocrHint = ref('');

async function waitOcrReady(job: number): Promise<boolean> {
  const started = Date.now();
  for (;;) {
    await new Promise((r) => setTimeout(r, 3000));
    const r = await fetch(`/api/materials/my/paper/parse/${job}`, { headers: authHeader() });
    const st = await r.json().catch(() => ({} as Record<string, unknown>));
    if (st.status === 'ready') { ocrHint.value = ''; return true; }
    if (st.status === 'failed') { error.value = String(st.error || 'OCR 识别失败'); return false; }
    ocrHint.value = st.progress ? `正在 OCR 识别扫描件：${st.progress}` : '正在 OCR 识别扫描件…';
    if (Date.now() - started > 30 * 60 * 1000) { error.value = 'OCR 超时，请稍后重试'; return false; }
  }
}

async function doParse(): Promise<void> {
  if (!qFile.value || busy.value) return;
  busy.value = true;
  error.value = '';
  ocrHint.value = '';
  try {
    const form = new FormData();
    form.append('file', qFile.value, qFile.value.name);
    if (aFile.value) form.append('answer_file', aFile.value, aFile.value.name);
    form.append('subject', subject.value);
    const res = await fetch('/api/materials/my/paper/parse', { method: 'POST', headers: authHeader(), body: form });
    const data = await res.json();
    if (!res.ok) throw new Error(data?.detail || `解析失败（${res.status}）`);
    jobId.value = data.job_id;
    // T107：扫描件（图片型 PDF）后端已转后台 OCR → 轮询到 ready 再取草稿
    if (data.ocr || data.status === 'parsing') {
      ocrHint.value = data.note || '正在 OCR 识别扫描件…';
      if (!(await waitOcrReady(data.job_id))) return;
    } else if (!data.question_count) {
      error.value = data.note || '没解析到题目，请检查文件格式';
      return;
    }
    const pv = await fetch(`/api/materials/my/paper/parse/${data.job_id}/preview`, { headers: authHeader() });
    const pj = await pv.json();
    list.value = (pj.questions || []).map((q: ParsedQ) => ({ ...q, answer: q.answer || '' }));
    step.value = 'review';
    ElMessage.success(`解析出 ${list.value.length} 题`);
  } catch (e) {
    error.value = e instanceof Error ? e.message : '解析失败';
  } finally {
    ocrHint.value = '';
    busy.value = false;
  }
}

/** 第 2 步被「删除」的题号。必须显式带给服务端：PATCH 只在收到 `drop: true` 时才删草稿，
 *  只把该题从本地 list 移除、不传标记的话，confirm 仍会把它建成题（2026-11-26 实测：
 *  界面删掉第 2 题，最终建出 3 题）。 */
const dropped = ref<number[]>([]);

function drop(q: ParsedQ): void {
  list.value = list.value.filter((x) => x.index !== q.index);
  if (!dropped.value.includes(q.index)) dropped.value.push(q.index);
}

async function doConfirm(): Promise<void> {
  if (!jobId.value || busy.value) return;
  busy.value = true;
  error.value = '';
  try {
    // 先把"补的答案/删的题"落库，再确认（两步都在服务端留痕，中途离开也不丢）
    await fetch(`/api/materials/my/paper/parse/${jobId.value}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json', ...authHeader() },
      body: JSON.stringify({
        questions: [
          ...list.value.map((q) => ({ index: q.index, answer: q.answer })),
          ...dropped.value.map((index) => ({ index, drop: true }))
        ]
      })
    });
    const res = await fetch(`/api/materials/my/paper/parse/${jobId.value}/confirm`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...authHeader() },
      body: JSON.stringify({})
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data?.detail || `建卷失败（${res.status}）`);
    doneCount.value = data.question_count || list.value.length;
    doneCode.value = data.paper_code || '';
    step.value = 'done';
    emit('done', { paperId: data.paper_id, materialId: data.material_id, count: doneCount.value });
  } catch (e) {
    error.value = e instanceof Error ? e.message : '建卷失败';
  } finally {
    busy.value = false;
  }
}

function close(): void {
  if (busy.value) return;
  emit('close');
}
</script>

<style scoped>
.pp-mask { position: fixed; inset: 0; z-index: 3100; display: flex; align-items: center; justify-content: center; padding: 20px; background: rgba(16, 22, 34, 0.45); }
.pp { width: min(760px, 96vw); max-height: 88vh; display: flex; flex-direction: column; background: #fff; border-radius: 16px; box-shadow: 0 24px 60px rgba(15, 23, 42, 0.32); overflow: hidden; font-family: var(--app-font, 'Microsoft YaHei', sans-serif); }
.pp-hd { display: flex; justify-content: space-between; align-items: center; padding: 14px 18px; border-bottom: 1px solid var(--app-line, #e6eaf2); background: linear-gradient(180deg, #f7f9fc, #fff); }
.pp-title { font-size: 16px; color: var(--app-brand, #1a2b5f); }
.pp-step { margin-left: 10px; font-size: 11.5px; color: #8896ab; }
.pp-x { border: 0; background: none; font-size: 15px; color: #6b7387; cursor: pointer; }
.pp-bd { padding: 14px 18px 8px; overflow: auto; }
.pp-bd--review { padding-bottom: 4px; }
.pp-row { display: flex; align-items: center; gap: 12px; margin-bottom: 12px; }
.pp-lab { width: 42px; flex: none; font-size: 13px; color: var(--app-text-sub, #5f6b80); }
.pp-seg { display: flex; gap: 8px; }
.pp-seg__btn { padding: 6px 16px; border: 1px solid var(--app-line, #e6eaf2); border-radius: 999px; background: #fff; color: #5f6b80; font-size: 13px; cursor: pointer; }
.pp-seg__btn.on { background: var(--app-brand, #1a2b5f); border-color: var(--app-brand, #1a2b5f); color: #fff; }
.pp-drop { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 4px; min-height: 84px; border: 1.5px dashed #cbd5e1; border-radius: 12px; background: #fbfcff; cursor: pointer; margin-bottom: 10px; }
.pp-drop--sm { min-height: 62px; }
.pp-drop.has-file { border-style: solid; border-color: #d5deec; background: #f4f8ff; }
.pp-drop__main { font-size: 13.5px; color: var(--app-text, #1a2030); }
.pp-drop__sub { font-size: 11.5px; color: #6b7387; }
.pp-hint { margin: 6px 0 8px; font-size: 12px; color: #5f6b80; line-height: 1.7; }
.pp-err { margin: 0 0 8px; font-size: 12.5px; color: var(--app-danger, #c2410c); }
.pp-stat { margin-bottom: 10px; font-size: 12.5px; color: #5f6b80; }
.pp-stat b { color: var(--app-brand, #1a2b5f); }
.pp-stat__warn { color: #b45309; }
.pp-list { list-style: none; margin: 0; padding: 0; }
.pp-item { border: 1px solid var(--app-line, #e6eaf2); border-radius: 10px; padding: 10px 12px; margin-bottom: 8px; }
.pp-item.is-missing { border-color: #f3d3ab; background: #fffdf8; }
.pp-item__hd { display: flex; align-items: center; gap: 8px; font-size: 11.5px; color: #8896ab; }
.pp-no { font-weight: 700; color: var(--app-brand, #1a2b5f); }
.pp-conf { border-radius: 5px; padding: 0 6px; }
.pp-conf.is-high { background: #eaf7f0; color: #0f7a4d; }
.pp-conf.is-mid { background: #fff2e3; color: #b45309; }
.pp-conf.is-low { background: #fdecea; color: #b3261e; }
.pp-opts { margin-left: auto; }
.pp-del { border: 0; background: none; color: #b3261e; font-size: 11.5px; cursor: pointer; }
.pp-stem { margin: 6px 0 8px; font-size: 13px; line-height: 1.7; color: #1a2030; }
.pp-item__ft { display: flex; align-items: center; gap: 8px; }
.pp-lab2 { font-size: 12px; color: #5f6b80; }
.pp-input { width: 90px; height: 30px; padding: 0 10px; border: 1px solid var(--app-line, #e6eaf2); border-radius: 8px; font-size: 13px; text-transform: uppercase; outline: none; }
.pp-missing { font-size: 11.5px; color: #b45309; }
.pp-done { text-align: center; padding: 26px 18px 18px; }
.pp-done__icon { width: 44px; height: 44px; margin: 0 auto 10px; border-radius: 50%; background: #eaf7f0; color: #0f7a4d; font-size: 22px; line-height: 44px; }
.pp-done b { font-size: 15px; color: var(--app-brand, #1a2b5f); }
.pp-done__sub { margin: 6px 0 0; font-size: 12px; color: #5f6b80; }
.pp-ft { display: flex; align-items: center; gap: 10px; padding: 12px 18px 16px; border-top: 1px solid var(--app-line, #e6eaf2); }
.pp-ft__hint { flex: 1; font-size: 12px; color: #8896ab; }
.pp-btn { height: 34px; padding: 0 16px; border-radius: 10px; font-size: 13px; font-weight: 600; cursor: pointer; }
.pp-btn--ghost { border: 1px solid var(--app-line, #e6eaf2); background: #fff; color: #5f6b80; }
.pp-btn--primary { border: 0; background: var(--app-brand, #1a2b5f); color: #fff; }
.pp-btn:disabled { opacity: 0.55; cursor: default; }
</style>
