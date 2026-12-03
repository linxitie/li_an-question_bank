<template>
  <Teleport to="body">
    <div v-if="visible" class="pcv2-mask" @click.self="close">
      <section class="pcv2-modal">
        <header class="pcv2-head">
          <h3>发布新帖</h3>
          <button type="button" class="pcv2-close" @click.stop.prevent="close">×</button>
        </header>

        <div class="pcv2-body">
          <div class="pcv2-input-box">
            <textarea
              ref="textareaRef"
              v-model="content"
              class="pcv2-textarea"
              :maxlength="maxContent"
              placeholder="说点什么……"
              @paste="onPaste"
            ></textarea>
            <div class="pcv2-input-tools">
              <button type="button" title="表情 / 表情包" @click="showEmoji = !showEmoji">😊</button>
              <button
                type="button"
                class="pcv2-plus"
                title="上传文件：图片 png/jpg/gif/webp（≤5MB）、视频 mp4/webm/mov（≤200MB）、文档 doc/docx/pdf/xls/xlsx/ppt/pptx/txt/csv/md/zip/rar/7z（≤20MB）"
                @click="pickFile"
              >＋</button>
            </div>
            <div v-if="showEmoji" class="pcv2-emoji">
              <EmojiStickerPicker @select="insertEmoji" @close="showEmoji = false" />
            </div>
          </div>

          <div v-if="attachments.length" class="pcv2-files">
            <span v-for="(att, i) in attachments" :key="att.url" class="pcv2-file">
              {{ fileIcon(att.name) }} {{ att.name }}
              <button type="button" @click="attachments.splice(i, 1)">×</button>
            </span>
          </div>

          <div class="pcv2-bottom">
            <div class="pcv2-scope">
              <span class="pcv2-scope-title">可见范围</span>
              <div class="pcv2-pills">
                <button type="button" :class="{ on: visibility === 'ALL' }" @click="visibility = 'ALL'">全站可见</button>
                <button type="button" :class="{ on: visibility === 'CLASSES' }" :disabled="!classes.length" @click="visibility = 'CLASSES'">仅指定班级</button>
              </div>
              <div v-if="visibility === 'CLASSES'" class="pcv2-classes">
                <label v-for="c in classes" :key="c"><input v-model="visibleClasses" type="checkbox" :value="c" />{{ c }}</label>
              </div>
            </div>
            <div class="pcv2-actions">
              <button type="button" class="pcv2-btn" @click="openDraftBox">草稿箱</button>
              <button type="button" class="pcv2-btn" :disabled="savingDraft || !canSave" @click="saveDraft">{{ savingDraft ? '保存中…' : '存为草稿' }}</button>
              <button type="button" class="pcv2-btn primary" :disabled="submitting || !canPublish" @click="submit">发表</button>
            </div>
          </div>
          <p v-if="error" class="pcv2-error">{{ error }}</p>
          <p class="pcv2-hint">正文、图片、视频或文件至少填一项；只上传文件/图片也可以发布。</p>
        </div>

        <div v-if="draftOpen" class="pcv2-draft-mask" @click.self="draftOpen = false">
          <section class="pcv2-draft-card">
            <header>
              <div><h3>草稿箱</h3><p>只显示你本人保存的草稿，最多保留最近 20 条</p></div>
              <button type="button" @click="draftOpen = false">×</button>
            </header>
            <div class="pcv2-draft-list">
              <div v-for="d in drafts" :key="d.draftId" class="pcv2-draft-row" :class="{ selected: selectedDraftId === d.draftId }" @click="selectedDraftId = d.draftId">
                <input type="radio" :checked="selectedDraftId === d.draftId" />
                <div class="pcv2-draft-main">
                  <small>{{ formatDraftTime(d.updateTime) }} · 正文 {{ plainLength(d.content) }} 字 · {{ d.attachments.length }} 个附件</small>
                  <em>{{ draftExcerpt(d) }}</em>
                </div>
                <div class="pcv2-draft-actions">
                  <button type="button" @click.stop="loadDraft(d)">载入</button>
                  <button type="button" class="danger" @click.stop="removeDraft(d)">删除</button>
                </div>
              </div>
              <p v-if="draftsLoading" class="pcv2-empty">加载中…</p>
              <p v-else-if="!drafts.length" class="pcv2-empty">还没有草稿</p>
            </div>
            <footer>
              <span>载入后会替换当前编辑内容</span>
              <button type="button" @click="draftOpen = false">关闭</button>
            </footer>
          </section>
        </div>

        <input ref="fileInputRef" type="file" multiple hidden accept=".doc,.docx,.pdf,.xls,.xlsx,.ppt,.pptx,.txt,.csv,.md,.zip,.rar,.7z,image/png,image/jpeg,image/gif,image/webp,video/mp4,video/webm,video/quicktime" @change="onFileChange" />
      </section>
    </div>
  </Teleport>
</template>

<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue';
import { ElMessage, ElMessageBox } from 'element-plus';
import EmojiStickerPicker from '@/components/forum/EmojiStickerPicker.vue';
import { fileIcon, isImageFile, isVideoFile, isDocFile, MAX_DOC_SIZE, MAX_VIDEO_SIZE, uploadForumFile } from '@/components/forum/fileUtils';
import { MAX_IMAGE_SIZE, uploadForumImage, type ForumImageAttachment } from '@/components/forum/imageUtils';
import { deleteMyForumDraftById, listMyForumDrafts, saveMyForumDraft, type ForumDraft } from '@/modules/community/api';
import type { PostDraft } from './PostComposer.vue';

const props = withDefaults(defineProps<{
  visible: boolean;
  canPin?: boolean;
  classes?: string[];
  submitting?: boolean;
  maxContent?: number;
  maxAttachments?: number;
}>(), {
  canPin: false,
  classes: () => [],
  submitting: false,
  maxContent: 5000,
  maxAttachments: 10
});
const emit = defineEmits<{
  (e: 'update:visible', v: boolean): void;
  (e: 'submit', v: PostDraft): void;
}>();

const content = ref('');
const attachments = ref<ForumImageAttachment[]>([]);
const visibility = ref<'ALL' | 'CLASSES'>('ALL');
const visibleClasses = ref<string[]>([]);
const showEmoji = ref(false);
const error = ref('');
const textareaRef = ref<HTMLTextAreaElement | null>(null);
const fileInputRef = ref<HTMLInputElement | null>(null);
const uploading = ref(false);
const savingDraft = ref(false);
const draftsLoading = ref(false);
const draftOpen = ref(false);
const drafts = ref<ForumDraft[]>([]);
const selectedDraftId = ref<number | null>(null);
const currentDraftId = ref<number | null>(null);

const canSave = computed(() => Boolean(content.value.trim() || attachments.value.length));
const canPublish = computed(() => canSave.value && !uploading.value);

function plainLength(html: string): number {
  return String(html || '').replace(/<[^>]+>/g, '').replace(/\s+/g, '').length;
}
function draftExcerpt(d: ForumDraft): string {
  const text = plainLength(d.content) ? String(d.content).replace(/<[^>]+>/g, '').trim() : (d.attachments[0]?.name || '仅附件');
  return text.length > 42 ? text.slice(0, 42) + '…' : text;
}
function formatDraftTime(value?: string | null): string {
  if (!value) return '刚刚';
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return '刚刚';
  return d.toLocaleString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' });
}

function close(): void { emit('update:visible', false); }

async function loadDrafts(): Promise<void> {
  draftsLoading.value = true;
  try {
    drafts.value = await listMyForumDrafts();
  } catch {
    drafts.value = [];
  } finally {
    draftsLoading.value = false;
  }
}

watch(() => props.visible, (open) => {
  if (!open) return;
  content.value = '';
  attachments.value = [];
  visibility.value = 'ALL';
  visibleClasses.value = [];
  currentDraftId.value = null;
  selectedDraftId.value = null;
  showEmoji.value = false;
  error.value = '';
  void loadDrafts();
}, { immediate: true });

function insertEmoji(payload: { type: 'emoji' | 'sticker'; value: string }): void {
  const text = payload.type === 'emoji' ? payload.value : '[[' + 'sticker:' + payload.value + ']]';
  const el = textareaRef.value;
  if (!el) { content.value += text; return; }
  const start = el.selectionStart ?? content.value.length;
  const end = el.selectionEnd ?? start;
  content.value = content.value.slice(0, start) + text + content.value.slice(end);
  nextTick(() => {
    el.focus();
    el.selectionStart = el.selectionEnd = start + text.length;
  });
  showEmoji.value = false;
}

function pickFile(): void { fileInputRef.value?.click(); }

async function onPaste(event: ClipboardEvent): Promise<void> {
  const files = Array.from(event.clipboardData?.files || []);
  if (!files.length) return;
  event.preventDefault();
  await addFiles(files);
}

async function onFileChange(event: Event): Promise<void> {
  const files = Array.from((event.target as HTMLInputElement).files || []);
  (event.target as HTMLInputElement).value = '';
  await addFiles(files);
}

async function addFiles(files: File[]): Promise<void> {
  if (!files.length) return;
  if (uploading.value) return;
  error.value = '';
  if (attachments.value.length + files.length > props.maxAttachments) {
    error.value = '最多上传 ' + props.maxAttachments + ' 个附件';
    return;
  }
  for (const file of files) {
    if (isImageFile(file.name) && file.size > MAX_IMAGE_SIZE) { error.value = file.name + ' 超过 5MB'; return; }
    if (isVideoFile(file.name) && file.size > MAX_VIDEO_SIZE) { error.value = file.name + ' 超过 200MB'; return; }
    if (isDocFile(file.name) && file.size > MAX_DOC_SIZE) { error.value = file.name + ' 超过 20MB'; return; }
    if (!isImageFile(file.name) && !isVideoFile(file.name) && !isDocFile(file.name)) { error.value = file.name + ' 格式不支持'; return; }
  }
  uploading.value = true;
  try {
    for (const file of files) {
      const att = isImageFile(file.name) ? await uploadForumImage(file) : await uploadForumFile(file);
      attachments.value.push(att);
    }
  } catch (e: any) {
    error.value = e?.message || '上传失败';
  } finally {
    uploading.value = false;
  }
}

function openDraftBox(): void {
  draftOpen.value = true;
  void loadDrafts();
}

function applyDraft(d: ForumDraft): void {
  content.value = d.content || '';
  attachments.value = [...(d.attachments || [])];
  visibility.value = d.visibility === 'CLASSES' ? 'CLASSES' : 'ALL';
  visibleClasses.value = [...(d.visibleClasses || [])];
  currentDraftId.value = d.draftId;
  selectedDraftId.value = d.draftId;
  error.value = '';
}

function loadDraft(d: ForumDraft): void {
  applyDraft(d);
  draftOpen.value = false;
}

async function removeDraft(d: ForumDraft): Promise<void> {
  try {
    await ElMessageBox.confirm('删除后不可恢复，确定永久删除这条草稿？', '删除草稿', { type: 'warning', confirmButtonText: '永久删除', cancelButtonText: '取消' });
  } catch { return; }
  await deleteMyForumDraftById(d.draftId);
  if (currentDraftId.value === d.draftId) currentDraftId.value = null;
  drafts.value = drafts.value.filter((item) => item.draftId !== d.draftId);
  ElMessage.success('草稿已删除');
}

async function saveDraft(): Promise<void> {
  if (!canSave.value) { error.value = '正文或附件至少填写一项'; return; }
  savingDraft.value = true;
  error.value = '';
  try {
    const saved = await saveMyForumDraft({
      draft_id: currentDraftId.value || undefined,
      title: '',
      content: content.value,
      content_format: 'TEXT',
      attachments: attachments.value,
      visibility: visibility.value,
      visible_classes: visibility.value === 'CLASSES' ? visibleClasses.value : [],
      is_top: false
    });
    currentDraftId.value = saved.draftId;
    ElMessage.success('已保存到草稿箱');
    await loadDrafts();
  } catch (e: any) {
    error.value = e?.message || '保存草稿失败';
  } finally {
    savingDraft.value = false;
  }
}

function validate(): boolean {
  if (!canPublish.value) { error.value = '正文或附件至少填写一项'; return false; }
  if (visibility.value === 'CLASSES' && !visibleClasses.value.length) { error.value = '请选择至少一个班级'; return false; }
  return true;
}

function submit(): void {
  if (!validate()) return;
  emit('submit', {
    title: '',
    content: content.value,
    contentFormat: 'TEXT',
    attachments: [...attachments.value],
    visibility: visibility.value,
    visibleClasses: visibility.value === 'CLASSES' ? [...visibleClasses.value] : [],
    isTop: false,
    pinDays: 0,
    aiTitleEnabled: false,
    titleFromAi: false
  });
}
</script>

<style scoped>
.pcv2-mask{position:fixed;inset:0;z-index:3000;background:rgba(12,26,44,.38);display:flex;align-items:center;justify-content:center;padding:24px}
.pcv2-modal{width:min(720px,calc(100vw - 44px));max-height:94vh;background:#fff;border-radius:14px;box-shadow:0 24px 70px rgba(15,23,42,.28);display:flex;flex-direction:column;overflow:hidden}
.pcv2-head{display:flex;justify-content:space-between;align-items:center;padding:18px 20px 12px}
.pcv2-head h3{margin:0;font-size:17px;font-weight:600;color:#1e2a3f}.pcv2-close{border:0;background:transparent;font-size:24px;color:#8c97aa;cursor:pointer}
.pcv2-body{padding:0 20px 18px;overflow-y:auto}
.pcv2-input-box{border:1px solid #cfd6e2;border-radius:4px;position:relative;min-height:380px}
.pcv2-textarea{width:100%;min-height:370px;border:0;outline:none;resize:none;padding:18px 20px 52px;font:inherit;font-size:15px;line-height:1.75;color:#1e2a3f;background:#fff;box-sizing:border-box;border-radius:4px}
.pcv2-textarea::placeholder{color:#8c97aa}
.pcv2-input-tools{position:absolute;left:16px;bottom:12px;display:flex;gap:14px}.pcv2-input-tools button{border:0;background:transparent;font-size:22px;cursor:pointer;color:#64748b;padding:0}
.pcv2-emoji{position:absolute;left:12px;bottom:48px;z-index:20}
.pcv2-emoji :deep(.emoji-panel){width:300px!important;max-width:calc(100vw - 40px)!important;height:270px!important;max-height:270px!important}
.pcv2-emoji :deep(.emoji-grid){max-height:205px!important;padding:6px!important;gap:2px!important}
.pcv2-emoji :deep(.emoji-cell){font-size:18px!important;padding:4px 0!important}
.pcv2-emoji :deep(.emoji-tabs){padding:4px 6px!important}
.pcv2-emoji :deep(.emoji-tab){font-size:11px!important;padding:2px 6px!important}
.pcv2-emoji :deep(.emoji-close){font-size:15px!important}
.pcv2-files{display:flex;flex-wrap:wrap;gap:8px;margin:10px 0 0}
.pcv2-file{display:inline-flex;align-items:center;gap:6px;padding:6px 9px;border-radius:7px;background:#f4f7fb;font-size:12px;color:#46546b}
.pcv2-file button{border:0;background:transparent;color:#9aa6b8;cursor:pointer}
.pcv2-bottom{display:flex;justify-content:space-between;align-items:flex-start;gap:16px;margin-top:14px}
.pcv2-scope{border:1px solid #cfd6e2;border-radius:4px;padding:9px 11px;min-width:190px}
.pcv2-scope-title{display:block;font-size:13px;font-weight:600;color:#263247;margin-bottom:8px}
.pcv2-pills{display:flex;gap:6px}.pcv2-pills button{border:1px solid #dfe6f0;border-radius:6px;background:#fff;padding:6px 9px;font-size:12px;color:#5f6d82;cursor:pointer}.pcv2-pills button.on{border-color:#1e3a5f;color:#1e3a5f;font-weight:600}
.pcv2-classes{display:flex;flex-wrap:wrap;gap:8px;margin-top:8px;font-size:12px;color:#5f6d82}
.pcv2-actions{display:flex;gap:8px;align-items:center}
.pcv2-btn{border:1px solid #cfd6e2;background:#fff;color:#263247;border-radius:4px;padding:8px 13px;font-size:12px;cursor:pointer}.pcv2-btn.primary{background:#b3262f;border-color:#b3262f;color:#fff}.pcv2-btn:disabled{opacity:.55;cursor:not-allowed}
.pcv2-error{margin:10px 0 0;font-size:12px;color:#c2414d}.pcv2-hint{margin:8px 0 0;font-size:10.5px;color:#9aa6b8}
.pcv2-draft-mask{position:fixed;inset:0;background:rgba(15,23,42,.46);z-index:3100;display:flex;align-items:center;justify-content:center;padding:24px}
.pcv2-draft-card{width:min(680px,100%);max-height:82vh;background:#fff;border-radius:16px;box-shadow:0 24px 70px rgba(15,23,42,.28);display:flex;flex-direction:column;overflow:hidden}
.pcv2-draft-card header{display:flex;justify-content:space-between;align-items:flex-start;padding:20px 22px 14px;border-bottom:1px solid #eef2f7}
.pcv2-draft-card h3{margin:0;font-size:18px;color:#1e2a3f}.pcv2-draft-card header p{margin:5px 0 0;font-size:12px;color:#98a4b8}.pcv2-draft-card header button{border:0;background:#f4f6fa;border-radius:8px;width:32px;height:32px;font-size:20px;color:#64748b;cursor:pointer}
.pcv2-draft-list{padding:8px 14px;overflow:auto}.pcv2-draft-row{display:flex;align-items:flex-start;gap:12px;padding:14px 10px;border-bottom:1px solid #f1f4f8;border-radius:10px;cursor:pointer}.pcv2-draft-row:hover,.pcv2-draft-row.selected{background:#f6f9ff}.pcv2-draft-row input{margin-top:4px;accent-color:#2563eb}
.pcv2-draft-main{display:flex;flex-direction:column;gap:5px;flex:1;min-width:0}.pcv2-draft-main small{font-size:11px;color:#9aa6b8}.pcv2-draft-main em{font-style:normal;font-size:13px;color:#3f4f66;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:450px}
.pcv2-draft-actions{display:flex;gap:6px}.pcv2-draft-actions button{border:1px solid #dfe6f2;background:#fff;border-radius:7px;padding:5px 9px;font-size:11px;color:#4d5d75;cursor:pointer}.pcv2-draft-actions .danger{color:#c2414d;border-color:#f0d9dc}
.pcv2-empty{padding:24px;text-align:center;color:#9aa6b8;font-size:12px}.pcv2-draft-card footer{display:flex;justify-content:space-between;align-items:center;padding:12px 18px;border-top:1px solid #eef2f7;background:#fbfcfe;font-size:11px;color:#9aa6b6}.pcv2-draft-card footer button{border:0;background:#1e3a5f;color:#fff;border-radius:8px;padding:8px 18px;font-size:12px;cursor:pointer}
@media(max-width:768px){.pcv2-mask{padding:0;align-items:stretch}.pcv2-modal{width:100%;height:100%;max-height:100%;border-radius:0}.pcv2-body{padding:0 14px 14px}.pcv2-input-box{min-height:46vh}.pcv2-textarea{min-height:45vh}.pcv2-bottom{flex-direction:column}.pcv2-actions{width:100%;justify-content:flex-end}.pcv2-scope{width:100%}}
</style>
