<template>
  <Teleport to="body">
    <div v-if="open" class="mci-mask" @click.self="close">
      <section class="mci" role="dialog" aria-modal="true" aria-label="批量导入卡片">
        <header class="mci-head">
          <div>
            <b class="mci-title">批量导入卡片</b>
            <span class="mci-badge">只进我的资料库</span>
          </div>
          <button class="mci-x" type="button" aria-label="关闭" @click="close">✕</button>
        </header>

        <div class="mci-body">
          <div class="mci-row">
            <span class="mci-lab">科目</span>
            <div class="mci-seg">
              <button
                v-for="s in SUBJECTS"
                :key="s.value"
                type="button"
                class="mci-seg__btn"
                :class="{ on: subject === s.value }"
                :disabled="busy"
                @click="subject = s.value"
              >{{ s.label }}</button>
            </div>
          </div>

          <div class="mci-pick">
            <input ref="input" type="file" accept=".xlsx" hidden @change="onPick" />
            <button class="mci-btn mci-btn--line" type="button" :disabled="busy" @click="input?.click()">
              {{ file ? '换一个文件' : '选择 xlsx' }}
            </button>
            <button class="mci-btn mci-btn--line" type="button" :disabled="busy || tplBusy" @click="onTemplate">
              {{ tplBusy ? '生成中…' : '下载模板' }}
            </button>
            <span class="mci-file">{{ file ? `${file.name} · ${humanSize(file.size)}` : '还没选文件' }}</span>
          </div>
          <p class="mci-hint">
            模板只有表头（{{ CARD_TEMPLATE_HEADERS.join(' / ') }}）；也可以用自己的表，下一步选列映射即可。
            上限：≤500 行、≤5MB、单表一个科目。
          </p>

          <!-- 第 2 步：表头预览 + 列映射（与管理端同款） -->
          <template v-if="headers.length">
            <div class="mci-label">表头预览（{{ headers.length }} 列 · 数据 {{ rowCount }} 行）</div>
            <div class="mci-table-wrap">
              <table class="mci-table">
                <thead>
                  <tr>
                    <th v-for="(h, i) in headers.slice(0, 8)" :key="i" :class="{ key: mapping.front === i || mapping.back === i }">
                      {{ h || '（空）' }}
                    </th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="(r, ri) in previewRows" :key="ri">
                    <td v-for="(c, ci) in r.slice(0, 8)" :key="ci" :class="{ key: mapping.front === ci || mapping.back === ci }">{{ c }}</td>
                  </tr>
                </tbody>
              </table>
            </div>

            <div class="mci-map">
              <label v-for="f in FIELDS" :key="f.key" class="mci-map__item">
                <span>{{ f.label }}<i v-if="f.required">*</i></span>
                <select v-model.number="mapping[f.key]" :disabled="busy" class="mci-select">
                  <option :value="null">未选择</option>
                  <option v-for="(h, i) in headers" :key="i" :value="i">第{{ i + 1 }}列 · {{ h || '（空）' }}</option>
                </select>
              </label>
            </div>
            <p v-if="!ready" class="mci-warn">「正面」「背面」两列必须都选，且不能是同一列。</p>
          </template>

          <p v-if="error" class="mci-error">{{ error }}</p>

          <div v-if="result" class="mci-result">
            <b>已导入 {{ result.created }} 张</b>
            <span v-if="result.skipped?.length" class="mci-result__skip">跳过 {{ result.skipped.length }} 行</span>
            <ul v-if="result.skipped?.length" class="mci-list">
              <li v-for="(s, i) in result.skipped.slice(0, 8)" :key="i">第 {{ s.row }} 行：{{ s.reason }}</li>
            </ul>
          </div>
        </div>

        <footer class="mci-foot">
          <button class="mci-btn mci-btn--ghost" type="button" :disabled="busy" @click="close">关闭</button>
          <button
            class="mci-btn mci-btn--primary"
            type="button"
            :disabled="!file || !ready || busy || !!result"
            @click="submit"
          >
            {{ busy ? '导入中…' : '开始导入' }}
          </button>
        </footer>
      </section>
    </div>
  </Teleport>
</template>

<script setup lang="ts">
/**
 * 批量导入卡片（2026-11-25，学生/老师通用）
 *
 * 与管理端「批量导入卡片」保持同一套体验：下载模板 → 选文件 → 表头预览 → 列映射 → 导入。
 *
 * 关键差异：后端学生/老师接口（`/api/materials/my/upload`）**只收原始 xlsx**，没有"列映射"参数。
 * 所以映射在**前端完成**：按用户选的列把表格重排成固定 5 列（正面/背面/分类/考点/封面）再上传。
 * 好处：后端零改动、学生端也能"表头认错一眼看出来"；避免为了映射再开一套两阶段接口。
 */
import { computed, reactive, ref, watch } from 'vue';
import { ElMessage } from 'element-plus';
import { uploadMyCardsXlsx, type LibrarySubject } from '@/modules/library/api';
import { CARD_TEMPLATE_HEADERS, downloadCardTemplate } from '@/utils/cardXlsxTemplate';
import { guessXlsxMapping, isMappingReady, type XlsxMapping } from '@/utils/cardXlsx';
import { errorMessage } from '@/utils/apiError';

const props = withDefaults(
  defineProps<{ open: boolean; subject?: LibrarySubject }>(),
  { subject: 'gongzhuan' }
);
const emit = defineEmits<{ (e: 'close'): void; (e: 'done', payload: { created: number }): void }>();

const SUBJECTS = [
  { value: 'xingce' as const, label: '行测' },
  { value: 'shenlun' as const, label: '申论' },
  { value: 'gongzhuan' as const, label: '公专' }
];
const FIELDS = [
  { key: 'front' as const, label: '正面', required: true },
  { key: 'back' as const, label: '背面', required: true },
  { key: 'category' as const, label: '分类', required: false },
  { key: 'point' as const, label: '考点', required: false },
  { key: 'cover' as const, label: '封面', required: false }
];
const MAX_BYTES = 5 * 1024 * 1024;

const subject = ref<LibrarySubject>(props.subject);
const input = ref<HTMLInputElement | null>(null);
const file = ref<File | null>(null);
const headers = ref<string[]>([]);
const dataRows = ref<string[][]>([]);
const mapping = reactive<XlsxMapping>({ front: null, back: null, category: null, point: null, cover: null });
const busy = ref(false);
const tplBusy = ref(false);
const error = ref('');
const result = ref<{ created: number; skipped?: Array<{ row: number; reason: string }> } | null>(null);

const rowCount = computed(() => dataRows.value.length);
const previewRows = computed(() => dataRows.value.slice(0, 3));
const ready = computed(() => isMappingReady(mapping));

watch(
  () => props.open,
  (v) => {
    if (!v) return;
    subject.value = props.subject;
    file.value = null;
    headers.value = [];
    dataRows.value = [];
    Object.assign(mapping, { front: null, back: null, category: null, point: null, cover: null });
    error.value = '';
    result.value = null;
    if (input.value) input.value.value = '';
  }
);

function humanSize(n: number): string {
  return n < 1024 * 1024 ? `${Math.max(1, Math.round(n / 1024))} KB` : `${(n / 1024 / 1024).toFixed(1)} MB`;
}

async function onPick(e: Event): Promise<void> {
  const f = (e.target as HTMLInputElement).files?.[0];
  if (!f) return;
  if (!/\.xlsx$/i.test(f.name)) {
    error.value = '只支持 .xlsx（.xls / .csv 请先另存为 xlsx）';
    return;
  }
  if (f.size > MAX_BYTES) {
    error.value = '文件超过 5MB';
    return;
  }
  error.value = '';
  result.value = null;
  file.value = f;
  busy.value = true;
  try {
    const XLSX = await import('xlsx');
    const buf = await f.arrayBuffer();
    const wb = XLSX.read(buf, { type: 'array' });
    const ws = wb.Sheets[wb.SheetNames[0]];
    const matrix = XLSX.utils.sheet_to_json<string[]>(ws, { header: 1, blankrows: false, defval: '' });
    if (!matrix.length) {
      error.value = '这张表是空的';
      headers.value = [];
      return;
    }
    headers.value = (matrix[0] as unknown as string[]).map((c) => String(c ?? '').trim());
    dataRows.value = (matrix.slice(1) as unknown as string[][]).map((r) => (Array.isArray(r) ? r.map((c) => String(c ?? '')) : []));
    if (dataRows.value.length > 500) {
      error.value = '超过 500 行，请拆分后再导入';
    }
    Object.assign(mapping, guessXlsxMapping(headers.value));
  } catch (e) {
    error.value = errorMessage(e, '读取表格失败，请确认是 xlsx');
  } finally {
    busy.value = false;
  }
}

async function onTemplate(): Promise<void> {
  if (tplBusy.value) return;
  tplBusy.value = true;
  try {
    await downloadCardTemplate();
  } finally {
    tplBusy.value = false;
  }
}

function cell(r: string[], idx: number | null): string {
  if (idx == null || idx < 0) return '';
  return (r[idx] || '').trim();
}

async function submit(): Promise<void> {
  if (!file.value || !ready.value || busy.value) return;
  busy.value = true;
  error.value = '';
  try {
    const XLSX = await import('xlsx');
    // 按映射重排成固定 5 列，正面/背面必须有值（与后端校验一致）
    const out: string[][] = [[...CARD_TEMPLATE_HEADERS]];
    for (const r of dataRows.value) {
      const front = cell(r, mapping.front);
      const back = cell(r, mapping.back);
      if (!front || !back) continue;
      out.push([
        front,
        back,
        cell(r, mapping.category),
        cell(r, mapping.point),
        cell(r, mapping.cover)
      ]);
    }
    if (out.length <= 1) {
      error.value = '按当前映射没有可导入的行（正面/背面为空）';
      return;
    }
    const ws = XLSX.utils.aoa_to_sheet(out);
    const wb = XLSX.utils.book_new();
    XLSX.utils.book_append_sheet(wb, ws, '卡片');
    const bytes = XLSX.write(wb, { bookType: 'xlsx', type: 'array' }) as ArrayBuffer;
    const normalized = new File([bytes], file.value.name, {
      type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    });
    const res = await uploadMyCardsXlsx(normalized, subject.value);
    result.value = { created: Number(res?.created || 0), skipped: (res?.skipped as Array<{ row: number; reason: string }>) || [] };
    ElMessage.success(`已导入 ${result.value.created} 张到「我的专属资料」`);
    emit('done', { created: result.value.created });
  } catch (e) {
    error.value = errorMessage(e, '导入失败，请稍后重试');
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
.mci-mask {
  position: fixed;
  inset: 0;
  z-index: 3000;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 20px;
  background: rgba(16, 22, 34, 0.45);
}
.mci {
  width: min(860px, 96vw);
  max-height: 90vh;
  display: flex;
  flex-direction: column;
  background: #fff;
  border-radius: 16px;
  box-shadow: 0 24px 60px rgba(15, 23, 42, 0.32);
  overflow: hidden;
  font-family: var(--app-font, 'Microsoft YaHei', sans-serif);
}
.mci-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 14px 18px;
  border-bottom: 1px solid var(--app-line, #e6eaf2);
  background: linear-gradient(180deg, #f7f9fc, #fff);
}
.mci-title {
  font-size: 16px;
  color: var(--app-brand, #1a2b5f);
}
.mci-badge {
  margin-left: 8px;
  font-size: 11.5px;
  font-weight: 600;
  color: #b45309;
  background: #fff2e3;
  border: 1px solid #f3d3ab;
  border-radius: 6px;
  padding: 1px 7px;
}
.mci-x {
  border: 0;
  background: none;
  font-size: 15px;
  color: var(--app-text-weak, #6b7387);
  cursor: pointer;
}
.mci-body {
  padding: 14px 18px 6px;
  overflow: auto;
}
.mci-row {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 12px;
}
.mci-lab {
  width: 42px;
  flex: none;
  font-size: 13px;
  color: var(--app-text-sub, #5f6b80);
}
.mci-seg {
  display: flex;
  gap: 8px;
}
.mci-seg__btn {
  padding: 6px 16px;
  border: 1px solid var(--app-line, #e6eaf2);
  border-radius: 999px;
  background: #fff;
  color: var(--app-text-sub, #5f6b80);
  font-size: 13px;
  cursor: pointer;
}
.mci-seg__btn.on {
  background: var(--app-brand, #1a2b5f);
  border-color: var(--app-brand, #1a2b5f);
  color: #fff;
}
.mci-pick {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.mci-file {
  font-size: 12.5px;
  color: var(--app-text-sub, #5f6b80);
}
.mci-hint {
  margin: 8px 0 12px;
  font-size: 12px;
  line-height: 1.7;
  color: var(--app-text-sub, #5f6b80);
}
.mci-label {
  font-size: 12.5px;
  font-weight: 700;
  color: var(--app-text-mid, #2b3244);
  margin-bottom: 6px;
}
.mci-table-wrap {
  border: 1px solid var(--app-line, #e6eaf2);
  border-radius: 10px;
  overflow: auto;
  margin-bottom: 10px;
}
.mci-table {
  border-collapse: collapse;
  font-size: 12px;
  width: 100%;
}
.mci-table th,
.mci-table td {
  border-bottom: 1px solid var(--app-line-soft, #eef1f7);
  padding: 6px 9px;
  text-align: left;
  white-space: nowrap;
  max-width: 180px;
  overflow: hidden;
  text-overflow: ellipsis;
  color: var(--app-text-sub, #5f6b80);
}
.mci-table th {
  background: #f7f9fc;
  color: var(--app-text, #1a2030);
}
.mci-table .key {
  background: #eef4ff;
  color: var(--app-brand, #1a2b5f);
}
.mci-map {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(160px, 1fr));
  gap: 10px;
  margin-bottom: 8px;
}
.mci-map__item {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 12.5px;
  color: var(--app-text-sub, #5f6b80);
}
.mci-map__item i {
  color: var(--app-danger, #c2410c);
  font-style: normal;
}
.mci-select {
  height: 34px;
  border: 1px solid var(--app-line, #e6eaf2);
  border-radius: 9px;
  padding: 0 8px;
  font-size: 12.5px;
  background: #fff;
}
.mci-warn {
  margin: 0 0 8px;
  font-size: 12px;
  color: var(--app-warn, #b45309);
}
.mci-error {
  margin: 0 0 8px;
  font-size: 12.5px;
  color: var(--app-danger, #c2410c);
}
.mci-result {
  margin: 4px 0 10px;
  padding: 10px 12px;
  border: 1px solid #bfe6cf;
  background: #f6fdf9;
  border-radius: 10px;
  font-size: 13px;
  color: var(--app-ok, #0f7a4d);
}
.mci-result__skip {
  margin-left: 8px;
  color: var(--app-warn, #b45309);
}
.mci-list {
  margin: 6px 0 0;
  padding-left: 18px;
  font-size: 12px;
  color: var(--app-text-sub, #5f6b80);
}
.mci-foot {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
  padding: 12px 18px 16px;
  border-top: 1px solid var(--app-line, #e6eaf2);
}
.mci-btn {
  height: 36px;
  padding: 0 18px;
  border-radius: 10px;
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
}
.mci-btn--line {
  border: 1px solid var(--app-line, #e6eaf2);
  background: #fff;
  color: var(--app-text, #1a2030);
}
.mci-btn--ghost {
  border: 1px solid var(--app-line, #e6eaf2);
  background: #fff;
  color: var(--app-text-sub, #5f6b80);
}
.mci-btn--primary {
  border: 0;
  background: var(--app-brand, #1a2b5f);
  color: #fff;
}
.mci-btn:disabled {
  opacity: 0.55;
  cursor: default;
}
</style>
