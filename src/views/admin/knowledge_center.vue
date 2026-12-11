<template>
  <div class="kc-page">
    <header class="kc-head">
      <div>
        <h1>知识库中心</h1>
        <p>七个联邦知识库 + 徽章包。只读浏览已发布内容，同步/回滚仅管理员可用。</p>
      </div>
      <button class="kc-btn" :disabled="loading" @click="reload">刷新</button>
    </header>

    <nav class="kc-tabs">
      <button :class="{ on: tab === 'vault' }" @click="tab = 'vault'">联邦知识库</button>
      <button :class="{ on: tab === 'badge' }" @click="tab = 'badge'">徽章包</button>
    </nav>

    <div v-if="error" class="kc-error">{{ error }}</div>

    <template v-if="tab === 'vault'">
      <section class="kc-grid">
        <button
          v-for="m in modules"
          :key="m.module"
          class="kc-card"
          :class="{ active: m.module === currentModule }"
          @click="selectModule(m.module)"
        >
          <span class="kc-card-name">{{ m.name }}</span>
          <span class="kc-state" :class="m.published ? 'ok' : 'off'">
            {{ m.published ? '已发布' : '未同步' }}
          </span>
          <span class="kc-card-meta">{{ m.file_count || 0 }} 个文件</span>
          <span class="kc-card-meta">{{ m.commit ? m.commit.slice(0, 8) : '—' }}</span>
        </button>
      </section>

      <section class="kc-toolbar">
        <strong>{{ currentName }}</strong>
        <select v-model="kind" @change="loadDocs">
          <option value="">全部类型</option>
          <option v-if="currentModule === 'daily'" value="quote">金句</option>
          <option v-if="currentModule === 'daily'" value="news">新闻</option>
          <option v-if="currentModule === 'daily'" value="job">招考</option>
        </select>
        <select v-model="status" @change="loadDocs">
          <option value="">全部状态</option>
          <option value="published">已发布</option>
          <option value="draft">草稿</option>
          <option value="review">待审核</option>
        </select>
        <input v-model.trim="keyword" placeholder="搜索标题/正文" @keyup.enter="loadDocs" />
        <button class="kc-btn" @click="loadDocs">搜索</button>
        <span class="kc-spacer" />
        <button class="kc-btn" :disabled="syncing" @click="syncCurrent">
          {{ syncing ? '同步中…' : '立即同步' }}
        </button>
        <button class="kc-btn danger" :disabled="!currentModule" @click="rollbackCurrent">回滚</button>
      </section>

      <div class="kc-split">
        <section class="kc-list">
          <div v-if="loading" class="kc-empty">加载中…</div>
          <div v-else-if="!docs.length" class="kc-empty">
            {{ currentState ? '当前筛选没有笔记' : '该模块还没有发布过版本' }}
          </div>
          <button
            v-for="d in docs"
            :key="d.path"
            class="kc-doc"
            :class="{ active: detail && detail.path === d.path }"
            @click="openDoc(d)"
          >
            <span class="kc-doc-title">{{ d.title || d.path }}</span>
            <span class="kc-doc-meta">
              <em v-if="d.kind">{{ d.kind }}</em>
              <em v-if="d.status">{{ d.status }}</em>
              <span>{{ d.updated || '' }}</span>
            </span>
            <span class="kc-doc-preview">{{ d.preview }}</span>
          </button>
        </section>

        <aside class="kc-detail">
          <div v-if="!detail" class="kc-empty">点左边一篇笔记看正文</div>
          <template v-else>
            <h2>{{ detail.meta.title || detail.path }}</h2>
            <div class="kc-doc-meta">
              <em v-if="detail.meta.kind">{{ detail.meta.kind }}</em>
              <em v-if="detail.meta.status">{{ detail.meta.status }}</em>
              <span>{{ detail.meta.owner }}</span>
            </div>
            <pre class="kc-body">{{ detail.body }}</pre>
          </template>
        </aside>
      </div>
    </template>

    <template v-else>
      <section class="kc-toolbar">
        <label class="kc-upload">
          <input type="file" accept=".zip" @change="uploadPack" />
          <span>{{ uploading ? '导入中…' : '导入徽章 zip' }}</span>
        </label>
        <span class="kc-hint">包内需有 pack.json + assets/*.png|webp；单包 ≤200 MB</span>
      </section>

      <section class="kc-pack-list">
        <div v-if="!packs.length" class="kc-empty">还没有导入过徽章包</div>
        <article v-for="p in packs" :key="p.pack_id + p.version" class="kc-pack">
          <div>
            <strong>{{ p.name }}</strong>
            <span class="kc-badge" :class="p.status === 'published' ? 'ok' : 'off'">
              {{ p.status === 'published' ? '已发布' : '已下架' }}
            </span>
          </div>
          <div class="kc-pack-meta">
            {{ p.pack_id }} · v{{ p.version }} · {{ p.badges }} 枚 · {{ p.owner }}
          </div>
          <div class="kc-pack-meta">{{ p.sha256 ? p.sha256.slice(0, 16) : '' }}</div>
          <button
            v-if="p.status === 'published'"
            class="kc-btn danger"
            @click="revokePack(p)"
          >
            下架
          </button>
        </article>
      </section>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue';

type ModuleRow = {
  module: string;
  name: string;
  published: boolean;
  commit?: string;
  file_count?: number;
  result?: string;
};
type DocRow = {
  id?: string;
  title?: string;
  kind?: string;
  status?: string;
  owner?: string;
  updated?: string;
  path: string;
  preview?: string;
};
type Detail = { path: string; meta: Record<string, string>; body: string };
type PackRow = {
  pack_id: string;
  version: string;
  name: string;
  owner: string;
  status: string;
  badges: number;
  sha256?: string;
};

const apiFetch = (url: string, init?: RequestInit) => {
  const auth = (window as any).__VTJ_AUTH__;
  if (auth && typeof auth.apiFetch === 'function') return auth.apiFetch(url, init);
  return fetch(url, { credentials: 'include', ...(init || {}) });
};

const tab = ref<'vault' | 'badge'>('vault');
const modules = ref<ModuleRow[]>([]);
const currentModule = ref('');
const docs = ref<DocRow[]>([]);
const detail = ref<Detail | null>(null);
const packs = ref<PackRow[]>([]);
const kind = ref('');
const status = ref('');
const keyword = ref('');
const loading = ref(false);
const syncing = ref(false);
const uploading = ref(false);
const error = ref('');

const currentName = computed(
  () => modules.value.find((m) => m.module === currentModule.value)?.name || '知识库'
);
const currentState = computed(() =>
  modules.value.find((m) => m.module === currentModule.value)?.published
);

const fail = (exc: unknown) => {
  error.value = exc instanceof Error ? exc.message : String(exc);
};

async function reload() {
  error.value = '';
  loading.value = true;
  try {
    const [mr, pr] = await Promise.all([
      apiFetch('/api/admin/vault/modules'),
      apiFetch('/api/admin/badge-packs'),
    ]);
    if (!mr.ok) throw new Error(`知识库状态失败：HTTP ${mr.status}`);
    if (!pr.ok) throw new Error(`徽章包失败：HTTP ${pr.status}`);
    const mj = await mr.json();
    const pj = await pr.json();
    modules.value = mj.items || [];
    packs.value = pj.items || [];
    if (!currentModule.value && modules.value.length) selectModule(modules.value[0].module);
  } catch (exc) {
    fail(exc);
  } finally {
    loading.value = false;
  }
}

function selectModule(module: string) {
  currentModule.value = module;
  kind.value = '';
  status.value = '';
  keyword.value = '';
  detail.value = null;
  void loadDocs();
}

async function loadDocs() {
  if (!currentModule.value) return;
  error.value = '';
  loading.value = true;
  detail.value = null;
  try {
    const qs = new URLSearchParams({
      kind: kind.value,
      status: status.value,
      q: keyword.value,
      limit: '100',
    });
    const resp = await apiFetch(
      `/api/admin/vault/${currentModule.value}/documents?${qs.toString()}`
    );
    if (!resp.ok) throw new Error(`读取失败：HTTP ${resp.status}`);
    const data = await resp.json();
    docs.value = data.items || [];
  } catch (exc) {
    fail(exc);
    docs.value = [];
  } finally {
    loading.value = false;
  }
}

async function openDoc(row: DocRow) {
  error.value = '';
  try {
    const qs = new URLSearchParams({ path: row.path });
    const resp = await apiFetch(
      `/api/admin/vault/${currentModule.value}/documents/detail?${qs.toString()}`
    );
    if (!resp.ok) throw new Error(`读取正文失败：HTTP ${resp.status}`);
    detail.value = await resp.json();
  } catch (exc) {
    fail(exc);
  }
}

async function syncCurrent() {
  if (!currentModule.value) return;
  syncing.value = true;
  error.value = '';
  try {
    const resp = await apiFetch(`/api/admin/vault/${currentModule.value}/sync`, {
      method: 'POST',
    });
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.detail || `同步失败：HTTP ${resp.status}`);
    await reload();
    await loadDocs();
  } catch (exc) {
    fail(exc);
  } finally {
    syncing.value = false;
  }
}

async function rollbackCurrent() {
  if (!currentModule.value) return;
  const sha = window.prompt('回滚到哪个 commit？留空=上一个 last-good');
  if (sha === null) return;
  error.value = '';
  try {
    const qs = new URLSearchParams(sha ? { sha } : {});
    const resp = await apiFetch(
      `/api/admin/vault/${currentModule.value}/rollback?${qs.toString()}`,
      { method: 'POST' }
    );
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.detail || `回滚失败：HTTP ${resp.status}`);
    await reload();
    await loadDocs();
  } catch (exc) {
    fail(exc);
  }
}

async function uploadPack(event: Event) {
  const input = event.target as HTMLInputElement;
  const file = input.files?.[0];
  if (!file) return;
  uploading.value = true;
  error.value = '';
  try {
    const body = new FormData();
    body.append('file', file);
    const resp = await apiFetch('/api/admin/badge-packs/import', { method: 'POST', body });
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.detail || `导入失败：HTTP ${resp.status}`);
    await reload();
  } catch (exc) {
    fail(exc);
  } finally {
    uploading.value = false;
    input.value = '';
  }
}

async function revokePack(row: PackRow) {
  if (!window.confirm(`下架 ${row.name} v${row.version}？`)) return;
  error.value = '';
  try {
    const resp = await apiFetch(
      `/api/admin/badge-packs/${row.pack_id}/${row.version}/revoke`,
      { method: 'POST' }
    );
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.detail || `下架失败：HTTP ${resp.status}`);
    await reload();
  } catch (exc) {
    fail(exc);
  }
}

onMounted(reload);
</script>

<style scoped>
.kc-page {
  --line: #e5e7eb;
  --ink: #1f2937;
  --muted: #6b7280;
  padding: 24px;
  color: var(--ink);
  background: #fff;
  min-height: 100%;
}
.kc-head {
  display: flex;
  justify-content: space-between;
  gap: 16px;
  align-items: flex-start;
  margin-bottom: 16px;
}
.kc-head h1 {
  margin: 0 0 4px;
  font-size: 24px;
}
.kc-head p {
  margin: 0;
  color: var(--muted);
  font-size: 13px;
}
.kc-tabs {
  display: flex;
  gap: 8px;
  border-bottom: 1px solid var(--line);
  margin-bottom: 16px;
}
.kc-tabs button {
  border: 0;
  background: none;
  padding: 10px 14px;
  cursor: pointer;
  color: var(--muted);
  border-bottom: 2px solid transparent;
}
.kc-tabs button.on {
  color: #2563eb;
  border-bottom-color: #2563eb;
  font-weight: 600;
}
.kc-btn {
  border: 1px solid var(--line);
  background: #fff;
  border-radius: 8px;
  padding: 7px 12px;
  cursor: pointer;
}
.kc-btn:hover {
  border-color: #93c5fd;
}
.kc-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.kc-btn.danger {
  color: #b91c1c;
  border-color: #fecaca;
}
.kc-error {
  background: #fef2f2;
  border: 1px solid #fecaca;
  color: #b91c1c;
  padding: 10px 12px;
  border-radius: 8px;
  margin-bottom: 12px;
}
.kc-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(190px, 1fr));
  gap: 10px;
  margin-bottom: 16px;
}
.kc-card {
  text-align: left;
  border: 1px solid var(--line);
  border-radius: 10px;
  padding: 12px;
  background: #fff;
  cursor: pointer;
  display: grid;
  gap: 4px;
}
.kc-card.active {
  border-color: #2563eb;
  box-shadow: 0 0 0 2px #dbeafe;
}
.kc-card-name {
  font-weight: 600;
}
.kc-card-meta {
  color: var(--muted);
  font-size: 12px;
}
.kc-state,
.kc-badge {
  width: fit-content;
  font-size: 12px;
  border-radius: 999px;
  padding: 1px 8px;
}
.kc-state.ok,
.kc-badge.ok {
  background: #dcfce7;
  color: #166534;
}
.kc-state.off,
.kc-badge.off {
  background: #f3f4f6;
  color: #6b7280;
}
.kc-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-bottom: 12px;
}
.kc-toolbar select,
.kc-toolbar input {
  border: 1px solid var(--line);
  border-radius: 8px;
  padding: 7px 10px;
  background: #fff;
}
.kc-spacer {
  flex: 1;
}
.kc-split {
  display: grid;
  grid-template-columns: minmax(280px, 1fr) minmax(320px, 1.2fr);
  gap: 16px;
  align-items: start;
}
.kc-list {
  display: grid;
  gap: 8px;
  max-height: 62vh;
  overflow: auto;
}
.kc-doc {
  text-align: left;
  display: grid;
  gap: 4px;
  border: 1px solid var(--line);
  border-radius: 10px;
  padding: 10px 12px;
  background: #fff;
  cursor: pointer;
}
.kc-doc.active {
  border-color: #2563eb;
}
.kc-doc-title {
  font-weight: 600;
}
.kc-doc-meta {
  display: flex;
  gap: 8px;
  color: var(--muted);
  font-size: 12px;
}
.kc-doc-meta em {
  font-style: normal;
  background: #eff6ff;
  color: #1d4ed8;
  border-radius: 999px;
  padding: 0 8px;
}
.kc-doc-preview {
  color: var(--muted);
  font-size: 12px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.kc-detail {
  border: 1px solid var(--line);
  border-radius: 12px;
  padding: 16px;
  min-height: 240px;
  max-height: 62vh;
  overflow: auto;
}
.kc-detail h2 {
  margin: 0 0 8px;
  font-size: 18px;
}
.kc-body {
  white-space: pre-wrap;
  word-break: break-word;
  font-family: inherit;
  line-height: 1.75;
  margin: 12px 0 0;
}
.kc-empty {
  color: var(--muted);
  padding: 24px;
  text-align: center;
  border: 1px dashed var(--line);
  border-radius: 10px;
}
.kc-pack-list {
  display: grid;
  gap: 10px;
}
.kc-pack {
  border: 1px solid var(--line);
  border-radius: 10px;
  padding: 12px;
  display: grid;
  gap: 6px;
  justify-items: start;
}
.kc-pack-meta {
  color: var(--muted);
  font-size: 12px;
}
.kc-upload {
  display: inline-flex;
  align-items: center;
  border: 1px solid var(--line);
  border-radius: 8px;
  padding: 7px 12px;
  cursor: pointer;
}
.kc-upload input {
  display: none;
}
.kc-hint {
  color: var(--muted);
  font-size: 12px;
}
@media (max-width: 900px) {
  .kc-split {
    grid-template-columns: 1fr;
  }
}
</style>
