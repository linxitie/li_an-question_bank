<template>
  <div class="legal-page">
    <header class="legal-header">
      <a class="legal-brand" href="#/home">
        <span class="legal-brand-mark">砺</span>
        <span>砺安题库 · 法务中心</span>
      </a>
      <nav class="legal-topnav" aria-label="法务文档">
        <a
          v-for="item in LEGAL_DOCS"
          :key="item.id"
          :href="'#/legal/' + item.id"
          :class="{ active: item.id === doc.id }">
          {{ item.navTitle }}
        </a>
      </nav>
    </header>

    <div class="legal-shell">
      <aside class="legal-toc" aria-label="文档目录">
        <p class="toc-title">目录</p>
        <a
          v-for="section in doc.sections"
          :key="section.id"
          :href="'#/legal/' + doc.id + '#' + section.id"
          @click.prevent="scrollTo(section.id)">
          {{ section.title }}
        </a>
      </aside>

      <article class="legal-doc">
        <p class="legal-eyebrow">砺安题库 · 法务中心</p>
        <h1>{{ doc.title }}</h1>
        <div class="legal-meta">
          版本 {{ doc.version }} · 更新 {{ doc.updatedAt }} · 生效 {{ doc.effectiveAt }}
        </div>
        <p class="legal-summary">{{ doc.summary }}</p>

        <details class="legal-toc-mobile">
          <summary>查看目录</summary>
          <a
            v-for="section in doc.sections"
            :key="section.id"
            :href="'#/legal/' + doc.id + '#' + section.id"
            @click.prevent="scrollTo(section.id)">
            {{ section.title }}
          </a>
        </details>

        <section
          v-for="section in doc.sections"
          :id="section.id"
          :key="section.id"
          class="legal-section">
          <h2>{{ section.title }}</h2>
          <p v-for="(p, i) in section.paragraphs || []" :key="'p' + i">{{ p }}</p>
          <ul v-if="section.bullets && section.bullets.length">
            <li v-for="(b, i) in section.bullets" :key="'b' + i">{{ b }}</li>
          </ul>
          <ol v-if="section.ordered && section.ordered.length">
            <li v-for="(o, i) in section.ordered" :key="'o' + i">{{ o }}</li>
          </ol>
          <div v-if="section.table" class="legal-table-wrap">
            <table>
              <thead>
                <tr>
                  <th v-for="(h, i) in (section.table?.head || [])" :key="'h' + i">{{ h }}</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="(row, ri) in (section.table?.rows || [])" :key="'r' + ri">
                  <td v-for="(cell, ci) in row" :key="'c' + ci">{{ cell }}</td>
                </tr>
              </tbody>
            </table>
          </div>
          <p v-if="section.note" class="legal-note">{{ section.note }}</p>
        </section>

        <footer class="legal-doc-footer">
          <div class="legal-related">
            <span>相关文档：</span>
            <a v-for="item in relatedDocs" :key="item.id" :href="'#/legal/' + item.id">
              {{ item.navTitle }}
            </a>
          </div>
          <div class="legal-doc-actions">
            <button type="button" @click="printDoc">打印 / 另存 PDF</button>
            <button type="button" @click="copyLink">复制链接</button>
            <button type="button" @click="backToTop">返回顶部</button>
          </div>
          <p class="legal-doc-copy">
            © 2026 砺安题库 · 本页为法务文本，正式发布前需运营主体与法务审阅。
          </p>
        </footer>
      </article>
    </div>

    <button v-if="showTop" type="button" class="legal-backtop" aria-label="返回顶部" @click="backToTop">
      ↑
    </button>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import { LEGAL_DOCS } from '@/content/legal';

const route = useRoute();
const router = useRouter();
const showTop = ref(false);

const docId = computed(() => String(route.meta.docId || 'user-agreement'));
const doc = computed(
  () => LEGAL_DOCS.find((item) => item.id === docId.value) || LEGAL_DOCS[0]
);
const relatedDocs = computed(() => LEGAL_DOCS.filter((item) => item.id !== doc.value.id));

function syncTitle() {
  document.title = doc.value.title + ' - 砺安题库';
}

function scrollTo(id: string) {
  const target = document.getElementById(id);
  if (target) {
    target.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }
  router.replace({ path: route.path, hash: '#' + id }).catch(() => {});
}

async function scrollToHash() {
  if (!route.hash) return;
  const id = route.hash.replace(/^#/, '');
  if (!id) return;
  await nextTick();
  const target = document.getElementById(id);
  if (target) target.scrollIntoView({ block: 'start' });
}

function onScroll() {
  showTop.value = window.scrollY > 480;
}

function backToTop() {
  window.scrollTo({ top: 0, behavior: 'smooth' });
}

async function copyLink() {
  const url = window.location.href;
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(url);
      window.alert('链接已复制');
    } else {
      window.prompt('请复制当前链接', url);
    }
  } catch {
    window.prompt('请复制当前链接', url);
  }
}

function printDoc() {
  window.print();
}

watch(
  () => route.fullPath,
  () => {
    syncTitle();
    void scrollToHash();
    window.scrollTo({ top: 0 });
  }
);

onMounted(() => {
  syncTitle();
  void scrollToHash();
  window.addEventListener('scroll', onScroll, { passive: true });
  onScroll();
});

onBeforeUnmount(() => {
  window.removeEventListener('scroll', onScroll);
});
</script>

<style scoped>
.legal-page {
  min-height: 100vh;
  background: linear-gradient(180deg, #f8f9fc 0%, #f1f3f8 100%);
  color: #1a2030;
  font-family: 'Noto Sans SC', 'PingFang SC', 'Microsoft YaHei', sans-serif;
}
.legal-header {
  position: sticky;
  top: 0;
  z-index: 30;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 24px;
  padding: 0 32px;
  height: 64px;
  background: linear-gradient(135deg, #1a2b5f 0%, #1e3470 60%, #1a2b5f 100%);
  box-shadow: 0 2px 16px rgba(26, 43, 95, 0.24);
}
.legal-brand {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  color: #fff;
  font-size: 16px;
  font-weight: 800;
  letter-spacing: 1px;
  text-decoration: none;
  white-space: nowrap;
}
.legal-brand-mark {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 34px;
  height: 34px;
  border-radius: 10px;
  background: linear-gradient(135deg, #c41e3a, #e8384f);
  font-size: 18px;
  font-weight: 900;
  box-shadow: 0 4px 12px rgba(196, 30, 58, 0.35);
}
.legal-topnav {
  display: flex;
  align-items: center;
  gap: 4px;
  overflow-x: auto;
}
.legal-topnav a {
  padding: 7px 12px;
  border-radius: 999px;
  color: rgba(255, 255, 255, 0.76);
  font-size: 13px;
  text-decoration: none;
  white-space: nowrap;
  transition: background 0.2s, color 0.2s;
}
.legal-topnav a:hover,
.legal-topnav a.active {
  background: rgba(255, 255, 255, 0.14);
  color: #fff;
}
.legal-shell {
  display: flex;
  align-items: flex-start;
  gap: 28px;
  max-width: 1200px;
  margin: 0 auto;
  padding: 28px 32px 56px;
}
.legal-toc {
  position: sticky;
  top: 88px;
  flex: 0 0 236px;
  max-height: calc(100vh - 112px);
  overflow-y: auto;
  padding: 18px 16px;
  background: rgba(255, 255, 255, 0.72);
  border: 1px solid #e6eaf2;
  border-radius: 14px;
  box-shadow: 0 2px 12px rgba(26, 43, 95, 0.04);
}
.toc-title {
  margin: 0 0 10px;
  color: #1a2b5f;
  font-size: 13px;
  font-weight: 800;
}
.legal-toc a {
  display: block;
  padding: 6px 8px;
  border-left: 2px solid transparent;
  color: #5f6b80;
  font-size: 12px;
  line-height: 1.5;
  text-decoration: none;
}
.legal-toc a:hover {
  color: #c41e3a;
  border-left-color: #c41e3a;
  background: #fdf2f4;
}
.legal-doc {
  flex: 1 1 auto;
  min-width: 0;
  max-width: 860px;
  padding: 36px 44px 32px;
  background: #fff;
  border-radius: 18px;
  box-shadow: 0 2px 16px rgba(26, 43, 95, 0.06);
}
.legal-eyebrow {
  margin: 0 0 8px;
  color: #c41e3a;
  font-size: 12px;
  font-weight: 700;
  letter-spacing: 2px;
}
.legal-doc h1 {
  margin: 0 0 10px;
  color: #1a2b5f;
  font-size: 30px;
  font-weight: 900;
  line-height: 1.3;
}
.legal-meta {
  margin-bottom: 18px;
  color: #8a8faa;
  font-size: 12px;
}
.legal-summary {
  margin: 0 0 26px;
  padding: 14px 16px;
  border-radius: 10px;
  background: #f7f9fc;
  border-left: 3px solid #1a2b5f;
  color: #4a5568;
  font-size: 13px;
  line-height: 1.8;
}
.legal-toc-mobile {
  display: none;
  margin: 0 0 22px;
  padding: 12px 14px;
  border: 1px solid #e6eaf2;
  border-radius: 10px;
  background: #fbfcfe;
}
.legal-toc-mobile summary {
  cursor: pointer;
  color: #1a2b5f;
  font-size: 13px;
  font-weight: 700;
}
.legal-toc-mobile a {
  display: block;
  padding: 5px 0;
  color: #5f6b80;
  font-size: 12px;
  text-decoration: none;
}
.legal-section {
  scroll-margin-top: 88px;
  padding-top: 4px;
  margin-bottom: 26px;
}
.legal-section h2 {
  margin: 0 0 10px;
  color: #1a2b5f;
  font-size: 18px;
  font-weight: 800;
  line-height: 1.5;
}
.legal-section p {
  margin: 0 0 10px;
  color: #333b4d;
  font-size: 14px;
  line-height: 1.9;
}
.legal-section ul,
.legal-section ol {
  margin: 0 0 12px;
  padding-left: 22px;
  color: #333b4d;
  font-size: 14px;
  line-height: 1.9;
}
.legal-section li {
  margin-bottom: 6px;
}
.legal-table-wrap {
  overflow-x: auto;
  margin: 0 0 12px;
  border: 1px solid #e6eaf2;
  border-radius: 10px;
}
.legal-table-wrap table {
  width: 100%;
  border-collapse: collapse;
  min-width: 560px;
  font-size: 13px;
}
.legal-table-wrap th,
.legal-table-wrap td {
  padding: 10px 12px;
  border-bottom: 1px solid #eef1f7;
  text-align: left;
  vertical-align: top;
  line-height: 1.7;
}
.legal-table-wrap th {
  background: #f7f9fc;
  color: #1a2b5f;
  font-weight: 700;
  white-space: nowrap;
}
.legal-table-wrap tr:last-child td {
  border-bottom: none;
}
.legal-note {
  margin: 0 0 12px;
  padding: 10px 12px;
  border-radius: 8px;
  background: #fff8e6;
  color: #7a5a00;
  font-size: 12px;
  line-height: 1.8;
}
.legal-doc-footer {
  margin-top: 34px;
  padding-top: 20px;
  border-top: 1px solid #e8eaf0;
}
.legal-related {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  margin-bottom: 16px;
  color: #8a8faa;
  font-size: 12px;
}
.legal-related a {
  color: #1a2b5f;
  font-weight: 600;
  text-decoration: none;
}
.legal-related a:hover {
  color: #c41e3a;
}
.legal-doc-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 14px;
}
.legal-doc-actions button {
  padding: 7px 12px;
  border: 1px solid #d5deec;
  border-radius: 8px;
  background: #fff;
  color: #1a2b5f;
  font-size: 12px;
  cursor: pointer;
  transition: border-color 0.2s, color 0.2s;
}
.legal-doc-actions button:hover {
  border-color: #c41e3a;
  color: #c41e3a;
}
.legal-doc-copy {
  margin: 0;
  color: #a0a7b8;
  font-size: 11px;
  line-height: 1.7;
}
.legal-backtop {
  position: fixed;
  right: 24px;
  bottom: 28px;
  z-index: 40;
  width: 40px;
  height: 40px;
  border: none;
  border-radius: 50%;
  background: #1a2b5f;
  color: #fff;
  font-size: 18px;
  cursor: pointer;
  box-shadow: 0 6px 18px rgba(26, 43, 95, 0.28);
}
.legal-backtop:hover {
  background: #c41e3a;
}
@media (max-width: 1024px) {
  .legal-shell {
    padding: 22px 22px 48px;
    gap: 20px;
  }
  .legal-toc {
    flex-basis: 200px;
  }
  .legal-doc {
    padding: 30px 30px 28px;
  }
}
@media (max-width: 768px) {
  .legal-header {
    height: auto;
    min-height: 60px;
    padding: 10px 14px;
    flex-wrap: wrap;
    gap: 8px;
  }
  .legal-brand {
    font-size: 14px;
  }
  .legal-topnav {
    width: 100%;
  }
  .legal-shell {
    display: block;
    padding: 16px 12px 40px;
  }
  .legal-toc {
    display: none;
  }
  .legal-toc-mobile {
    display: block;
  }
  .legal-doc {
    max-width: none;
    padding: 22px 16px 26px;
    border-radius: 14px;
  }
  .legal-doc h1 {
    font-size: 24px;
  }
  .legal-section h2 {
    font-size: 16px;
  }
  .legal-section p,
  .legal-section ul,
  .legal-section ol {
    font-size: 13px;
  }
  .legal-backtop {
    right: 14px;
    bottom: 18px;
  }
}
@media print {
  .legal-page {
    background: #fff;
  }
  .legal-header,
  .legal-toc,
  .legal-toc-mobile,
  .legal-doc-actions,
  .legal-backtop,
  .legal-related {
    display: none !important;
  }
  .legal-shell {
    display: block;
    max-width: none;
    padding: 0;
  }
  .legal-doc {
    max-width: none;
    padding: 0;
    border: none;
    box-shadow: none;
  }
  .legal-section {
    break-inside: avoid;
  }
}
</style>
