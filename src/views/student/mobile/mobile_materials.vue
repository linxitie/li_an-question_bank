<template>
  <div class="page" :class="`theme-${activeSubject}`">
    <header class="topbar">
      <button class="back-btn" @click="goBack" aria-label="返回">←</button>
      <h1 class="title">资料</h1>
      <!-- 2026-11-25（检索方案 B）：圆形放大镜 → 全屏搜索层；触摸热区由 CSS 撑到 44px -->
      <button class="m-search-btn" type="button" aria-label="搜索资料" @click="openSearch">
        <span class="m-search-glyph" aria-hidden="true">⌕</span>
      </button>
      <!-- 2026-11-25：与电脑端对齐两个入口——「批量」进建卡页的 Excel 页签，「创建」直接开单张表单 -->
      <button class="upload-btn" @click="goUpload()">批量</button>
      <!-- D82（2026-11-27）：手机端补「我的」入口。此前手机端只能浏览公共资料库，
           自己上传的私有资料（含建好的考试卷）在手机上一个入口都没有。 -->
      <button class="upload-btn" type="button" @click="openMine">我的</button>
      <button class="create-btn" @click="createOpen = true">
        <span class="create-plus">＋</span>创建
      </button>
    </header>

    <!-- 资料一级切换：备考资料 / 招考信息（底栏「资料」唯一入口） -->
    <div class="mode-tabs">
      <div class="mode-tab active">备考资料</div>
      <div class="mode-tab" @click="goRecruitment">招考信息</div>
    </div>

    <!-- 两级 tab 一起吸顶：科目 + 资料类型。
         原来只有科目行 sticky；新增第二行后若各管各的，滚动时第二行会被第一行盖住
         （实测截图里类型 tab 的上半截被压掉）。 -->
    <div class="tabbar">
      <!-- 科目 Tab -->
      <div class="tabs">
        <div
          v-for="s in subjects"
          :key="s.key"
          :class="['tab', { active: activeSubject === s.key }]"
          @click="switchSubject(s.key)"
        >
          {{ s.name }}
        </div>
      </div>

      <!-- 资料类型 Tab（B-M1，2026-11-09）：科目 tab 下再加一行类型 tab。
           四类顺序由 `MOBILE_TYPE_TABS` 决定（讲义/文章/卡片/试卷）；视频类全库 0 条，
           暂不出 tab（有内容时往常量里加一项即可）。 -->
      <div class="type-tabs">
        <div
          v-for="t in typeTabs"
          :key="t.key"
          :class="['type-tab', { active: activeType === t.key }]"
          @click="switchType(t.key)"
        >
          {{ t.label }}
        </div>
      </div>
    </div>

      <!-- 3D 卡片栈只在「卡片」tab 下出现（其它类型没有卡片可翻） -->
      <section v-if="activeType === 'card' && cardItems.length" class="stack-wrap" :style="stackStyle">
        <div class="stack" :class="{ 'is-flipped': flipped, 'is-leaving': phase === 'leaving', 'is-entering': phase === 'entering', 'is-entering-prev': phase === 'entering-prev' }">
          <!-- 后面的卡：真内容，只露出一条渐变头；容器透明，不会出现白框 -->
          <div
            v-for="(c, i) in behindCards"
            :key="c.id"
            class="stack-card behind"
            :style="behindStyle(i)"
          >
            <div class="card-face front">
              <div class="card-head">
                <span class="tag">{{ c.category || '资料卡' }}</span>
                <span class="idx">{{ cardIndex + i + 2 }} / {{ cardItems.length }}</span>
              </div>
              <h3 class="card-title">{{ c.title }}</h3>
              <p class="card-text">{{ c.card_front || c.title }}</p>
            </div>
          </div>

          <div v-if="currentCard" class="stack-card lv0" @click="flip()">
            <div class="card-inner">
              <div class="card-face front">
                <div class="card-head">
                  <span class="tag">{{ currentCard.category || '资料卡' }}</span>
                  <span class="idx">{{ cardIndex + 1 }} / {{ cardItems.length }}</span>
                </div>
                <h3 class="card-title">{{ currentCard.title }}</h3>
                <p class="card-text">{{ currentCard.card_front || currentCard.title }}</p>
                <div class="card-foot">
                  <span class="hint">点击卡片翻转看要点</span>
                  <button class="card-act" @click.stop="openCardImages(currentCard)">
                    {{ actLabel }}
                  </button>
                </div>
              </div>
              <div class="card-face back">
                <div class="card-head">
                  <span class="tag">要点</span>
                  <span class="idx">背面</span>
                </div>
                <p class="card-text">{{ currentCard.card_back || '暂无背面内容' }}</p>
                <div class="card-foot">
                  <span class="hint">点击翻回正面</span>
                  <button class="card-act" @click.stop="openCardImages(currentCard)">
                    {{ actLabel }}
                  </button>
                </div>
              </div>
            </div>
          </div>
        </div>
        <div class="stack-bar">
          <button :disabled="cardIndex <= 0" @click="prevCard">上一张</button>
          <button class="primary" @click="flip">{{ flipped ? '再翻一遍' : '翻转看要点' }}</button>
          <button :disabled="cardIndex >= cardItems.length - 1" @click="nextCard">下一张</button>
        </div>
        <div class="font-row">
          <span>字号</span>
          <button :class="{ on: fontScale === 0.9 }" @click="setScale(0.9)">A-</button>
          <button :class="{ on: fontScale === 1 }" @click="setScale(1)">A</button>
          <button :class="{ on: fontScale === 1.15 }" @click="setScale(1.15)">A+</button>
        </div>
      </section>

    <main class="list" v-if="materials.length">
      <!-- 讲义 / 试卷：纵向专属卡片（带"阅读/下载/去考试"按钮，普通列表给不了这些动作） -->
      <template v-if="activeType === 'lecture' || activeType === 'paper'">
        <article v-for="m in materials" :key="m.id" class="type-card">
          <h3>{{ m.title }}</h3>
          <p v-if="activeType === 'lecture' && lectureMetaLine(m)" class="type-meta">
            {{ lectureMetaLine(m) }}
          </p>
          <p v-if="activeType === 'paper'" class="type-meta">{{ paperMetaLine(m) }}</p>
          <p class="type-meta">{{ m.has_files ? `共 ${m.file_count} 份原件` : '暂无原件' }}</p>
          <div class="type-actions">
            <template v-if="activeType === 'lecture'">
              <button class="shelf-btn primary" @click="openDetail(m)">在线阅读</button>
              <button class="shelf-btn" :disabled="!m.has_files" @click="downloadOriginals(m)">
                下载原件
              </button>
            </template>
            <template v-else>
              <button class="shelf-btn primary" :disabled="!m.has_files" @click="downloadOriginals(m)">
                下载原卷
              </button>
              <!-- P1-M（2026-11-24）：与电脑端对齐，试卷也能在线看卷面（系统内渲染页图） -->
              <button
                class="shelf-btn"
                :disabled="!m.has_files && !m.read_time"
                title="在线查看卷面（系统内渲染，可上下翻页）"
                @click="openDetail(m)"
              >
                在线阅读
              </button>
              <button
                :class="['shelf-btn', canExam(m) ? 'go' : 'off']"
                :disabled="!canExam(m)"
                :title="canExam(m) ? '去考试页作答' : examHint(m)"
                @click="goExam(m)"
              >
                {{ canExam(m) ? '去考试' : '暂不可考' }}
              </button>
            </template>
          </div>
          <p v-if="activeType === 'paper' && !canExam(m)" class="shelf-off-note">{{ examHint(m) }}</p>
        </article>
      </template>

      <!-- 文章 / 卡片：原列表样式（卡片另有上方 3D 栈） -->
      <template v-else>
        <div v-for="m in materials" :key="m.id" class="card" @click="toggleDetail(m)">
          <div class="m-title">{{ m.title }}</div>
          <div class="m-meta">
            <span class="tag">{{ typeName(m.type) }}</span>
            <span v-if="m.is_generic" class="tag tag-generic">通用技巧</span>
            <span v-if="m.duration" class="tag">⏱ {{ m.duration }}分钟</span>
            <span v-if="m.read_time" class="tag">阅读 {{ m.read_time }}分钟</span>
            <span v-if="m.is_studied" class="done">已学</span>
            <span v-if="m.progress_percent" class="progress">进度 {{ m.progress_percent }}%</span>
          </div>
          <div v-if="expandedId === m.id" class="detail" @click.stop>
            <p v-if="m.summary" class="summary">{{ m.summary }}</p>
            <button class="view-btn" @click="openDetail(m)">查看详情</button>
          </div>
          <!-- Q-34（2026-11-17）：文章/卡片的阅读入口原来藏在「点开卡片 → 查看详情」里，
               用户根本发现不了，于是反馈「手机端看不了讲义/文章」。这里常显一个阅读按钮。 -->
          <div class="m-actions">
            <button class="view-btn" @click.stop="openDetail(m)">阅读全文</button>
          </div>
        </div>
      </template>
    </main>

    <!-- 空态：按"科目+类型"给具体说明（B-M1 需求：没资料就显示无资料）。
         空态要占满剩余高度并垂直居中，否则会贴在屏幕最底部（实测第一版就是这样）。 -->
    <div v-if="!materials.length && !loading" class="empty empty-page">
      <div class="empty-title">{{ emptyText.title }}</div>
      <div class="empty-hint">{{ emptyText.hint }}</div>
      <div class="empty-hint">上传并上架后会出现在这里</div>
    </div>
    <div v-if="loading" class="empty empty-page">加载中...</div>


    <!-- D82（2026-11-27）：手机端「我的」私有资料库 + 回收站。
         此前手机端只能浏览公共库，自己上传的资料（含建好的考试卷）在手机上没有任何入口，
         等于电脑端上传完就看不见了。数据源与电脑端完全一致：
           scope=mine / scope=shared 拉私有与老师分享，/my/recycle 拉回收站。 -->
    <div v-if="mineOpen" class="modal-mask" @click="mineOpen = false">
      <div class="modal" @click.stop>
        <div class="modal-header">
          <span class="modal-title">{{ mineView === 'mine' ? '我的资料' : '回收站' }}</span>
          <button class="modal-close" @click="mineOpen = false" aria-label="关闭">✕</button>
        </div>
        <div class="modal-body">
          <div class="mine-switch">
            <button :class="['mine-switch-btn', { on: mineView === 'mine' }]" type="button"
                    @click="mineView = 'mine'; loadMine()">我的资料</button>
            <button :class="['mine-switch-btn', { on: mineView === 'recycle' }]" type="button"
                    @click="mineView = 'recycle'; loadRecycle()">回收站</button>
          </div>

          <div v-if="mineLoading" class="empty">加载中...</div>

          <template v-else-if="mineView === 'mine'">
            <p v-if="!mineItems.length" class="empty">还没有私有资料。用上面的「批量」或「创建」上传。</p>
            <ul v-else class="mine-list">
              <li v-for="it in mineItems" :key="it.id" class="mine-item">
                <div class="mine-title">{{ it.title }}</div>
                <div class="m-meta">
                  <span class="tag">私有</span>
                  <span class="tag">{{ typeName(it.type) }}</span>
                  <!-- D82：建好卷的私有考试卷，手机上直接能进考试。
                       注意取的是嵌套的 paper.exam_paper_id（与电脑端 materials.vue:147 同一口径）；
                       顶层 exam_paper_id 只有 scope=shared 的「老师分享」才有值。 -->
                  <button v-if="examPaperIdOf(it)" class="mine-btn mine-btn--primary" type="button"
                          @click="gotoExam(examPaperIdOf(it)!)">进入考试</button>
                </div>
                <div class="mine-ops">
                  <button class="mine-btn" type="button" @click="openDetail(it)">查看</button>
                  <button class="mine-btn mine-btn--danger" type="button" @click="removeMine(it)">删除</button>
                </div>
              </li>
            </ul>
          </template>

          <template v-else>
            <p class="mine-hint">删除的资料保留 {{ recycleKeepDays }} 天，到期自动清理</p>
            <p v-if="!recycleItems.length" class="empty">回收站是空的</p>
            <ul v-else class="mine-list">
              <li v-for="it in recycleItems" :key="it.id" class="mine-item">
                <div class="mine-title">{{ it.title }}</div>
                <div class="mine-hint">{{ fmtDeleted(it.deleted_at) }} 删除 · 还剩 {{ it.days_left }} 天</div>
                <div class="mine-ops">
                  <button class="mine-btn mine-btn--primary" type="button" @click="restoreMine(it)">恢复</button>
                </div>
              </li>
            </ul>
          </template>
        </div>
      </div>
    </div>

    <!-- 资料详情弹层（页内展示；原实现跳 /materials/{subject}?id= 该路由不存在，必然 404） -->
    <div v-if="detailVisible" class="modal-mask" @click="closeDetail">
      <div class="modal" @click.stop>
        <div class="modal-header">
          <span class="modal-title">{{ detailData ? detailData.title : '' }}</span>
          <button class="modal-close" @click="closeDetail" aria-label="关闭">✕</button>
        </div>
        <div class="modal-body">
          <div v-if="detailLoading" class="empty">加载中...</div>
          <div v-else-if="detailError" class="empty">{{ detailError }}</div>
          <template v-else-if="detailData">
            <video
              v-if="detailData.video_url"
              class="detail-video"
              :src="detailData.video_url"
              controls
              playsinline
            ></video>
            <img
              v-if="detailData.cover_image"
              class="detail-cover"
              :src="detailData.cover_image"
              alt="资料封面"
            />
            <div class="m-meta">
              <span class="tag">{{ typeName(detailData.type) }}</span>
              <span v-if="detailData.read_time" class="tag">阅读 {{ detailData.read_time }}分钟</span>
            </div>
            <p v-if="detailData.summary" class="summary">{{ detailData.summary }}</p>
            <!-- L3：讲义/试卷的元数据与原卷下载入口（原来弹层里完全没有） -->
            <p v-if="detailData.type === 'paper'" class="summary">{{ paperMetaLine(detailData) }}</p>
            <p v-else-if="detailData.type === 'lecture' && lectureMetaLine(detailData)" class="summary">
              {{ lectureMetaLine(detailData) }}
            </p>
            <!-- P1-M（2026-11-24）：与电脑端同款——正文有「内容」、原件有「原件」，
                 正文为空时**直接落到原件查看器**。以前手机端只有正文 + 下载按钮，
                 讲义/试卷在手机上等于看不到内容。 -->
            <div v-if="detailHasBody" class="detail-tabs">
              <button
                v-if="detailHtml"
                type="button"
                class="detail-tab"
                :class="{ 'is-on': detailTab === 'content' }"
                @click="detailTab = 'content'"
              >
                内容
              </button>
              <button
                v-if="(detailData.files || []).length"
                type="button"
                class="detail-tab"
                :class="{ 'is-on': detailTab === 'orig' }"
                @click="detailTab = 'orig'"
              >
                原件（{{ detailData.files!.length }}）
              </button>
            </div>

            <div
              v-if="detailTab === 'content' && detailHtml"
              class="detail-content"
              v-html="renderQuestionContent(detailHtml)"
            />
            <MaterialDocViewer
              v-else-if="(detailData.files || []).length"
              :files="detailData.files || []"
              :doc="detailDoc"
            />
            <div v-else class="empty">这份资料暂时没有可读内容。</div>

            <div v-if="detailData.card_back" class="detail-card-back" v-html="renderQuestionContent(detailData.card_back)"></div>
            <div v-if="(detailData.files || []).length" class="modal-files">
              <p class="modal-files-title">原件（{{ detailData.files!.length }}）</p>
              <div v-for="f in detailData.files" :key="f.file_id" class="modal-file-row">
                <span class="modal-file-name">{{ f.file_name }}</span>
                <em>{{ f.size_label }}</em>
                <button class="shelf-btn" @click="detailTab = 'orig'">预览</button>
                <button class="shelf-btn" @click="downloadFile(f)">下载</button>
              </div>
            </div>
            <p v-else-if="detailData.type === 'lecture' || detailData.type === 'paper'" class="empty">
              这份资料还没有原件，暂时无法下载。
            </p>
          </template>
        </div>
        <div class="modal-actions">
          <button
            v-if="detailData && detailData.type === 'paper'"
            class="action-btn"
            :disabled="!canExam(detailData)"
            :title="canExam(detailData) ? '去考试页作答' : examHint(detailData)"
            @click="goExam(detailData)"
          >
            {{ canExam(detailData) ? '去考试' : '暂不可考' }}
          </button>
          <button class="action-btn" @click="markStudied">标记已学</button>
          <button class="action-btn" @click="closeDetail">关闭</button>
        </div>
      </div>
    </div>

    <!-- 创建卡片：选科目 → 填字段 + 1~2 张配图 → 保存即公开（免审批） -->
    <CardCreateForm
      :open="createOpen"
      :subject="activeSubject"
      @close="createOpen = false"
      @saved="onCardCreated"
    />

    <!-- 卡片上的「查看配图」直接打开全图，不用再去下面的列表里找 -->
    <ImageLightbox
      :open="lightbox.open"
      :images="lightbox.images"
      :start-index="lightbox.index"
      @close="lightbox.open = false"
    />

    <!-- 2026-11-25（检索方案 B）：全屏搜索层 -->
    <Teleport to="body">
      <div v-if="searchOpen" class="ms-layer" role="dialog" aria-modal="true" aria-label="搜索资料">
        <header class="ms-head">
          <button class="ms-back" type="button" aria-label="关闭搜索" @click="closeSearch">←</button>
          <label class="ms-box">
            <span class="ms-icon" aria-hidden="true">⌕</span>
            <input
              ref="msInput"
              v-model="msKeyword"
              class="ms-input"
              type="search"
              enterkeyhint="search"
              placeholder="搜标题 / 卡片 / 分类"
              aria-label="搜索资料"
              @keydown.enter.prevent="runMobileSearch"
              @keydown.esc="closeSearch"
            />
            <button v-if="msKeyword" class="ms-clear" type="button" aria-label="清空" @click="clearMobileSearch">✕</button>
          </label>
        </header>

        <div v-if="!msKeyword.trim()" class="ms-recent">
          <div class="ms-recent__head">
            <span>最近搜索</span>
            <button v-if="recent.length" type="button" class="ms-recent__clear" @click="clearRecent">清空</button>
          </div>
          <div class="ms-recent__list">
            <button v-for="w in recent" :key="w" type="button" class="ms-chip" @click="pickRecent(w)">{{ w }}</button>
            <span v-if="!recent.length" class="ms-recent__empty">还没有搜索记录</span>
          </div>
        </div>

        <div class="ms-body">
          <p v-if="msLoading" class="ms-status">搜索中…</p>
          <p v-else-if="msKeyword.trim()" class="ms-status">
            命中 {{ msTotal }} 条 · 资料：{{ subjectLabel }}
            <span v-if="msTotal > msHits.length"> · 只显示前 {{ msHits.length }} 条</span>
          </p>
          <p v-else class="ms-status">输入关键词开始搜索（标题 / 卡片正反面 / 分类）</p>

          <div v-if="msKeyword.trim() && !msLoading && !msHits.length" class="ms-empty">
            <span>🔍</span>
            <p>没有找到「{{ msKeyword.trim() }}」相关内容</p>
            <p class="ms-empty__hint">试试更短的词，或换一个科目</p>
          </div>

          <article v-for="it in msHits" :key="`s-${it.type}-${it.id}`" class="ms-card" @click="openFromSearch(it)">
            <span class="ms-card__dot" aria-hidden="true" />
            <div class="ms-card__main">
              <p class="ms-card__title" v-html="msHl(it.title)" />
              <p class="ms-card__meta">
                {{ typeName(it.type) }}
                <template v-if="it.category"> · {{ it.category }}</template>
                <template v-if="it.summary"> · {{ it.summary.slice(0, 28) }}</template>
              </p>
            </div>
          </article>
        </div>
      </div>
    </Teleport>

    <!-- v12.1 手机端底栏（origin/main）：资料为「资料」tab 的唯一入口 -->
    <MobileTabBar active="materials" />
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onMounted, reactive, ref, watch } from 'vue';
import { storeToRefs } from 'pinia';
import { useRoute, useRouter } from 'vue-router';
import { renderQuestionContent } from '@/utils/questionRender';
import { ElMessage } from 'element-plus';
import { useLibraryStore } from '@/modules/library/store';
import { collectCardImages } from '@/utils/materialImages';
import {
  canExam,
  emptyTextOf,
  examHint,
  lectureMetaLine,
  MOBILE_TYPE_TABS,
  normalizeTypeTab,
  paperMetaLine,
  type MobileTypeTab
} from '@/utils/materialShelf';
import {
  downloadMaterialFile,
  fetchLibraryDetail,
  fetchLibraryList,
  type LibraryMaterial,
  type MaterialFileItem
} from '@/modules/library/api';
import { highlightHtml, splitKeywords } from '@/utils/materialSearch';
import { clearRecentSearches, loadRecentSearches, pushRecentSearch } from '@/utils/recentSearch';
import CardCreateForm from '@/components/materials/CardCreateForm.vue';
import ImageLightbox from '@/components/materials/ImageLightbox.vue';
import MaterialDocViewer from '@/components/materials/MaterialDocViewer.vue';
import MobileTabBar from '@/components/mobile/MobileTabBar.vue';

const router = useRouter();
const route = useRoute();
const goRecruitment = () => router.push('/mobile/recruit');
const library = useLibraryStore();
const { items: materials, loading, selected: detailData } = storeToRefs(library);

const subjects = [
  { key: 'xingce', name: '行测' },
  { key: 'shenlun', name: '申论' },
  { key: 'gongzhuan', name: '公专' }
] as const;
/** 支持 `?subject=` 深链（PC 端"去看公专/申论"、分享链接都能直接落到对应科目） */
const querySubject = String(route.query.subject || '');
const initialSubject = (['xingce', 'shenlun', 'gongzhuan'] as const).includes(
  querySubject as 'xingce' | 'shenlun' | 'gongzhuan'
)
  ? (querySubject as 'xingce' | 'shenlun' | 'gongzhuan')
  : 'xingce';
const activeSubject = ref<'xingce' | 'shenlun' | 'gongzhuan'>(initialSubject);
const expandedId = ref<number | null>(null);

// ===== B-M1：资料类型二级 tab =====
// 顺序与文案来自 `MOBILE_TYPE_TABS`（讲义/文章/卡片/试卷）；默认「卡片」（D-T6）。
// 深链 `?type=` 走 `normalizeTypeTab` 归一化，非法值回落默认，不白屏。
const typeTabs = MOBILE_TYPE_TABS;
const activeType = ref<MobileTypeTab>(normalizeTypeTab(route.query.type));
const emptyText = computed(() => emptyTextOf(activeSubject.value, activeType.value));

// ===== 创建卡片（学生自建，免审批）=====
const createOpen = ref(false);
const onCardCreated = async (payload: Record<string, unknown>) => {
  createOpen.value = false;
  const subj = String(payload?.subject || activeSubject.value);
  if (subj !== activeSubject.value) activeSubject.value = subj as typeof activeSubject.value;
  ElMessage.success('卡片已创建并公开展示');
  await fetchMaterials();
};

// ===== D82（2026-11-27）：我的私有资料库 + 回收站 =====
// 数据源与电脑端 `views/student/materials.vue` 完全一致，不新增后端端点：
//   scope=mine / scope=shared → 私有资料与老师分享；/api/materials/my/recycle → 回收站。
const mineOpen = ref(false);
const mineView = ref<'mine' | 'recycle'>('mine');
const mineLoading = ref(false);
const mineItems = ref<LibraryMaterial[]>([]);
const recycleItems = ref<Array<{ id: number; title: string; deleted_at: string; days_left: number; legacy?: boolean }>>([]);
const recycleKeepDays = ref(7);

/** 与电脑端同款取 token 的方式，避免多出第二套凭据逻辑 */
function authHeaders(): Record<string, string> {
  try {
    const st = JSON.parse(localStorage.getItem('__VTJ_AUTH_STATE__') || 'null');
    return st?.token ? { Authorization: `Bearer ${st.token}` } : {};
  } catch {
    return {};
  }
}

function openMine(): void {
  mineOpen.value = true;
  mineView.value = 'mine';
  void loadMine();
}

async function loadMine(): Promise<void> {
  mineLoading.value = true;
  try {
    // subject 必传：后端 /api/materials 对 scope=mine/shared 缺 subject 会 422（实测），
    // 且私有资料本来就按学科分区，与电脑端传法一致。
    const subject = activeSubject.value;
    const [mine, shared] = await Promise.all([
      fetchLibraryList({ subject, scope: 'mine', pageSize: 50 }),
      fetchLibraryList({ subject, scope: 'shared', pageSize: 50 })
    ]);
    // 私有在前、老师分享在后（与电脑端同序）
    mineItems.value = [...(mine.items || []), ...(shared.items || [])];
  } catch (e) {
    mineItems.value = [];
    ElMessage.error('私有资料加载失败');
    console.warn('[MobileMaterials] 私有资料加载失败', e);
  } finally {
    mineLoading.value = false;
  }
}

async function loadRecycle(): Promise<void> {
  mineLoading.value = true;
  try {
    const res = await fetch('/api/materials/my/recycle', { headers: authHeaders() });
    const data = await res.json();
    recycleKeepDays.value = data?.keep_days ?? 7;
    recycleItems.value = data?.items || [];
  } catch {
    recycleItems.value = [];
  } finally {
    mineLoading.value = false;
  }
}

async function removeMine(it: LibraryMaterial): Promise<void> {
  try {
    const res = await fetch(`/api/materials/my/${it.id}`, { method: 'DELETE', headers: authHeaders() });
    const data = await res.json();
    if (!res.ok) throw new Error(data?.detail || `删除失败（${res.status}）`);
    ElMessage.success(data?.note || '已移入回收站（7 天后自动清理）');
    await loadMine();
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '删除失败');
  }
}

async function restoreMine(it: { id: number; title: string }): Promise<void> {
  try {
    const res = await fetch(`/api/materials/my/${it.id}/restore`, { method: 'POST', headers: authHeaders() });
    if (!res.ok) throw new Error('恢复失败');
    ElMessage.success('已恢复');
    await loadRecycle();
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '恢复失败');
  }
}

/**
 * 回收站里 deleted_at 是带 +08:00 的 ISO，显示成「11-26 16:15」即可。
 * 历史行 deleted_at 为 NULL（改造前的删除没有记录时间），显示「较早」。
 */
function fmtDeleted(v?: string | null): string {
  if (!v) return '较早';
  const d = new Date(v);
  if (Number.isNaN(d.getTime())) return String(v);
  const p = (n: number) => String(n).padStart(2, '0');
  return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

/**
 * 取一条资料的可作答卷 id。
 *
 * 两个来源，缺一不可（与电脑端 materials.vue 完全同口径）：
 *   · `paper.exam_paper_id` —— 自己上传建好的私有考试卷（scope=mine 走这条）
 *   · `exam_paper_id`       —— 老师分享给我的卷（scope=shared 才有顶层字段，后端注释已说明）
 * 任一为 null 就说明这条资料没有可作答卷，不该显示「进入考试」。
 */
function examPaperIdOf(it: LibraryMaterial): number | null {
  const nested = (it.paper as { exam_paper_id?: number | null } | null | undefined)?.exam_paper_id;
  return nested ?? it.exam_paper_id ?? null;
}

/** 进自己的私有考试卷（与电脑端「进入考试」同一目标路径） */
function gotoExam(paperId: number): void {
  mineOpen.value = false;
  void router.push(`/paper-answer?paper_id=${paperId}`);
}

// ===== 资料详情弹层 =====
const detailVisible = ref(false);
const detailLoading = ref(false);
const detailError = ref('');
const currentMaterial = ref<any>(null);

/**
 * P1-M（2026-11-24）：详情弹层的「内容 / 原件」页签。
 *
 * 电脑端 `views/student/materials.vue` 用的是同一套交互；手机端以前只渲染正文，
 * 正文为空（14 条讲义/试卷）时等于什么都看不到，所以这里补同款查看器。
 * 正文优先用服务端消毒过的 `content_html`，老接口回落 `content`。
 */
const detailTab = ref<'content' | 'orig'>('content');
const detailHtml = computed(() => String(detailData.value?.content_html || detailData.value?.content || ''));
const detailHasBody = computed(
  () => Boolean(detailHtml.value) || (detailData.value?.files || []).length > 0
);
const detailDoc = computed(() => detailData.value?.doc || null);

const closeDetail = () => {
  detailVisible.value = false;
  detailError.value = '';
  currentMaterial.value = null;
  library.clearSelection();
};

const loadDetail = async (id: number) => {
  detailLoading.value = true;
  detailError.value = '';
  detailTab.value = 'content';
  try {
    const detail = await library.openMaterial(id);
    if (!detail) {
      detailError.value = library.error || '资料加载失败，请检查网络后重试';
    } else {
      // 正文为空但有原件 → 直接落到原件（与电脑端一致）
      detailTab.value = detailHtml.value ? 'content' : 'orig';
    }
  } finally {
    detailLoading.value = false;
  }
};

// 上报学习进度（进度只存后端，不写 localStorage）
const markStudied = async () => {
  const m = currentMaterial.value;
  if (!m || m.id == null) return;
  const ok = await library.reportProgress(m.id, 100, true);
  if (ok) {
    ElMessage.success('已标记为学完');
    closeDetail();
  } else {
    ElMessage.error('提交进度失败，请稍后重试');
  }
};

const goBack = () => {
  if (window.history.length > 1) router.back();
  else router.push('/mobile/home');
};

/** 2026-11-25：手机端「批量」→ 建卡页 Excel 页签（与电脑端「上传我的卡片」同一页） */
const goUpload = () => {
  router.push({ path: '/materials/upload', query: { tab: 'excel' } });
};

const typeName = (t: string) => {
  return {
    video_intro: '入门视频',
    video_advanced: '进阶视频',
    article: '文章',
    lecture: '讲义',
    paper: '试卷',
    card: '知识卡片'
  }[t] || '资料';
};

/* ---------------- 检索（2026-11-25，方案 B：圆形按钮 + 全屏搜索层） ---------------- */
const searchOpen = ref(false);
const msKeyword = ref('');
const msHits = ref<LibraryMaterial[]>([]);
const msTotal = ref(0);
const msLoading = ref(false);
const msInput = ref<HTMLInputElement | null>(null);
const recent = ref<string[]>([]);
let msTimer: number | undefined;

const searchWords = computed(() => splitKeywords(msKeyword.value));
const subjectLabel = computed(() => subjects.find((s) => s.key === activeSubject.value)?.name || '公专');

function msHl(text?: string | null): string {
  return highlightHtml(text || '', searchWords.value);
}

/* 2026-11-25（D21）：最近搜索改走共享 util，与电脑端/管理端同一个 key，避免三处漂移 */
function loadRecent(): void {
  recent.value = loadRecentSearches();
}

function pushRecent(word: string): void {
  recent.value = pushRecentSearch(word);
}

function clearRecent(): void {
  clearRecentSearches();
  recent.value = [];
}

function pickRecent(word: string): void {
  msKeyword.value = word;
  void runMobileSearch();
}

async function openSearch(): Promise<void> {
  searchOpen.value = true;
  loadRecent();
  await nextTick();
  msInput.value?.focus();
}

function closeSearch(): void {
  searchOpen.value = false;
}

function clearMobileSearch(): void {
  window.clearTimeout(msTimer);
  msKeyword.value = '';
  msHits.value = [];
  msTotal.value = 0;
  msInput.value?.focus();
}

/** 服务端检索：跨类型（type 不传），只搜已上架 + 资料库投放位的行 */
async function runMobileSearch(): Promise<void> {
  window.clearTimeout(msTimer);
  const kw = msKeyword.value.trim();
  if (!kw) {
    msHits.value = [];
    msTotal.value = 0;
    return;
  }
  msLoading.value = true;
  try {
    const res = await fetchLibraryList({ subject: activeSubject.value, keyword: kw, pageSize: 50 });
    msHits.value = res.items || [];
    msTotal.value = Number(res.total || 0);
    pushRecent(kw);
  } catch (e) {
    console.warn('[MobileMaterials] 检索失败', e);
    msHits.value = [];
    msTotal.value = 0;
    ElMessage.error('检索失败，请稍后重试');
  } finally {
    msLoading.value = false;
  }
}

watch(msKeyword, () => {
  window.clearTimeout(msTimer);
  msTimer = window.setTimeout(() => {
    void runMobileSearch();
  }, 300);
});

/** 点结果：直接打开该资料的详情弹层（复用现有 openDetail） */
function openFromSearch(it: LibraryMaterial): void {
  searchOpen.value = false;
  void openDetail(it);
}

/** 下载原件/原卷：走鉴权端点（原件不在公开目录），失败给明确提示 */
const downloadOriginals = async (m: any) => {
  if (!m?.id) return;
  try {
    const d = await fetchLibraryDetail(m.id);
    const files: MaterialFileItem[] = d.files || [];
    if (!files.length) {
      ElMessage.warning('这份资料没有原件');
      return;
    }
    for (const f of files) await downloadMaterialFile(f);
  } catch (e: any) {
    ElMessage.error('下载失败：' + (e?.message || '网络异常'));
  }
};

/** 去考试：与 PC 端一致，只送人到考试页（开考会在账号里留进行中记录） */
const goExam = (m: any) => {
  if (!canExam(m)) return;
  router.push('/student/papers');
};

/** 弹层里单个原件下载 */
const downloadFile = async (f: MaterialFileItem) => {
  try {
    await downloadMaterialFile(f);
  } catch (e: any) {
    ElMessage.error('下载失败：' + (e?.message || '网络异常'));
  }
};

const switchSubject = (key: 'xingce' | 'shenlun' | 'gongzhuan') => {
  activeSubject.value = key;
  expandedId.value = null;
  closeDetail();          // 切科目时关掉详情，避免"点开的是上一个科目的资料"
  fetchMaterials();
};

/** 切类型：关弹层、重置卡片栈、重新拉该类型（后端按 type 过滤） */
const switchType = (key: MobileTypeTab) => {
  if (key === activeType.value) return;
  activeType.value = key;
  expandedId.value = null;
  cardIndex.value = 0;
  flipped.value = false;
  closeDetail();
  fetchMaterials();
};

const toggleDetail = (m: any) => {
  expandedId.value = expandedId.value === m.id ? null : m.id;
};

const fetchMaterials = async () => {
  await library.load({
    subject: activeSubject.value,
    type: activeType.value,
    page: 1,
    pageSize: 50
  });
};

const openDetail = async (m: any) => {
  if (!m || m.id == null) {
    ElMessage.info('该资料暂时无法打开');
    return;
  }
  currentMaterial.value = m;
  detailVisible.value = true;
  await loadDetail(m.id);
};

// ===== 卡片栈：后面卡（真内容）+ 顶层卡 3D 翻转 + 切换 + 字号 =====
const BEHIND_MAX = 3;
const cardIndex = ref(0);
const flipped = ref(false);
const fontScale = ref(1);

const cardItems = computed(() =>
  (materials.value as any[]).filter((m) => m.type === 'card' && m.card_front)
);
const currentCard = computed(() => cardItems.value[cardIndex.value] || null);
/** 后面叠着的卡片（真内容，翻转时能看见它的文字） */
const behindCards = computed(() =>
  cardItems.value.slice(cardIndex.value + 1, cardIndex.value + 1 + BEHIND_MAX)
);
/** 当前卡的全部配图（封面 + 正文附图），用于卡片上的「查看配图」 */
const currentImages = computed(() => collectCardImages(currentCard.value as any));
const actLabel = computed(() =>
  currentImages.value.length ? `查看配图（${currentImages.value.length}）` : '查看详情'
);

/**
 * 后面卡片的定位：只往上露一条（-9px/层）并左右各内缩 6px/层，
 * 这样它的白色卡身完全被顶层卡盖住 —— 不会再出现「白框」，
 * 但翻转时顶层卡转开，后面的卡片正文就能看见。
 */
const behindStyle = (i: number) => ({
  top: `${30 - (i + 1) * 9}px`,
  left: `${(i + 1) * 6}px`,
  right: `${(i + 1) * 6}px`,
  zIndex: 8 - i
});

// 全图查看器（复用电脑端的同一个组件）
const lightbox = reactive({ open: false, index: 0, images: [] as string[] });
const openCardImages = (c: any) => {
  const list = collectCardImages(c);
  if (list.length) {
    lightbox.images = list;
    lightbox.index = 0;
    lightbox.open = true;
    return;
  }
  openDetail(c);
};

const flip = () => {
  if (cardItems.value.length) flipped.value = !flipped.value;
};
// 翻页动效：两个方向都朝「右」——下一页时当前卡向右飞走，上一页时上一张从右边飞回来
const phase = ref<'idle' | 'leaving' | 'entering' | 'entering-prev'>('idle');
let phaseTimer: number | undefined;
function playSwitch(delta: number) {
  if (phase.value !== 'idle') return;
  if (delta > 0) {
    // 下一页：当前卡向右飞出 → 换下一张 → 新卡轻微落定（它本来就在后面）
    phase.value = 'leaving';
    phaseTimer = window.setTimeout(() => {
      cardIndex.value += 1;
      flipped.value = false;
      phase.value = 'entering';
      phaseTimer = window.setTimeout(() => { phase.value = 'idle'; }, 240);
    }, 220);
  } else {
    // 上一页：先回退索引，再让上一张从右侧飞回来盖住
    cardIndex.value -= 1;
    flipped.value = false;
    phase.value = 'entering-prev';
    phaseTimer = window.setTimeout(() => { phase.value = 'idle'; }, 280);
  }
}
const nextCard = () => {
  if (cardIndex.value < cardItems.value.length - 1) playSwitch(1);
};
const prevCard = () => {
  if (cardIndex.value > 0) playSwitch(-1);
};
const setScale = (v: number) => {
  fontScale.value = v;
};
const stackStyle = computed(() => ({ '--sm-font-scale': String(fontScale.value) }));

onMounted(fetchMaterials);
</script>

<style scoped>
.page {
  min-height: 100vh;
  padding-bottom: 72px;
  background: #F5F7FA;
  font-family: 'PingFang SC', 'Microsoft YaHei', 'Noto Sans SC', sans-serif;
  display: flex;
  flex-direction: column;
}
.mode-tabs {
  display: flex;
  gap: 8px;
  padding: 10px 12px 0;
  background: #fff;
}
.mode-tab {
  flex: 1;
  text-align: center;
  padding: 8px 0;
  font-size: 14px;
  color: #5a6488;
  border-bottom: 2px solid transparent;
  cursor: pointer;
}
.mode-tab.active {
  color: #1a2b5f;
  font-weight: 700;
  border-bottom-color: #1a2b5f;
}
.topbar {
  height: 48px;
  background: #fff;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 12px;
  border-bottom: 1px solid #e8ecf1;
}
.back-btn {
  background: none;
  border: none;
  font-size: 22px;
  color: #1a2b5f;
  cursor: pointer;
  padding: 4px 8px;
}
.title {
  font-size: 16px;
  font-weight: 600;
  color: #1a2b5f;
  margin: 0;
  flex: 1;
  text-align: center;
}
/* 2026-11-25（检索方案 B）：圆形放大镜按钮 + 全屏搜索层 */
.m-search-btn {
  position: relative;
  flex: none;
  width: 30px;
  height: 30px;
  min-width: 30px;
  padding: 0;
  margin-right: 6px;
  border-radius: 50%;
  border: 1px solid #dfe5ef;
  background: #f5f7fb;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: #41506a;
  font-size: 15px;
  line-height: 1;
  cursor: pointer;
}
/* 触摸热区扩到 44×44：视觉 30px，手指仍然好点 */
.m-search-btn::after {
  content: '';
  position: absolute;
  inset: -7px;
  border-radius: 50%;
}
.m-search-btn:active {
  background: #e9edf6;
}
.m-search-glyph {
  display: block;
  transform: translateY(-1px);
}
/* 全屏搜索层 */
.ms-layer {
  position: fixed;
  inset: 0;
  z-index: 2600;
  display: flex;
  flex-direction: column;
  background: var(--app-bg, #f4f6fa);
  padding-bottom: env(safe-area-inset-bottom);
}
.ms-head {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 12px;
  background: #fff;
  border-bottom: 1px solid var(--app-line, #e6eaf2);
}
.ms-back {
  flex: none;
  border: 0;
  background: none;
  font-size: 18px;
  color: #41506a;
  padding: 4px 6px;
  cursor: pointer;
}
.ms-box {
  flex: 1;
  display: flex;
  align-items: center;
  gap: 6px;
  height: 36px;
  padding: 0 10px;
  border: 1px solid var(--app-line, #e6eaf2);
  border-radius: 999px;
  background: #f7f9fc;
}
.ms-icon {
  font-size: 14px;
  color: #8896ab;
}
.ms-input {
  flex: 1;
  min-width: 0;
  border: 0;
  background: transparent;
  font-size: 13.5px;
  color: var(--app-text, #1a2030);
  outline: none;
}
.ms-input::-webkit-search-cancel-button {
  display: none;
}
.ms-clear {
  flex: none;
  border: 0;
  background: none;
  color: #8896ab;
  font-size: 13px;
  cursor: pointer;
}
.ms-recent {
  padding: 10px 12px 4px;
}
.ms-recent__head {
  display: flex;
  justify-content: space-between;
  font-size: 11.5px;
  color: #8896ab;
  margin-bottom: 6px;
}
.ms-recent__clear {
  border: 0;
  background: none;
  color: #8896ab;
  font-size: 11.5px;
  cursor: pointer;
}
.ms-recent__list {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}
.ms-chip {
  border: 1px solid var(--app-line, #e6eaf2);
  background: #fff;
  color: #41506a;
  border-radius: 999px;
  padding: 4px 12px;
  font-size: 12.5px;
  cursor: pointer;
}
.ms-recent__empty {
  font-size: 12px;
  color: #98a0b3;
}
.ms-body {
  flex: 1;
  overflow: auto;
  padding: 4px 12px 24px;
}
.ms-status {
  margin: 8px 2px 10px;
  font-size: 12px;
  color: #1d4ed8;
  font-weight: 700;
}
.ms-empty {
  padding: 36px 0;
  text-align: center;
  color: var(--app-text-sub, #5f6b80);
  font-size: 13px;
}
.ms-empty span {
  font-size: 26px;
}
.ms-empty p {
  margin: 8px 0 0;
}
.ms-empty__hint {
  font-size: 12px;
  color: #98a0b3;
}
.ms-card {
  display: flex;
  gap: 8px;
  align-items: flex-start;
  padding: 10px 12px;
  margin-bottom: 8px;
  background: #fff;
  border: 1px solid var(--app-line, #e6eaf2);
  border-radius: 14px;
  box-shadow: var(--app-shadow-card, 0 2px 12px rgba(16, 42, 71, 0.06));
  cursor: pointer;
}
.ms-card__dot {
  flex: none;
  width: 6px;
  height: 6px;
  margin-top: 7px;
  border-radius: 50%;
  background: #1d4ed8;
}
.ms-card__main {
  min-width: 0;
}
.ms-card__title {
  margin: 0;
  font-size: 13.5px;
  font-weight: 600;
  line-height: 1.5;
  color: var(--app-text, #1a2030);
}
.ms-card__meta {
  margin: 4px 0 0;
  font-size: 11.5px;
  color: var(--app-text-sub, #5f6b80);
}
:deep(mark.ms-hit) {
  background: #fff2b8;
  color: inherit;
  border-radius: 3px;
  padding: 0 1px;
}
/* 创建卡片入口：放在顶栏右侧，避免右下角悬浮按钮遮挡列表 */
.create-btn,
.upload-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 2px;
  min-width: 66px;
  height: 30px;
  padding: 0 10px;
  border: 1px solid #c9d9f8;
  border-radius: 15px;
  background: #eef4ff;
  color: #1d4ed8;
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
}
/* 2026-11-25：顶栏两个入口并排，「批量」比「创建」弱一档 */
.upload-btn {
  min-width: 52px;
  margin-right: 6px;
  background: #f5f7fb;
  border-color: #dfe5ef;
  color: #5a6b85;
}
.upload-btn:active {
  background: #e9edf6;
}
.create-btn:active {
  background: #dbe8ff;
}
.create-plus {
  font-size: 14px;
  line-height: 1;
}
.tabs {
  display: flex;
  gap: 8px;
  padding: 10px 12px;
  background: #fff;
  border-bottom: 1px solid #f0f2f5;
}
.tab {
  flex: 1;
  text-align: center;
  padding: 8px 0;
  border-radius: 8px;
  font-size: 14px;
  color: #5a6488;
  background: #f0f3f7;
  cursor: pointer;
}
.tab.active {
  background: #1a2b5f;
  color: #fff;
}
/* ===== B-M1：资料类型二级 tab（2026-11-09） ===== */
.type-tabs {
  display: flex;
  gap: 8px;
  padding: 0 12px 10px;
  background: #fff;
  border-bottom: 1px solid #f0f2f5;
}
.type-tab {
  flex: 1;
  text-align: center;
  padding: 6px 0;
  border-radius: 15px;
  font-size: 13px;
  color: #7a8399;
  background: #f0f3f7;
  border: 1px solid #e6eaf2;
  cursor: pointer;
}
.type-tab.active {
  color: #1d4ed8;
  background: #fff;
  border-color: #1d4ed8;
  font-weight: 600;
}
/* 讲义/试卷的纵向专属卡片（带动作按钮，普通列表给不了） */
.type-card {
  background: #fff;
  border: 1px solid #e3e9f5;
  border-radius: 12px;
  padding: 12px;
  margin-bottom: 12px;
}
.type-card h3 {
  margin: 0 0 6px;
  font-size: 14px;
  line-height: 1.45;
  color: #1a2b5f;
}
.type-meta {
  margin: 0 0 4px;
  font-size: 12px;
  color: #6b7688;
  line-height: 1.5;
}
.type-actions {
  display: flex;
  gap: 8px;
  margin-top: 8px;
}
.shelf-btn {
  flex: 1;
  min-height: 32px;
  border-radius: 8px;
  border: 1px solid #c9d9f8;
  background: #fff;
  color: #1d4ed8;
  font-size: 13px;
  padding: 0 8px;
}
.shelf-btn:disabled {
  border-color: #e6eaf2;
  background: #f5f7fa;
  color: #aab3c2;
}
.shelf-btn.primary {
  background: #1d4ed8;
  border-color: #1d4ed8;
  color: #fff;
}
.shelf-btn.primary:disabled {
  background: #f5f7fa;
  border-color: #e6eaf2;
  color: #aab3c2;
}
.shelf-btn.go {
  flex: 0 0 42%;
  background: #10b981;
  border-color: #10b981;
  color: #fff;
}
.shelf-btn.off {
  flex: 0 0 42%;
  background: #f5f7fa;
  border-color: #e6eaf2;
  color: #aab3c2;
}
.shelf-off-note {
  margin: 6px 0 0;
  font-size: 11px;
  color: #0f766e;
  line-height: 1.5;
}
/* 弹层内原件列表 */
.modal-files {
  margin-top: 12px;
  border-top: 1px dashed #e6eaf2;
  padding-top: 10px;
}
.modal-files-title {
  margin: 0 0 6px;
  font-size: 13px;
  color: #4b5768;
}
.modal-file-row {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 4px 0;
  font-size: 13px;
}
.modal-file-name {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: #1a2b5f;
}
.modal-file-row em {
  font-style: normal;
  font-size: 12px;
  color: #8a93a8;
}
.modal-file-row .shelf-btn {
  flex: 0 0 64px;
  min-height: 28px;
  font-size: 12px;
}
.list {
  flex: 1;
  padding: 12px;
}
.card {
  background: #fff;
  border-radius: 12px;
  padding: 16px;
  margin-bottom: 12px;
  box-shadow: 0 2px 8px rgba(26, 54, 95, 0.04);
  cursor: pointer;
}
.m-title {
  font-size: 15px;
  font-weight: 600;
  color: #1a2b5f;
  line-height: 1.5;
  margin-bottom: 8px;
}
/* A 方案：通用技巧标 */
.tag-generic { background: #fff7e6; color: #b45309; }
.m-meta {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  align-items: center;
}
.tag {
  font-size: 12px;
  color: #5a6488;
  background: #f0f3f7;
  padding: 3px 8px;
  border-radius: 6px;
}
.done {
  font-size: 12px;
  color: #10b981;
  font-weight: 600;
}
.progress {
  font-size: 12px;
  color: #f59e0b;
}
.detail {
  margin-top: 12px;
  padding-top: 12px;
  border-top: 1px solid #f0f2f5;
}
.summary {
  font-size: 13px;
  color: #5a6488;
  line-height: 1.6;
  margin: 0 0 10px;
}
.view-btn {
  min-height: 36px;
  padding: 0 16px;
  border: none;
  border-radius: 8px;
  background: linear-gradient(135deg, #1a2b5f, #1e3470);
  color: #fff;
  font-size: 13px;
  cursor: pointer;
}
.empty {
  text-align: center;
  color: #8899aa;
  padding: 40px 0;
}
/* B-M1 空态：大字「无资料」+ 具体说明（区分"整科目没资料"和"该类型没资料"） */
.empty-page {
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  min-height: 46vh;
  padding: 24px 12px;
}
.empty-title {
  font-size: 18px;
  font-weight: 600;
  color: #8a93a8;
  margin-bottom: 8px;
}
.empty-hint {
  font-size: 12px;
  color: #aab3c2;
  line-height: 1.7;
}

/* ===== 资料详情弹层 ===== */
.modal-mask {
  position: fixed;
  inset: 0;
  background: rgba(15, 23, 42, 0.55);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 16px;
  z-index: 1000;
}
.modal {
  background: #fff;
  border-radius: 14px;
  width: 100%;
  max-width: 560px;
  max-height: 82vh;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}
.modal-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 14px 16px;
  border-bottom: 1px solid #eef1f5;
  flex-shrink: 0;
}
.modal-title {
  font-size: 15px;
  font-weight: 600;
  color: #1a2b5f;
  line-height: 1.4;
  padding-right: 8px;
}
.modal-close {
  background: none;
  border: none;
  font-size: 18px;
  color: #8899aa;
  cursor: pointer;
  min-width: 44px;
  min-height: 44px;
  flex-shrink: 0;
}
.modal-body {
  padding: 16px;
  overflow-y: auto;
  -webkit-overflow-scrolling: touch;
  flex: 1;
}
/* D82（2026-11-27）：手机端「我的资料 / 回收站」弹层。
   触摸热区一律撑到 44px（手机端既有约定），删除用红色描边区别于查看。 */
.mine-switch {
  display: flex;
  gap: 8px;
  margin-bottom: 12px;
}
.mine-switch-btn {
  flex: 1;
  min-height: 44px;
  border: 1px solid #d8ddf0;
  background: #fff;
  color: #5a6488;
  border-radius: 8px;
  font-size: 14px;
}
.mine-switch-btn.on {
  background: #4a6cf7;
  border-color: #4a6cf7;
  color: #fff;
  font-weight: 600;
}
.mine-list {
  list-style: none;
  margin: 0;
  padding: 0;
}
.mine-item {
  padding: 12px 0;
  border-bottom: 1px solid #eef1f8;
}
.mine-title {
  font-size: 14px;
  color: #26304d;
  line-height: 1.5;
  margin-bottom: 6px;
  word-break: break-all;
}
.mine-hint {
  font-size: 12px;
  color: #8a92ad;
  line-height: 1.6;
  margin: 4px 0;
}
.mine-ops {
  display: flex;
  gap: 8px;
  margin-top: 8px;
}
.mine-btn {
  min-height: 44px;
  padding: 0 14px;
  border: 1px solid #d8ddf0;
  background: #fff;
  color: #5a6488;
  border-radius: 8px;
  font-size: 13px;
}
.mine-btn--primary {
  background: #4a6cf7;
  border-color: #4a6cf7;
  color: #fff;
}
.mine-btn--danger {
  border-color: #f0b4b4;
  color: #d64545;
}
.detail-video {
  width: 100%;
  max-height: 220px;
  border-radius: 8px;
  margin-bottom: 12px;
  background: #000;
}
.detail-cover {
  width: 100%;
  border-radius: 8px;
  margin-bottom: 12px;
}
.summary {
  font-size: 13px;
  color: #5a6488;
  line-height: 1.7;
  margin: 10px 0;
}
/* P1-M（2026-11-24）：详情弹层「内容 / 原件」页签（与电脑端同款交互） */
.detail-tabs {
  display: flex;
  gap: 8px;
  margin: 12px 0 10px;
}
.detail-tab {
  padding: 6px 16px;
  border: 1px solid #dbe2ee;
  border-radius: 999px;
  background: #f3f6fb;
  color: #5a6488;
  font-size: 13px;
  font-family: inherit;
  cursor: pointer;
}
.detail-tab.is-on {
  border-color: #1a2b5f;
  background: #fff;
  color: #1a2b5f;
  font-weight: 700;
}
.detail-content {
  font-size: 14px;
  line-height: 1.8;
  color: #1a2a3a;
}
.detail-content :deep(img) {
  max-width: 100%;
  height: auto;
  border-radius: 6px;
}
.detail-card-back {
  margin-top: 14px;
  padding: 12px;
  background: #f8f9fc;
  border-radius: 8px;
  font-size: 13px;
  color: #1a2b5f;
  line-height: 1.7;
}
.modal-actions {
  display: flex;
  gap: 10px;
  padding: 12px 16px;
  border-top: 1px solid #eef1f5;
  flex-shrink: 0;
}
.action-btn {
  flex: 1;
  min-height: 44px;
  border: 1px solid #1a2b5f;
  background: #1a2b5f;
  color: #fff;
  border-radius: 8px;
  font-size: 14px;
  cursor: pointer;
}
.action-btn:active {
  opacity: 0.85;
}

/* ===== 卡片栈：后面真卡片 + 顶层卡 3D 翻转 ===== */
.stack-wrap { padding: 14px 16px 4px; }
/* 卡片高度抽成变量：手机 226px 不变，平板（≥700px）按视口放大，避免被拉成「横幅」 */
.stack { position: relative; height: 256px; }
.stack-card {
  position: absolute;
  left: 0;
  right: 0;
  top: 30px;
  height: 226px;
  border-radius: 16px;
  /* 容器必须透明：白色由正/反两面提供，否则翻转时会露出这块白底 */
  background: transparent;
  border: none;
  transition: transform 0.35s ease, box-shadow 0.35s ease, opacity 0.22s ease;
  z-index: 1;
  /* 3D 透视必须挂在「旋转元素的父级」上：card-inner 是 .stack-card 的子元素 */
  perspective: 900px;
  perspective-origin: 50% 45%;
}
/* 后面的卡：不投影、不可点，只作为「翻过去能看到的那张」 */
.stack-card.behind {
  z-index: 1;
  pointer-events: none;
  box-shadow: none;
}
.stack-card.behind .card-face { box-shadow: 0 6px 14px rgba(26, 42, 74, 0.08); }
.stack-card.lv0 { cursor: pointer; box-shadow: 0 10px 24px rgba(26, 42, 74, 0.14); z-index: 10; }
.card-inner {
  position: relative;
  width: 100%;
  height: 100%;
  transform-style: preserve-3d;
  transition: transform 0.5s cubic-bezier(0.35, 0.1, 0.25, 1);
  will-change: transform;
}
.stack.is-flipped .stack-card.lv0 .card-inner { transform: rotateY(180deg); }
.stack.is-flipped .stack-card.lv0 { box-shadow: 0 16px 34px rgba(26, 42, 74, 0.2); }
.card-face {
  position: absolute;
  inset: 0;
  padding: 14px 16px;
  display: flex;
  flex-direction: column;
  backface-visibility: hidden;
  -webkit-backface-visibility: hidden;
  border-radius: 16px;
  overflow: hidden;
  background: #fff;
}
.card-face.back {
  transform: rotateY(180deg) translateZ(1px);
  background: #f7fbff;
}
.card-head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 8px; }
.idx { font-size: 11px; color: #66738a; }
.card-title {
  font-size: calc(17px * var(--sm-font-scale, 1)); font-weight: 700;
  color: #1a2a4a; margin: 0 0 8px; line-height: 1.4;
}
.card-text {
  font-size: calc(13px * var(--sm-font-scale, 1)); line-height: 1.65;
  color: #4a5a75; margin: 0; flex: 1; overflow-y: auto;
  -webkit-overflow-scrolling: touch;
}
.card-foot { margin-top: 8px; }
.hint { font-size: 11px; color: #3b82f6; }
.stack-bar { display: flex; gap: 10px; margin-top: 12px; }
.stack-bar button {
  flex: 1; height: 44px; border-radius: 10px; border: 1px solid #eef1f6;
  background: #fff; color: #5a6b85; font-size: 13px;
}
.stack-bar button.primary { background: #3b82f6; border-color: #3b82f6; color: #fff; font-weight: 600; }
.stack-bar button:disabled { opacity: 0.45; }
.font-row { display: flex; align-items: center; gap: 8px; margin: 10px 0 2px; font-size: 12px; color: #8899aa; }
.font-row button {
  height: 30px; min-width: 44px; border-radius: 8px;
  border: 1px solid #eef1f6; background: #fff; color: #5a6b85;
}
.font-row button.on { border-color: #3b82f6; color: #3b82f6; }

/* ===== 修复：科目三色主题（与电脑端 detail 页一致） ===== */
.theme-xingce { --c1: #1e3a8a; --c2: #3b82f6; --c-soft: #eef4ff; }
.theme-shenlun { --c1: #047857; --c2: #34d399; --c-soft: #ecfdf5; }
.theme-gongzhuan { --c1: #9f1239; --c2: #f43f5e; --c-soft: #fff1f4; }

/* 修复 1：科目栏不再被卡片盖住（B-M1：两级 tab 一起吸顶，所以 sticky 移到 .tabbar） */
.tabbar {
  position: sticky;
  top: 56px;
  z-index: 30;
  background: #fff;
  box-shadow: 0 6px 14px rgba(26, 42, 74, 0.06);
}
.tabs {
  position: static;
  box-shadow: none;
}
.tab.active {
  background: var(--c1);
  border-color: var(--c1);
  color: #fff;
}
.stack-wrap { padding: 18px 16px 6px; }
.stack { z-index: 1; }

/* 修复 2：卡片头部改成科目渐变条，正文区收紧留白
   注意：.stack-card 容器必须保持透明（白色由 .card-face 提供），
   否则翻转时会在原地露出一块白底 —— 这正是之前「白框」的来源。 */
.stack-card { background: transparent; }
.card-face { padding: 0; }
.card-face .card-head {
  margin: 0;
  padding: 12px 16px;
  background: linear-gradient(135deg, var(--c1), var(--c2));
  border-radius: 16px 16px 0 0;
}
.card-face .card-head .tag {
  background: rgba(255, 255, 255, 0.22);
  color: #fff;
  border: none;
}
.card-face .card-head .idx { color: rgba(255, 255, 255, 0.85); }
.card-face .card-title { padding: 12px 16px 0; }
.card-face .card-text { padding: 6px 16px 0; }
.card-face .card-foot { padding: 6px 16px 12px; margin-top: 0; }
.card-face.back { background: var(--c-soft); }
.card-face.back .card-head {
  background: linear-gradient(135deg, var(--c1), var(--c2));
}

/* 卡片底部：翻转提示 + 「查看配图 / 查看详情」入口（不再去下面列表里找） */
.card-face .card-foot {
  display: flex;
  align-items: center;
  gap: 8px;
}
.card-face .card-foot .hint { flex: 1 1 auto; min-width: 0; }
.card-act {
  flex: none;
  height: 28px;
  padding: 0 12px;
  border: 1px solid rgba(255, 255, 255, 0.7);
  border-radius: 14px;
  background: var(--c1);
  color: #fff;
  font-size: 12px;
  font-weight: 600;
  line-height: 1;
  cursor: pointer;
}
.card-act:active { opacity: 0.82; }
.card-face.back .card-act {
  border-color: transparent;
  background: var(--c1);
}

/* 翻页动效：两个方向都朝右
   · 下一页：当前卡向右飞走（translateX +118%），换过来的新卡轻轻落定
   · 上一页：上一张从右侧飞回来（translateX 60% → 0）盖住当前卡 */
.stack-card.lv0 { transition: transform 0.22s ease, opacity 0.22s ease; }
.stack.is-leaving .stack-card.lv0 {
  transform: translateX(118%) rotate(7deg);
  opacity: 0;
}
.stack.is-entering .stack-card.lv0 {
  animation: sm-enter 0.24s ease-out both;
}
@keyframes sm-enter {
  from { transform: scale(0.97); opacity: 0.55; }
  to { transform: scale(1); opacity: 1; }
}
.stack.is-entering-prev .stack-card.lv0 {
  animation: sm-enter-right 0.28s cubic-bezier(0.25, 0.9, 0.3, 1) both;
}
@keyframes sm-enter-right {
  from { transform: translateX(62%) rotate(-5deg); opacity: 0.25; }
  to { transform: translateX(0) rotate(0); opacity: 1; }
}
/* 平板（≥700px）：同一份页面，只放大卡片与触控目标
   · 卡片高度按 40vw 放大并封顶 330px，宽度限制在 640px 容器内 → 宽高比从 3.25/4.39 回到 ~1.9
   · 交互元素统一 ≥44px，符合触屏最小可点区
   · 不改模板、不复制页面（守 R12） */

@media (prefers-reduced-motion: reduce) {
  .stack.is-leaving .stack-card.lv0,
  .stack.is-entering .stack-card.lv0,
  .stack.is-entering-prev .stack-card.lv0 { animation: none; transform: none; opacity: 1; }
}
.m-actions { padding: 0 12px 10px; }
.m-actions .view-btn { width: 100%; }

/* ───────── ③ 学生端（手机）= 方案乙（只统一骨架，2026-11-25）─────────
   科目色 / 状态色不动，只统一字体、中性色、圆角、阴影 */
.page { background: var(--app-bg); font-family: var(--app-font); color: var(--app-text); }
.topbar { border-bottom-color: var(--app-line); }
.title, .back-btn { font-family: var(--app-font); }
.card, .stack-card, .card-face { border-radius: var(--app-r-card); }
.card { border-color: var(--app-line); box-shadow: var(--app-shadow-card); }
.tab, .type-tab, .shelf-btn { border-radius: var(--app-r-ctl); }
</style>

