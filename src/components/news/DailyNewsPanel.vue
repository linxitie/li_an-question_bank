<template>
  <section class="daily-news-panel">
    <div class="daily-news-panel__header">
      <div class="title-block">
        <h3>每日新闻</h3>
        <p>权威时政 · 公安要闻 · 法治动态</p>
      </div>
      <button class="more-btn" type="button" @click="goMore">
        更多 <span aria-hidden="true">›</span>
      </button>
    </div>

    <div class="search-row">
      <input
        v-model="keyword"
        type="search"
        placeholder="搜索标题、来源、AI摘要、申论考点..."
        aria-label="搜索新闻"
        @keyup.enter="loadNews" />
      <button type="button" class="search-btn" @click="loadNews">搜索</button>
    </div>

    <div class="filter-group">
      <span class="filter-label">业务</span>
      <button
        type="button"
        :class="['filter-chip', { active: !businessCategory }]"
        @click="selectBusiness('')">
        全部
      </button>
      <button
        v-for="category in businessCategories"
        :key="category"
        type="button"
        :class="['filter-chip', { active: businessCategory === category }]"
        @click="selectBusiness(category)">
        {{ category }}
      </button>
    </div>

    <div class="filter-group filter-group--scroll">
      <span class="filter-label">地域</span>
      <button
        type="button"
        :class="['filter-chip', { active: !region }]"
        @click="selectRegion('')">
        全部
      </button>
      <button
        v-for="item in visibleRegions"
        :key="item"
        type="button"
        :class="['filter-chip', { active: region === item }]"
        @click="selectRegion(item)">
        {{ item }}
      </button>
      <button
        v-if="regions.length > 8"
        type="button"
        class="filter-toggle"
        @click="regionExpanded = !regionExpanded">
        {{ regionExpanded ? '收起' : '更多地域' }}
      </button>
    </div>

    <div class="filter-tools">
      <label class="unread-toggle">
        <input v-model="unread" type="checkbox" @change="loadNews" />
        只看未读
      </label>
      <button
        v-if="hasFilters"
        type="button"
        class="clear-btn"
        @click="clearSearch">
        清除筛选
      </button>
    </div>

    <div v-if="topics.length" class="topics-row">
      <span class="filter-label">热门专题</span>
      <button
        v-for="topic in topics"
        :key="topic.name"
        type="button"
        class="topic-chip"
        @click="selectTopic(topic.name)">
        {{ topic.name }} <small>{{ topic.count }}</small>
      </button>
    </div>

    <div class="summary-row">
      <span>{{ loading ? '加载中...' : `共 ${total} 条` }}</span>
    </div>

    <div v-if="error" class="state error">
      <span>{{ error }}</span>
      <button type="button" @click="loadNews">重试</button>
    </div>
    <div v-else-if="loading" class="state">新闻加载中...</div>
    <div v-else-if="!items.length" class="state">暂无匹配新闻</div>

    <div v-else class="news-list">
      <article
        v-for="item in visibleItems"
        :key="item.id"
        class="news-row"
        :class="{ 'news-row--read': item.is_read }"
        tabindex="0"
        @click="openNews(item)"
        @keydown.enter="openNews(item)">
        <div class="news-row__main">
          <h4 v-html="highlightKeyword(item.title, keyword)"></h4>
          <p
            v-if="item.ai_summary || item.summary"
            class="news-row__summary"
            v-html="highlightKeyword(item.ai_summary || item.summary || '', keyword)"></p>
          <div class="news-row__meta">
            <span v-if="item.business_category" class="meta-badge meta-badge--business">
              {{ item.business_category }}
            </span>
            <span v-if="item.region" class="meta-badge">{{ item.region }}</span>
            <span v-if="item.publish_date">{{
              formatDate(item.publish_date)
            }}</span>
          </div>
        </div>
        <div class="news-row__side">
          <span class="source-badge">{{ sourceLabel(item.source) }}</span>
          <span class="row-arrow" aria-hidden="true">›</span>
        </div>
      </article>
    </div>

    <div v-if="!loading && !error && items.length > 5" class="panel-footer">
      <button
        type="button"
        class="expand-btn"
        :aria-expanded="expanded"
        @click="expanded = !expanded">
        {{ expanded ? '收起' : `展开全部（${items.length} 条）` }}
      </button>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { useRouter } from 'vue-router';
import { fetchNewsSearch, fetchNewsTopics, type NewsItem, type NewsTopic } from '@/modules/news/api';
import { NEWS_BUSINESS_CATEGORIES, NEWS_REGIONS } from '@/constants/newsTaxonomy';
import { highlightKeyword } from '@/utils/newsHighlight';

const businessCategories = NEWS_BUSINESS_CATEGORIES;
const regions: readonly string[] = NEWS_REGIONS;
const router = useRouter();
const keyword = ref('');
const businessCategory = ref('');
const region = ref('');
const regionExpanded = ref(false);
const unread = ref(false);
const items = ref<NewsItem[]>([]);
const topics = ref<NewsTopic[]>([]);
const total = ref(0);
const loading = ref(false);
const error = ref('');
const expanded = ref(false);
let searchTimer: ReturnType<typeof setTimeout> | undefined;

const hasFilters = computed(
  () => Boolean(keyword.value.trim() || businessCategory.value || region.value || unread.value)
);
const visibleRegions = computed(() => {
  if (regionExpanded.value) return regions;
  const preview = Array.from(regions).slice(0, 8);
  return region.value && !preview.includes(region.value)
    ? [...preview, region.value]
    : preview;
});
const visibleItems = computed(() =>
  expanded.value ? items.value : items.value.slice(0, 5)
);

function sourceLabel(source: string): string {
  const labels: Record<string, string> = {
    xinhua: '新华网',
    people: '人民网',
    mps: '公安部',
    cpd: '中国警察网',
    chinapeace: '中国长安网',
    nia: '国家移民管理局',
    legaldaily: '法治日报',
    cpta: '人事考试网',
    ppsuc: '公安大学',
    cipuc: '刑警学院',
    moj: '司法部',
    nncc: '中国禁毒网',
    spp: '最高检',
    jcy: '中国检察网',
    npc: '中国人大网',
    chinalaw: '中国法学会',
    chinacourt: '中国法院网',
    court: '最高人民法院',
    piyao: '辟谣平台',
    gov: '中国政府网',
    chinafxj: '中国反邪教网',
    beijing: '北京公安',
    tianjin: '天津公安',
    hebei: '河北公安',
    shanxi: '山西公安',
    neimenggu: '内蒙古公安',
    liaoning: '辽宁公安',
    jilin: '吉林公安',
    heilongjiang: '黑龙江公安',
    shanghai: '上海公安',
    jiangsu: '江苏公安',
    zhejiang: '浙江公安',
    anhui: '安徽公安',
    fujian: '福建公安',
    jiangxi: '江西公安',
    shandong: '山东公安',
    henan: '河南公安',
    hubei: '湖北公安',
    hunan: '湖南公安',
    guangdong: '广东公安',
    guangxi: '广西公安',
    hainan: '海南公安',
    chongqing: '重庆公安',
    sichuan: '四川公安',
    guizhou: '贵州公安',
    yunnan: '云南公安',
    xizang: '西藏公安',
    shaanxi: '陕西公安',
    gansu: '甘肃公安',
    qinghai: '青海公安',
    ningxia: '宁夏公安',
    xinjiang: '新疆公安'
  };
  return labels[source] || source || '新闻来源';
}

function formatDate(value: string): string {
  return value.slice(0, 10);
}

async function loadNews(): Promise<void> {
  loading.value = true;
  error.value = '';
  expanded.value = false;
  try {
    const result = await fetchNewsSearch({
      keyword: keyword.value.trim() || undefined,
      business_category: businessCategory.value || undefined,
      region: region.value || undefined,
      unread: unread.value || undefined,
      pageSize: 50
    });
    items.value = result.items || [];
    total.value = result.total ?? items.value.length;
  } catch (e) {
    error.value = e instanceof Error ? e.message : '新闻加载失败';
    items.value = [];
    total.value = 0;
  } finally {
    loading.value = false;
  }
}

function selectBusiness(category: string): void {
  businessCategory.value = businessCategory.value === category ? '' : category;
  void loadNews();
}

function selectRegion(value: string): void {
  region.value = region.value === value ? '' : value;
  void loadNews();
}

function selectTopic(name: string): void {
  keyword.value = name;
  void loadNews();
}

async function loadTopics(): Promise<void> {
  try {
    topics.value = (await fetchNewsTopics()).topics || [];
  } catch {
    topics.value = [];
  }
}

function clearSearch(): void {
  keyword.value = '';
  businessCategory.value = '';
  region.value = '';
  unread.value = false;
  void loadNews();
}

function openNews(item: NewsItem): void {
  router.push(`/news/${item.id}`);
}

function goMore(): void {
  router.push('/news');
}

watch(keyword, () => {
  if (searchTimer) clearTimeout(searchTimer);
  searchTimer = setTimeout(() => {
    void loadNews();
  }, 300);
});

onMounted(() => {
  void loadNews();
  void loadTopics();
});

onBeforeUnmount(() => {
  if (searchTimer) clearTimeout(searchTimer);
});
</script>

<style scoped>
.daily-news-panel {
  min-width: 0;
  overflow: hidden;
  margin-top: 20px;
  padding-top: 16px;
  border-top: 1px solid #f0f2f5;
}

.daily-news-panel__header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}

.title-block h3 {
  margin: 0;
  color: #1a2b5f;
  font-size: 20px;
  font-weight: 700;
}

.title-block p {
  margin: 4px 0 0;
  color: #9aa09c;
  font-size: 12px;
}

.more-btn {
  border: 1px solid #d9d3c8;
  border-radius: 7px;
  background: #fff;
  color: #2f5d50;
  padding: 5px 10px;
  font-size: 12px;
  cursor: pointer;
  white-space: nowrap;
}

.search-row {
  display: flex;
  gap: 8px;
  margin-top: 12px;
}

.search-row input {
  flex: 1;
  min-width: 0;
  border: 1px solid #d9d3c8;
  border-radius: 7px;
  padding: 8px 10px;
  font-size: 13px;
  outline: none;
}

.search-row input:focus {
  border-color: #2f5d50;
}

.search-btn {
  border: 1px solid #2f5d50;
  border-radius: 7px;
  background: #2f5d50;
  color: #fff;
  padding: 0 12px;
  font-size: 13px;
  cursor: pointer;
}

.tabs {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 10px;
}

.tab {
  border: 1px solid #d9d3c8;
  border-radius: 999px;
  background: #fff;
  color: #65706a;
  padding: 4px 9px;
  font-size: 12px;
  cursor: pointer;
}

.tab.active {
  border-color: #2f5d50;
  background: #2f5d50;
  color: #fff;
}

.summary-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 10px 2px 6px;
  color: #9aa09c;
  font-size: 12px;
}

.clear-btn {
  border: 0;
  background: transparent;
  color: #c8763f;
  font-size: 12px;
  cursor: pointer;
}

.news-list {
  min-width: 0;
  overflow: hidden;
  border-top: 1px solid #f0f2f5;
}

.news-row {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  min-width: 0;
  overflow: hidden;
  padding: 11px 2px;
  border-bottom: 1px solid #f0f2f5;
  cursor: pointer;
}

.news-row:hover,
.news-row:focus {
  background: #faf8f3;
  outline: none;
}

.news-row__main {
  flex: 1;
  min-width: 0;
  overflow: hidden;
}

.news-row__main h4 {
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  margin: 0;
  color: #1f2321;
  font-size: 14px;
  font-weight: 500;
  line-height: 1.5;
  word-break: break-word;
  overflow-wrap: anywhere;
}

.news-row__meta {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 10px;
  min-width: 0;
  margin-top: 3px;
  color: #9aa09c;
  font-size: 11px;
  word-break: break-word;
  overflow-wrap: anywhere;
}

.news-row__side {
  display: flex;
  align-items: center;
  gap: 6px;
  flex: 0 0 auto;
  min-width: 0;
}

.source-badge {
  max-width: 96px;
  overflow: hidden;
  text-overflow: ellipsis;
  border-radius: 6px;
  background: #f2f4f7;
  color: #6b7280;
  padding: 4px 7px;
  font-size: 12px;
  white-space: nowrap;
}

.row-arrow {
  color: #b8bdb9;
  font-size: 20px;
}

.panel-footer {
  display: flex;
  justify-content: flex-end;
  padding-top: 10px;
}

.expand-btn {
  border: 1px solid #d9d3c8;
  border-radius: 7px;
  background: #fff;
  color: #2f5d50;
  padding: 6px 11px;
  font-size: 12px;
  cursor: pointer;
}

.expand-btn:hover {
  border-color: #2f5d50;
  background: #f5f8f6;
}

.state {
  padding: 24px 8px;
  border-top: 1px solid #f0f2f5;
  color: #9aa09c;
  text-align: center;
  font-size: 13px;
}

.state.error {
  color: #a33b2d;
}

.state.error button {
  margin-left: 8px;
  border: 1px solid #d9d3c8;
  border-radius: 6px;
  background: #fff;
  color: #a33b2d;
  padding: 4px 8px;
  cursor: pointer;
}

@media (max-width: 600px) {
  .daily-news-panel__header {
    gap: 8px;
  }

  .news-row__side {
    gap: 3px;
  }

  .row-arrow {
    display: none;
  }
}

.filter-group {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 7px;
  margin-top: 10px;
}
.filter-group--scroll {
  flex-wrap: wrap;
  overflow: visible;
  padding-bottom: 3px;
}
.filter-label {
  flex: 0 0 auto;
  color: #7a8593;
  font-size: 12px;
}
.filter-chip {
  flex: 0 0 auto;
  border: 1px solid #e7ebe9;
  border-radius: 999px;
  background: #fff;
  color: #5f6b66;
  padding: 4px 10px;
  font-size: 12px;
  cursor: pointer;
}
.filter-chip.active {
  border-color: #2f5d50;
  background: #2f5d50;
  color: #fff;
}
.filter-toggle {
  flex: 0 0 auto;
  border: 0;
  background: transparent;
  color: #2f5d50;
  padding: 4px 6px;
  font-size: 12px;
  cursor: pointer;
}
.filter-toggle:hover {
  text-decoration: underline;
}
.filter-tools {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-top: 8px;
}
.unread-toggle {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  color: #5f6b66;
  font-size: 12px;
  cursor: pointer;
}
.topics-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 8px;
}
.topic-chip {
  border: 1px solid #f0e0d2;
  border-radius: 999px;
  background: #fff8ef;
  color: #9a5a2c;
  padding: 3px 9px;
  font-size: 12px;
  cursor: pointer;
}
.topic-chip small {
  color: #b58a68;
}
.news-row__summary {
  display: -webkit-box;
  -webkit-line-clamp: 3;
  -webkit-box-orient: vertical;
  overflow: hidden;
  margin: 5px 0 0;
  color: #697570;
  font-size: 12px;
  line-height: 1.55;
  word-break: break-word;
  overflow-wrap: anywhere;
}
.news-row--read h4 {
  color: #9aa6a1;
}
.meta-badge {
  padding: 2px 7px;
  border-radius: 999px;
  background: #f2f5f3;
  color: #5f6b66;
}
.meta-badge--business {
  background: #eef6f1;
  color: #2f5d50;
}
mark {
  background: #ffe58a;
  color: inherit;
  padding: 0 1px;
  border-radius: 2px;
}
/* 与首页深海军蓝 + 公安红统一 */
.search-btn {
  border-color: #1a365d;
  background: #1a365d;
}
.search-btn:hover {
  background: #102a47;
}
.filter-chip.active {
  border-color: #1a365d;
  background: #1a365d;
}
.news-row:hover,
.news-row:focus {
  background: #f6f9fe;
}
.news-row__main h4 {
  color: #1a2b5f;
}
.meta-badge {
  background: #eef3fb;
  color: #53657a;
}
.meta-badge--business {
  background: #fff0f2;
  color: #a83246;
}
.source-badge {
  background: #edf3fb;
  color: #53657a;
}
.topic-chip {
  border-color: #f0d9dd;
  background: #fff7f8;
  color: #a83246;
}
.topic-chip small {
  color: #b56878;
}
</style>
