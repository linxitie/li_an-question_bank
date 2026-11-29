<template>
  <div class="tm-page">
    <header class="tm-head">
      <div>
        <h1>我的资料</h1>
        <p class="tm-sub">
          上传与管理端同一套（讲义 / 文章 / 试卷），<b>只进你自己的资料库</b>；
          要给学生，就在右侧「发布资料」里选人发布。
        </p>
      </div>
      <div class="tm-actions">
        <button class="tm-btn tm-btn--primary" type="button" @click="batchOpen = true">＋ 上传资料</button>
        <button class="tm-btn" type="button" @click="cardImportOpen = true">批量导入卡片</button>
        <!-- T72：与管理端同款「导入资料」（多文件、可解析；老师导入即私有归属） -->
        <button class="tm-btn" type="button" @click="batchAdminOpen = true">导入资料</button>
        <!-- D79（2026-11-27）：与学生端同口径 —— 工具条不再放「解析试卷建卷」，
             它降级为「＋ 上传资料」弹窗里的次要链接，避免两个"建卷"入口并存。 -->
        <router-link class="tm-btn tm-btn--link" to="/teacher/publish">发布资料 →</router-link>
      </div>
    </header>

    <nav class="tm-tabs">
      <button
        v-for="s in SUBJECTS"
        :key="s.value"
        type="button"
        class="tm-tab"
        :class="{ on: subject === s.value }"
        @click="switchSubject(s.value)"
      >{{ s.label }}</button>
      <span class="tm-count">共 {{ items.length }} 份 · 仅自己可见</span>
    </nav>

    <p v-if="loading" class="tm-state">加载中…</p>
    <p v-else-if="!items.length" class="tm-state">
      还没有资料。点「上传资料」上传讲义/文章/试卷，或「批量导入卡片」导入表格。
    </p>

    <div v-else class="tm-grid">
      <article v-for="it in items" :key="it.id" class="tm-card">
        <div class="tm-card__top">
          <span class="tm-tag">{{ typeLabel(it.type) }}</span>
          <span class="tm-tag tm-tag--private">私有</span>
        </div>
        <h3 :title="it.title">{{ it.title }}</h3>
        <p class="tm-card__meta">{{ it.has_files ? `共 ${it.file_count} 份原件` : '暂无原件' }}</p>
        <div class="tm-card__actions">
          <router-link class="tm-mini" :to="`/teacher/publish?materialId=${it.id}`">发布</router-link>
          <button class="tm-mini tm-mini--ghost" type="button" @click="openPreview(it)">预览</button>
          <button class="tm-mini tm-mini--ghost" type="button" @click="openMeta(it)">改信息</button>
        </div>
      </article>
    </div>

    <PrivateBatchUpload
      :open="batchOpen"
      :subject="subject"
      @close="batchOpen = false"
      @done="reload"
      @open-parse="startParseFromUpload"
    />
    <PaperParseDialog
      :open="parseOpen"
      :subject="subject"
      @close="parseOpen = false"
      @done="onPaperBuilt"
    />
    <MaterialBatchUpload
      :open="batchAdminOpen"
      preset-type="lecture"
      title="导入资料"
      @close="batchAdminOpen = false"
      @done="reload"
    />
    <MaterialPreviewDrawer
      :open="previewOpen"
      :preview="previewData"
      :loading="previewLoading"
      @close="previewOpen = false"
    />

    <!-- T72：改信息（只给常用三字段，避免老师面对管理端全量表单） -->
    <div v-if="metaOpen" class="tm-mask" @click.self="metaOpen = false">
      <section class="tm-dialog">
        <header class="tm-dialog__hd">
          <b>改信息</b>
          <button class="tm-dialog__x" type="button" @click="metaOpen = false">✕</button>
        </header>
        <div class="tm-dialog__bd">
          <label class="tm-field"><span>标题</span>
            <input v-model="metaForm.title" class="tm-input" maxlength="200" />
          </label>
          <label class="tm-field"><span>分类</span>
            <input v-model="metaForm.category" class="tm-input" placeholder="如 基础知识" />
          </label>
          <label class="tm-field"><span>摘要</span>
            <textarea v-model="metaForm.summary" class="tm-input tm-input--area" rows="3" maxlength="500" />
          </label>
          <p v-if="metaError" class="tm-field__err">{{ metaError }}</p>
        </div>
        <footer class="tm-dialog__ft">
          <button class="tm-btn" type="button" @click="metaOpen = false">取消</button>
          <button class="tm-btn tm-btn--primary" type="button" :disabled="metaBusy" @click="saveMeta">
            {{ metaBusy ? '保存中…' : '保存' }}
          </button>
        </footer>
      </section>
    </div>
    <MyCardImportDialog :open="cardImportOpen" :subject="subject" @close="cardImportOpen = false" @done="reload" />
  </div>
</template>

<script setup lang="ts">
/**
 * 老师端「我的资料」（2026-11-25，需求③）
 *
 * 与学生端完全同构：两个上传入口（上传资料 / 批量导入卡片）+ 我的私有列表。
 * 老师多一个能力：每张卡上「发布」→ 进独立发布页（D30）选人下发。
 */
import { computed, onMounted, reactive, ref } from 'vue';
import { ElMessage } from 'element-plus';
import {
  fetchAdminMaterialList,
  fetchMaterialPreview,
  updateMaterial,
  type LibraryMaterial,
  type LibrarySubject,
  type MaterialPreview
} from '@/modules/library/api';
import PrivateBatchUpload from '@/components/materials/PrivateBatchUpload.vue';
import MaterialBatchUpload from '@/components/admin/MaterialBatchUpload.vue';
import MaterialPreviewDrawer from '@/components/admin/MaterialPreviewDrawer.vue';
import PaperParseDialog from '@/components/materials/PaperParseDialog.vue';
import { errorMessage } from '@/utils/apiError';
import MyCardImportDialog from '@/components/materials/MyCardImportDialog.vue';


const SUBJECTS = [
  { value: 'xingce' as const, label: '行测' },
  { value: 'shenlun' as const, label: '申论' },
  { value: 'gongzhuan' as const, label: '公专' }
];
const subject = ref<LibrarySubject>('gongzhuan');
const items = ref<LibraryMaterial[]>([]);
const loading = ref(false);
const batchOpen = ref(false);
const cardImportOpen = ref(false);
/* T72：管理端同款三入口 */
const batchAdminOpen = ref(false);
/* T70：解析试卷建卷 */
const parseOpen = ref(false);
const previewOpen = ref(false);
const previewLoading = ref(false);
const previewData = ref<MaterialPreview | null>(null);
const metaOpen = ref(false);
const metaBusy = ref(false);
const metaError = ref('');
const metaId = ref<number | null>(null);
const metaForm = reactive({ title: '', category: '', summary: '' });

const typeLabel = (t: string) =>
  ({ article: '文章', lecture: '讲义', paper: '试卷', card: '卡片' } as Record<string, string>)[t] || '资料';

async function reload(): Promise<void> {
  loading.value = true;
  try {
    // T72：老师页展示我的资料要用管理端列表口径（含未上架草稿 status=0），
    // 否则刚导入的资料因为未上架而看不到；服务端已按 owner 过滤，只出本人的。
    const res = await fetchAdminMaterialList({ subject: subject.value, page_size: 50 } as never);
    items.value = ((res as unknown as { items?: LibraryMaterial[] }).items || []);
  } catch (e) {
    console.warn('[TeacherMaterials] 加载失败', e);
  } finally {
    loading.value = false;
  }
}

function switchSubject(s: LibrarySubject): void {
  subject.value = s;
  void reload();
}

/* ---------------- T72：预览 / 改信息 ---------------- */
async function openPreview(it: LibraryMaterial): Promise<void> {
  previewOpen.value = true;
  previewLoading.value = true;
  previewData.value = null;
  try {
    previewData.value = await fetchMaterialPreview(it.id);
  } catch (e) {
    ElMessage.error(errorMessage(e, '预览加载失败'));
    previewOpen.value = false;
  } finally {
    previewLoading.value = false;
  }
}

function openMeta(it: LibraryMaterial): void {
  metaId.value = it.id;
  metaForm.title = it.title || '';
  metaForm.category = it.category || '';
  metaForm.summary = it.summary || '';
  metaError.value = '';
  metaOpen.value = true;
}

async function saveMeta(): Promise<void> {
  if (!metaId.value || metaBusy.value) return;
  if (!metaForm.title.trim()) {
    metaError.value = '标题不能为空';
    return;
  }
  metaBusy.value = true;
  metaError.value = '';
  try {
    await updateMaterial(metaId.value, {
      title: metaForm.title.trim(),
      category: metaForm.category.trim() || null,
      summary: metaForm.summary.trim() || null
    });
    ElMessage.success('已保存');
    metaOpen.value = false;
    await reload();
  } catch (e) {
    metaError.value = errorMessage(e, '保存失败');
  } finally {
    metaBusy.value = false;
  }
}

async function onPaperBuilt(payload: { count: number }): Promise<void> {
  // 注意：这里不要立刻关弹窗 —— 弹窗要留在第 3 步显示"已建卷"，由用户点"知道了"再关，
  // 否则用户看不到成功反馈（首版就是这里直接关掉，验收时拿不到完成态）。
  await reload();
  ElMessage.success(`已建卷（${payload.count} 题），可以发布或直接进入考试`);
  await reload();
}

onMounted(reload);

/**
 * D79（2026-11-27）：从「上传资料」弹窗的次要链接进入三步解析建卷。
 * 必须先关上传弹窗，否则两层 fixed 遮罩叠在一起，解析弹窗点不到。
 */
function startParseFromUpload(): void {
  batchOpen.value = false;
  parseOpen.value = true;
}
</script>

<style scoped>
.tm-page {
  max-width: 1200px;
  margin: 0 auto;
  padding: 22px 20px 48px;
  font-family: var(--app-font, 'Microsoft YaHei', sans-serif);
}
.tm-head {
  display: flex;
  justify-content: space-between;
  gap: 16px;
  align-items: flex-start;
  flex-wrap: wrap;
}
.tm-head h1 {
  margin: 0 0 6px;
  font-size: 20px;
  color: var(--app-brand, #1a2b5f);
}
.tm-sub {
  margin: 0;
  font-size: 12.5px;
  line-height: 1.7;
  color: var(--app-text-sub, #5f6b80);
}
.tm-actions {
  display: flex;
  gap: 10px;
  flex-wrap: wrap;
}
.tm-btn {
  height: 36px;
  padding: 0 16px;
  border: 1px solid var(--app-line, #e6eaf2);
  border-radius: 10px;
  background: #fff;
  color: var(--app-text, #1a2030);
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  text-decoration: none;
}
.tm-btn--primary {
  background: var(--app-brand, #1a2b5f);
  border-color: var(--app-brand, #1a2b5f);
  color: #fff;
}
.tm-btn--link {
  color: var(--app-strong, #2c58be);
}
.tm-tabs {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 18px 0 14px;
}
.tm-tab {
  padding: 6px 18px;
  border: 1px solid var(--app-line, #e6eaf2);
  border-radius: 999px;
  background: #fff;
  color: var(--app-text-sub, #5f6b80);
  font-size: 13px;
  cursor: pointer;
}
.tm-tab.on {
  background: var(--app-brand, #1a2b5f);
  border-color: var(--app-brand, #1a2b5f);
  color: #fff;
}
.tm-count {
  margin-left: auto;
  font-size: 12px;
  color: var(--app-text-weak, #6b7387);
}
.tm-state {
  padding: 32px 0;
  text-align: center;
  font-size: 13px;
  color: var(--app-text-sub, #5f6b80);
}
.tm-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(260px, 1fr));
  gap: 14px;
}
.tm-card {
  background: #fff;
  border: 1px solid var(--app-line, #e6eaf2);
  border-radius: 14px;
  box-shadow: var(--app-shadow-card, 0 2px 12px rgba(16, 42, 71, 0.06));
  padding: 14px 16px;
}
.tm-card__top {
  display: flex;
  gap: 6px;
  margin-bottom: 8px;
}
.tm-tag {
  font-size: 11.5px;
  color: var(--app-brand, #1a2b5f);
  background: var(--app-brand-weak, #eef2f9);
  border: 1px solid var(--app-brand-line, #d5deec);
  border-radius: 6px;
  padding: 1px 7px;
}
.tm-tag--private {
  color: #b45309;
  background: #fff2e3;
  border-color: #f3d3ab;
}
.tm-card h3 {
  margin: 0 0 6px;
  font-size: 14.5px;
  line-height: 1.5;
  color: var(--app-text, #1a2030);
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.tm-card__meta {
  margin: 0 0 10px;
  font-size: 12px;
  color: var(--app-text-sub, #5f6b80);
}
.tm-card__actions {
  display: flex;
  gap: 8px;
}
.tm-mini {
  padding: 6px 14px;
  border: 1px solid var(--app-brand, #1a2b5f);
  border-radius: 9px;
  background: var(--app-brand, #1a2b5f);
  color: #fff;
  font-size: 12.5px;
  text-decoration: none;
  cursor: pointer;
}
.tm-mask {
  position: fixed;
  inset: 0;
  z-index: 3000;
  display: flex;
  align-items: center;
  justify-content: center;
  background: rgba(16, 22, 34, 0.45);
}
.tm-dialog {
  width: min(520px, 94vw);
  background: #fff;
  border-radius: 16px;
  box-shadow: 0 24px 60px rgba(15, 23, 42, 0.32);
  overflow: hidden;
}
.tm-dialog__hd {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 14px 18px;
  border-bottom: 1px solid var(--app-line, #e6eaf2);
  font-size: 15px;
  color: var(--app-brand, #1a2b5f);
}
.tm-dialog__x {
  border: 0;
  background: none;
  font-size: 15px;
  color: #6b7387;
  cursor: pointer;
}
.tm-dialog__bd {
  padding: 14px 18px 6px;
}
.tm-dialog__ft {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
  padding: 12px 18px 16px;
  border-top: 1px solid var(--app-line, #e6eaf2);
}
.tm-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-bottom: 12px;
  font-size: 12.5px;
  color: var(--app-text-sub, #5f6b80);
}
.tm-input {
  height: 36px;
  padding: 0 12px;
  border: 1px solid var(--app-line, #e6eaf2);
  border-radius: 10px;
  font-size: 13px;
  outline: none;
  font-family: inherit;
}
.tm-input--area {
  height: auto;
  padding: 8px 12px;
  line-height: 1.7;
  resize: vertical;
}
.tm-field__err {
  margin: 0 0 8px;
  font-size: 12.5px;
  color: var(--app-danger, #c2410c);
}
.tm-mini--ghost {
  background: #fff;
  color: var(--app-text-sub, #5f6b80);
  border-color: var(--app-line, #e6eaf2);
}
</style>
