<template>
  <div class="mp" :style="{ '--c': theme.color }">
    <!-- 2026-11-12 用户反馈：进资料页后只能用浏览器返回 → 三科页面统一给一个「返回首页」。
         跳 `/page/home_page`（与顶部导航「首页」同一个地址），这样导航栏高亮也能落在"首页"上。 -->
    <div class="mp-crumb">
      <button class="mp-back" type="button" @click="go('/page/home_page')">← 返回首页</button>
    </div>

    <!-- 头部：三科切换 + 进度 -->
    <header class="mp-head">
      <div class="mp-title">
        <h1>{{ theme.label }} · 备考资料</h1>
        <p class="mp-sub">讲义看原件，试卷给原卷；能不能在线考，看它有没有投到「考试」页。</p>
        <!-- P2（2026-11-22）：学生端补上传入口（后端 /my/upload 早已为学生准备：待审 + 配额） -->
        <div class="mp-upload-row">
          <!-- 2026-11-25（用户要求）：学生端上传与管理端**同款两个入口**，只进自己的资料库 -->
          <button class="mp-upload" type="button" @click="batchOpen = true">＋ 上传资料</button>
          <!-- 需求1（2026-11-26）：恢复"逐张创建卡片"独立入口（Excel 批量之外的单张路径，支持配图） -->
          <button class="mp-upload mp-upload--ghost" type="button" @click="createCardOpen = true">＋ 创建卡片</button>
          <button class="mp-upload mp-upload--ghost" type="button" @click="cardImportOpen = true">批量导入卡片</button>
          <!-- D79（2026-11-27）：两个"建卷"入口收敛成一个 —— 工具条不再放「解析试卷建卷」，
               它降级为「＋ 上传资料」弹窗底部的次要链接（三步弹窗能力一个都没删）。 -->
          <!-- 需求3：回收站（删除的资料保留 7 天） -->
          <button class="mp-upload mp-upload--ghost" type="button" @click="openRecycle">回收站</button>
          <!-- T64：考试情况入口（学生看板） -->
          <button class="mp-upload mp-upload--ghost" type="button" @click="go('/student/exam-report')">考试情况</button>
          <MaterialFormatHelp
            label="上传格式说明"
            title="上传资料 / 导入卡片说明"
            subtitle="与管理端同一套格式要求；区别是：这里上传/导入的资料只进你自己的资料库"
            only=""
            audience="student"
          />
        </div>
        <!-- 2026-11-28 用户要求：上传提醒 —— 优先 Word（.docx）秒出，扫描版 PDF 要逐页 OCR -->
        <p class="mp-format-tip">
          💡 建议用 <b>Word（.docx）</b> 上传：文本直接读，几秒出结果；
          PDF 如果是<b>扫描件</b>要逐页 OCR，20 页大约 1–2 分钟（越清晰越快）。
        </p>
      </div>
      <nav class="mp-tabs">
        <button
          v-for="s in SUBJECTS"
          :key="s.key"
          :class="['mp-tab', { on: s.key === subject }]"
          @click="switchSubject(s.key)"
        >
          {{ s.label }}
        </button>
      </nav>
      <!-- 2026-11-25（检索方案 B）：电脑端小检索框，命中后就地过滤 + 高亮 + 计数 -->
      <div class="mp-search">
        <span v-if="keyword.trim()" class="mp-search__count">
          命中 {{ searchTotal }} 条
          <em v-if="searchTotal" class="mp-search__rank">· 相关度排序</em>
        </span>
        <div class="mp-search__wrap">
          <label class="mp-search__box">
            <span class="mp-search__icon" aria-hidden="true">⌕</span>
            <input
              ref="searchInput"
              v-model="keyword"
              type="search"
              class="mp-search__input"
              placeholder="搜标题 / 卡片 / 分类 / 正文，回车确认"
              aria-label="检索资料"
              @focus="onSearchFocus"
              @blur="onSearchBlur"
              @keydown.enter.prevent="runSearchNow"
              @keydown.esc="clearSearch"
            />
            <button
              v-if="keyword"
              type="button"
              class="mp-search__clear"
              aria-label="清空检索"
              @click="clearSearch"
            >
              ✕
            </button>
          </label>
          <!-- 2026-11-25（D21）：电脑端也有"最近搜索"，聚焦且为空时下拉 -->
          <div v-if="searchFocused && !keyword.trim() && recent.length" class="mp-recent">
            <div class="mp-recent__head">
              <span>最近搜索</span>
              <button type="button" class="mp-recent__clear" @mousedown.prevent="onClearRecent">清空</button>
            </div>
            <button
              v-for="w in recent"
              :key="w"
              type="button"
              class="mp-recent__chip"
              @mousedown.prevent="pickRecent(w)"
            >
              {{ w }}
            </button>
          </div>
        </div>
      </div>
      <div v-if="summary" class="mp-progress">
        <span>进度 {{ summary.studied }} / {{ summary.total }}</span>
        <div class="mp-bar"><i :style="{ width: summary.percentage + '%' }" /></div>
      </div>
    </header>

    <!-- 骨架 -->
    <div v-if="loading" class="mp-skeleton">
      <div v-for="i in 3" :key="i" class="mp-skeleton-row" />
    </div>

    <!-- 检索态：没有命中时的空态（比"该科暂无资料"更具体；也避免与下面的空态叠加渲染两个） -->
    <div v-else-if="keyword.trim() && searchTotal === 0" class="mp-empty mp-empty--search">
      <div class="mp-empty-icon">🔍</div>
      <p>没有找到「{{ keyword.trim() }}」相关内容</p>
      <p class="mp-empty-hint">试试更短的词，或换一个科目</p>
    </div>

    <!-- 空 -->
    <div v-else-if="pageEmpty" class="mp-empty">
      <div class="mp-empty-icon">📚</div>
      <p>{{ theme.label }}的备考资料正在加紧制作中，敬请期待…</p>
      <div class="mp-empty-btns">
        <button @click="go('/page/home_page')">返回首页</button>
        <button class="ghost" @click="switchSubject('xingce')">去看行测</button>
      </div>
    </div>

    <!-- 六个分区 -->
    <template v-else>
      <!-- 2026-11-25（专属资料库）：我的私有资料 + 老师发布给我的，排在最前 -->
      <section v-if="mineItems.length" class="mp-section mp-private">
        <div class="mp-sec-head">
          <h2><span class="mp-sec-icon">🔒</span>我的专属资料<span class="mp-private__badge">仅自己可见</span></h2>
          <div class="mp-sec-tools">
            <span class="mp-hint">共 {{ mineItems.length }} 份 · 别的账号看不到</span>
          </div>
        </div>
        <div class="mp-grid">
          <article v-for="it in mineItems" :key="`mine-${it.id}`" class="mp-card mp-card--doc">
            <div class="mp-card-top">
              <span class="mp-tag">{{ typeLabel(it.type) }}</span>
              <span class="mp-tag mp-private__tag">私有</span>
              <span
                v-if="examBadge(it)"
                class="mp-exam-tag"
                :class="`mp-exam-tag--${examBadge(it)!.tone}`"
                :title="examBadge(it)!.title"
              >{{ examBadge(it)!.text }}</span>
            </div>
            <h3 :title="it.title">{{ it.title }}</h3>
            <p class="mp-card-meta">
              {{ it.has_files ? `共 ${it.file_count} 份原件` : '暂无原件' }}
            </p>
            <div class="mp-ops">
              <button class="mp-upload" type="button" @click="openAny(it)">打开</button>
              <!-- 需求2（2026-11-26）：学生自建的考试试卷要有真的"进入考试"入口 -->
              <!-- 2026-11-28（软门槛 B）：卷没就绪（尤其"待补答案"）时置灰，避免点进去才 400 -->
              <button
                v-if="it.type === 'paper' && it.paper && it.paper.exam_paper_id"
                class="mp-upload mp-upload--ghost"
                type="button"
                :disabled="!isExamReady(it)"
                :title="isExamReady(it) ? '' : examBlockedReason(it)"
                @click="enterMyExam(it)"
              >进入考试</button>
              <button class="mp-upload mp-upload--ghost" type="button" @click="openAdminPreview(it)">
                预览
              </button>
              <!-- 需求4：考试试卷可重传答案；待补答案时按钮改成「补答案 ⚠」并打开三步抽屉 -->
              <button
                v-if="it.type === 'paper' && it.paper && it.paper.exam_paper_id"
                class="mp-upload mp-upload--ghost"
                :class="{ 'mp-upload--warn': isPendingAnswers(it) }"
                type="button"
                @click="openAnswerDrawer(it)"
              >{{ isPendingAnswers(it) ? '补答案 ⚠' : '改答案' }}</button>
              <!-- 需求3：删除进回收站 -->
              <button
                class="mp-upload mp-upload--ghost mp-upload--danger"
                type="button"
                @click="removeMine(it)"
              >删除</button>
            </div>
          </article>
        </div>
      </section>

      <section v-if="sharedItems.length" class="mp-section mp-shared">
        <div class="mp-sec-head">
          <h2><span class="mp-sec-icon">🎁</span>老师分享给我的</h2>
          <div class="mp-sec-tools"><span class="mp-hint">共 {{ sharedItems.length }} 份</span></div>
        </div>
        <div class="mp-grid">
          <article v-for="it in sharedItems" :key="`shared-${it.id}`" class="mp-card mp-card--doc">
            <div class="mp-card-top"><span class="mp-tag">{{ typeLabel(it.type) }}</span></div>
            <h3 :title="it.title">{{ it.title }}</h3>
            <p class="mp-card-meta">{{ it.has_files ? `共 ${it.file_count} 份原件` : '暂无原件' }}</p>
            <div class="mp-ops">
              <button class="mp-upload" type="button" @click="openAny(it)">打开</button>
              <button class="mp-upload mp-upload--ghost" type="button" @click="openAdminPreview(it)">
                预览
              </button>
              <button
                v-if="it.exam_paper_id && it.exam_open"
                class="mp-upload mp-upload--ghost"
                type="button"
                @click="enterExam(it)"
              >{{ examLabel(it) }}</button>
            </div>
          </article>
        </div>
      </section>

      <section v-for="sec in sections" :key="sec.key" class="mp-section" v-show="itemsOf(sec.key).length">
        <div class="mp-sec-head">
          <h2><span class="mp-sec-icon">{{ sec.icon }}</span>{{ sec.title }}</h2>
          <div class="mp-sec-tools">
            <span v-if="sec.key === 'lecture'" class="mp-hint">原件可下载 · 有正文时可在线阅读</span>
            <span v-else-if="sec.key === 'paper'" class="mp-hint">只放原卷；能不能在线考看投放位</span>
            <button
              v-if="itemsOf(sec.key).length > COLLAPSED"
              class="mp-more"
              @click="toggleFold(sec.key)"
            >
              {{ folded[sec.key] ? `展开全部 ${itemsOf(sec.key).length} 条` : '收起' }}
            </button>
          </div>
        </div>

        <!-- 视频：两列卡 -->
        <div v-if="sec.kind === 'video'" class="mp-grid mp-grid--video">
          <article v-for="it in visible(sec.key)" :key="it.id" class="mp-card" @click="openVideo(it)">
            <div class="mp-card-cover">🎬</div>
            <h3>{{ it.title }}</h3>
            <p class="mp-card-meta">{{ fmtDuration(it.duration) }} · 难度 {{ '⭐'.repeat(it.difficulty || 1) }}</p>
          </article>
        </div>

        <!-- 文章 / 讲义 / 试卷：三列卡 -->
        <div v-else-if="sec.kind !== 'card'" class="mp-grid">
          <article
            v-for="it in visible(sec.key)"
            :key="it.id"
            :class="['mp-card', 'mp-card--doc', `mp-card--${sec.kind}`]"
          >
            <div class="mp-card-top">
              <span v-if="it.category" class="mp-tag">{{ it.category }}</span>
              <span v-if="it.type === 'paper' && it.paper?.book_kind_label" class="mp-tag mp-tag--kind">
                {{ it.paper.book_kind_label }}
              </span>
            </div>
            <h3 :title="it.title" v-html="hl(it.title)" />
            <!-- 检索态：把命中的摘要/正文片段也带出来，避免"标题没命中却出现了"看起来莫名其妙 -->
            <p v-if="keyword.trim() && it.summary" class="mp-card-hit" v-html="hl(it.summary)" />

            <!-- 试卷元数据行 -->
            <p v-if="it.type === 'paper'" class="mp-card-meta mp-meta-line">
              {{ paperMetaLine(it) }}
            </p>
            <!-- 讲义摘要 + 字数 -->
            <template v-else>
              <p class="mp-card-meta">{{ it.summary || '—' }}</p>
              <p v-if="it.type === 'lecture' && lectureMetaLine(it)" class="mp-card-meta mp-meta-line">
                {{ lectureMetaLine(it) }}
              </p>
            </template>

            <p class="mp-file-line">
              <span v-if="it.has_files">共 {{ it.file_count }} 份原件</span>
              <span v-else class="mp-no-file">暂无原件</span>
            </p>

            <div class="mp-actions">
              <!-- 讲义：在线阅读（正文存在时）+ 下载原件 -->
              <template v-if="it.type === 'lecture'">
                <button class="mp-btn mp-btn--primary" :disabled="!it.has_files && !it.read_time" @click="openAny(it)">
                  在线阅读
                </button>
                <button class="mp-btn" :disabled="!it.has_files" @click="download(it)">下载原件</button>
              </template>
              <!-- 试卷：下载原卷 + 在线阅读 + 去考试
                   P1-A（2026-11-24）：以前试卷只有「下载原卷」，学生看不到卷面内容；
                   补「在线阅读」入口，进阅读器后直接渲染 PDF 页图（系统内查看，不走浏览器阅读器）。 -->
              <template v-else-if="it.type === 'paper'">
                <button class="mp-btn mp-btn--primary" :disabled="!it.has_files" @click="download(it)">
                  下载原卷
                </button>
                <button
                  class="mp-btn"
                  :disabled="!it.has_files && !it.read_time"
                  title="在线查看卷面（系统内渲染，可上下翻页）"
                  @click="openAny(it)"
                >
                  在线阅读
                </button>
                <button
                  :class="['mp-btn', canExam(it) ? 'mp-btn--go' : 'mp-btn--off']"
                  :disabled="!canExam(it)"
                  :title="canExam(it) ? '去考试页开始作答' : examHint(it)"
                  @click="goExam(it)"
                >
                  {{ canExam(it) ? '去考试' : '暂不可考' }}
                </button>
              </template>
              <!-- 文章 -->
              <template v-else>
                <button class="mp-btn mp-btn--primary" @click="openAny(it)">阅读全文</button>
              </template>
            </div>

            <p v-if="it.type === 'paper' && !canExam(it)" class="mp-off-note">{{ examHint(it) }}</p>
          </article>
        </div>

        <!-- 卡片：3D 翻转 -->
        <div v-else class="mp-cards">
          <!-- L2 修正（用户反馈）：点卡片**进入翻卡详情页** `/materials/detail?subject&id=`，
               与改造前一致（旧页 click 捕获后 push 的就是这个地址）。
               不要只做就地翻转——用户明确的"点卡片进翻卡页"入口会消失。 -->
          <div
            v-for="it in visible(sec.key)"
            :key="it.id"
            class="mp-flip"
            role="button"
            tabindex="0"
            @click="openCardDetail(it)"
            @keydown.enter="openCardDetail(it)"
          >
            <div class="mp-flip-inner">
              <div class="mp-flip-face front">
                <span class="mp-tag">{{ it.category || '知识点' }}</span>
                <p>{{ it.card_front || it.title }}</p>
                <i>进入翻卡学习 ›</i>
              </div>
            </div>
          </div>
        </div>
      </section>
    </template>

    <!-- 阅读器（文章 / 讲义）
         为什么用自绘弹层而不是 <el-dialog>：本项目的 Element Plus 只按需 import
         （main.ts 里没有 app.use(ElementPlus)），`el-dialog` 会退化成未知元素、
         把插槽内容直接摊在页面底部（实测无头截图可见）。自绘一层 mask 最稳，
         也和手写管理端页的抽屉风格一致。 -->
    <Teleport to="body">
      <div v-if="reader.open" class="mp-mask" @click.self="reader.open = false">
        <section class="mp-modal" role="dialog" aria-modal="true">
          <header class="mp-modal-head">
            <h3>{{ reader.title || '阅读' }}</h3>
            <button class="mp-modal-x" aria-label="关闭" @click="reader.open = false">×</button>
          </header>
          <div class="mp-modal-body">
            <div v-if="reader.loading" class="mp-reader-loading">加载中…</div>
            <template v-else>
              <div v-if="reader.meta" class="mp-reader-meta">{{ reader.meta }}</div>
              <!-- P1-A（2026-11-24）：正文有就给「内容」，原件有就给「原件」；
                   正文为空时**直接落到原件**——以前这里只有一句"只有原件、请下载"，
                   学生端等于看不了内容。 -->
              <div v-if="readerHasBody" class="mp-reader-tabs">
                <button
                  v-if="reader.html"
                  type="button"
                  class="mp-reader-tab"
                  :class="{ 'is-on': readerTab === 'content' }"
                  @click="readerTab = 'content'"
                >
                  内容
                </button>
                <button
                  v-if="reader.files.length"
                  type="button"
                  class="mp-reader-tab"
                  :class="{ 'is-on': readerTab === 'orig' }"
                  @click="readerTab = 'orig'"
                >
                  原件（{{ reader.files.length }}）
                </button>
              </div>

              <div
                v-if="readerTab === 'content' && reader.html"
                class="mp-article"
                v-html="sanitizeHtml(reader.html)"
              />
              <MaterialDocViewer
                v-else-if="reader.files.length"
                :files="reader.files"
                :doc="reader.doc"
              />
              <div v-else class="mp-reader-empty">这份资料暂时没有可读内容。</div>

              <div v-if="reader.files.length" class="mp-reader-files">
                <p class="mp-reader-files-title">原件（{{ reader.files.length }}）</p>
                <ul>
                  <li v-for="f in reader.files" :key="f.file_id">
                    <span>{{ f.file_name }}</span>
                    <em>{{ f.size_label }}</em>
                    <button class="mp-btn mp-btn--mini" @click="readerTab = 'orig'">预览</button>
                    <button class="mp-btn mp-btn--mini" @click="downloadFile(f)">下载</button>
                  </li>
                </ul>
              </div>
            </template>
          </div>
          <footer class="mp-modal-foot">
            <button class="mp-btn" @click="reader.open = false">关闭</button>
            <button
              v-if="reader.materialId"
              class="mp-btn mp-btn--primary"
              :disabled="reader.marked"
              @click="markStudied()"
            >
              {{ reader.marked ? '已标记学完' : '标记已学完' }}
            </button>
          </footer>
        </section>
      </div>
    </Teleport>

    <!-- 视频播放 -->
    <Teleport to="body">
      <div v-if="video.open" class="mp-mask" @click.self="video.open = false">
        <section class="mp-modal mp-modal--wide" role="dialog" aria-modal="true">
          <header class="mp-modal-head">
            <h3>{{ video.title || '视频学习' }}</h3>
            <button class="mp-modal-x" aria-label="关闭" @click="video.open = false">×</button>
          </header>
          <div class="mp-modal-body">
            <video
              v-if="video.url"
              controls
              autoplay
              playsinline
              style="width:100%;border-radius:8px;background:#000;max-height:60vh"
              :src="video.url"
            />
            <p v-else class="mp-reader-empty">该视频暂时无法播放。</p>
          </div>
        </section>
      </div>
    </Teleport>

    <!-- 2026-11-25（用户需求）：与管理端同款预览抽屉（正文 / 原件 / 附件） -->
    <MaterialPreviewDrawer
      :open="previewOpen"
      :preview="previewData"
      :loading="previewLoading"
      @close="previewOpen = false"
    />

    <!-- 2026-11-28（软门槛 B）：补答案抽屉（上传 / 手动补一题 / 校验结果） -->
    <MyAnswerDrawer
      v-model:open="answerDrawer.open"
      :material-id="answerDrawer.mid"
      :paper-id="answerDrawer.pid"
      :title="answerDrawer.title"
      :pending-count="answerDrawer.pending"
      :hint="answerDrawer.hint"
      @done="onAnswerDrawerDone"
    />

    <!-- 2026-11-25（用户要求）：学生端只保留「上传资料」「批量导入卡片」两个入口 -->
    <input ref="answerInput" type="file" accept=".docx,.pdf" hidden @change="onAnswerPicked" />
    <CardCreateForm
      :open="createCardOpen"
      :subject="subject"
      @close="createCardOpen = false"
      @saved="onCardCreated"
    />
    <!-- 需求3：回收站（7 天自动清理） -->
    <Teleport to="body">
      <div v-if="recycleOpen" class="rc-mask" @click.self="recycleOpen = false">
        <section class="rc">
          <header class="rc-hd">
            <div>
              <b>回收站</b>
              <span class="rc-sub">删除的资料保留 {{ recycleKeepDays }} 天，到期自动清理</span>
            </div>
            <button class="rc-x" type="button" @click="recycleOpen = false">✕</button>
          </header>
          <div class="rc-bd">
            <p v-if="recycleLoading" class="rc-state">加载中…</p>
            <p v-else-if="!recycleItems.length" class="rc-state">回收站是空的</p>
            <ul v-else class="rc-list">
              <li v-for="it in recycleItems" :key="it.id" class="rc-item">
                <div class="rc-item__main">
                  <b :title="it.title">{{ it.title }}</b>
                  <span class="rc-item__meta">
                    <template v-if="it.legacy">历史资料 · 不参与自动清理</template>
                    <template v-else>{{ fmtDeleted(it.deleted_at) }} 删除 · 还剩 {{ it.days_left }} 天</template>
                  </span>
                </div>
                <button class="rc-btn" type="button" @click="restoreMine(it)">恢复</button>
              </li>
            </ul>
          </div>
          <footer class="rc-ft">
            <button class="rc-btn rc-btn--primary" type="button" @click="recycleOpen = false">返回</button>
          </footer>
        </section>
      </div>
    </Teleport>

    <PaperParseDialog
      :open="parseOpen"
      :subject="subject"
      @close="parseOpen = false"
      @done="onPaperBuilt"
    />
    <PrivateBatchUpload
      :open="batchOpen"
      :subject="subject"
      @close="batchOpen = false"
      @done="onPrivateUploaded"
      @open-parse="startParseFromUpload"
    />
    <MyCardImportDialog
      :open="cardImportOpen"
      :subject="subject"
      @close="cardImportOpen = false"
      @done="onPrivateUploaded"
    />
  </div>
</template>

<script setup lang="ts">
/**
 * 学生端「备考资料」新页（L2，2026-11-08）。
 *
 * 为什么新写这一页而不是改 `.vtj/vue/materials_*.vue`：
 *   R3 禁止 AI 改 `.vtj` 页的 `<template>`，且实测 `.vtj/files/materials_*.json`
 *   的 DSL 与 `.vtj/vue` 里的真实模板并不同步，改模板会被设计器回存覆盖。
 *   因此本页是普通 Vue 组件，三条既有路由指向它（**不新增路由**，L6/L7 105 不变），
 *   旧 `.vtj` 页保留在仓库里 —— 回滚只需把路由改回去。
 *
 * 分区：视频×2 / 备考指南（文章）/ 讲义 / 试卷资料 / 知识卡片。
 * 后两类是本批新增，数据依赖 L1 的 `placement / has_files / file_count / paper / files / doc_meta`。
 */
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import { ElMessage, ElMessageBox } from 'element-plus';
import {
  downloadMaterialFile,
  fetchLibraryDetail,
  fetchLibraryList,
  fetchLibraryProgressSummary,
  reportLibraryProgress,
  type LibraryMaterial,
  type LibraryMaterialDetail,
  type LibraryMaterialType,
  type LibrarySubject,
  type MaterialFileItem,
  type MaterialPreview
} from '@/modules/library/api';
import MaterialFormatHelp from '@/components/materials/MaterialFormatHelp.vue';
import PrivateBatchUpload from '@/components/materials/PrivateBatchUpload.vue';
import PaperParseDialog from '@/components/materials/PaperParseDialog.vue';
import CardCreateForm from '@/components/materials/CardCreateForm.vue';
import MaterialPreviewDrawer from '@/components/admin/MaterialPreviewDrawer.vue';
import MyCardImportDialog from '@/components/materials/MyCardImportDialog.vue';
import MaterialDocViewer from '@/components/materials/MaterialDocViewer.vue';
// 2026-11-28（软门槛 B）：补答案抽屉（三步式：上传 → 手动补一行 → 校验结果）
import MyAnswerDrawer from '@/components/materials/MyAnswerDrawer.vue';
import { sanitizeHtml } from '@/utils/questionRender';
import { highlightHtml, splitKeywords } from '@/utils/materialSearch';
import { clearRecentSearches, loadRecentSearches, pushRecentSearch } from '@/utils/recentSearch';
import {
  COLLAPSED,
  canExam,
  examHint,
  fmtDuration,
  lectureMetaLine,
  paperMetaLine,
  visibleItems
} from '@/utils/materialShelf';

const SUBJECTS: Array<{ key: LibrarySubject; label: string; color: string }> = [
  { key: 'xingce', label: '行测', color: '#3B82F6' },
  { key: 'shenlun', label: '申论', color: '#10B981' },
  { key: 'gongzhuan', label: '公专', color: '#F59E0B' }
];

type SectionKind = 'video' | 'article' | 'lecture' | 'paper' | 'card';
const SECTIONS: Array<{ key: LibraryMaterialType; kind: SectionKind; title: string; icon: string }> = [
  { key: 'video_intro', kind: 'video', title: '入门讲解视频', icon: '🎬' },
  { key: 'video_advanced', kind: 'video', title: '深度拓展视频', icon: '🎯' },
  { key: 'article', kind: 'article', title: '备考指南', icon: '📋' },
  { key: 'lecture', kind: 'lecture', title: '讲义', icon: '📘' },
  { key: 'paper', kind: 'paper', title: '试卷资料', icon: '📄' },
  { key: 'card', kind: 'card', title: '知识卡片', icon: '🃏' }
];

const route = useRoute();
const router = useRouter();

const subject = computed<LibrarySubject>(() => {
  const m = /\/materials\/(xingce|shenlun|gongzhuan)/.exec(route.path);
  const v = (m?.[1] || (route.query.subject as string) || 'xingce') as LibrarySubject;
  return SUBJECTS.some((s) => s.key === v) ? v : 'xingce';
});
const theme = computed(() => SUBJECTS.find((s) => s.key === subject.value) || SUBJECTS[0]);

const sections = SECTIONS;
const loading = ref(true);
const data = reactive<Record<string, LibraryMaterial[]>>({});
const folded = reactive<Record<string, boolean>>({
  video_intro: true,
  video_advanced: true,
  article: false,
  lecture: false,
  paper: false,
  card: false
});
/** 点卡片 → 进翻卡详情页（与改造前一致：旧页 click 捕获后 push 的就是这个地址） */
/** 私有/分享区的统一入口：卡片走详情弹窗（卡片没有正文/原件可读），文档走阅读器 */
function openAny(it: LibraryMaterial): void {
  if (it?.type === 'card') {
    openCardDetail(it);
    return;
  }
  void openReader(it);
}

/** 需求2：进自己的私有考试卷（有 exam_paper_id 才显示按钮） */
function enterMyExam(it: LibraryMaterial): void {
  const pid = (it.paper as { exam_paper_id?: number | null } | null | undefined)?.exam_paper_id;
  if (!pid) return;
  void router.push(`/paper-answer?paper_id=${pid}`);
}

/** D36：分享给我的试卷若已建卷且在时间窗内 → 直接进考试（paper-answer 复用考试页） */
function enterExam(it: LibraryMaterial): void {
  if (!it.exam_paper_id) return;
  void router.push(`/paper-answer?paper_id=${it.exam_paper_id}`);
}

function examLabel(it: LibraryMaterial): string {
  const now = Date.now();
  const start = it.exam_open_at ? new Date(it.exam_open_at).getTime() : null;
  const end = it.exam_close_at ? new Date(it.exam_close_at).getTime() : null;
  if (start && now < start) return '未到开考时间';
  if (end && now > end) return '考试已结束';
  return '进入考试';
}

/** 2026-11-25（用户需求）：学生上传的资料也要能预览 → 直接复用管理员端 MaterialPreviewDrawer */
const previewOpen = ref(false);
const previewLoading = ref(false);
const previewData = ref<MaterialPreview | null>(null);

async function openAdminPreview(it: LibraryMaterial): Promise<void> {
  previewOpen.value = true;
  previewLoading.value = true;
  previewData.value = null;
  try {
    const d = await fetchLibraryDetail(it.id);
    // 卡片类资料的详情接口只回 card_front/card_back，card 可能为 null →
    // 这里补成抽屉认识的形状，否则预览会落到「该类型暂无预览内容」。
    const anyD = d as unknown as { card?: MaterialPreview['card']; card_front?: string | null; card_back?: string | null };
    const preview = { ...(d as unknown as MaterialPreview) };
    if (!preview.card && (anyD.card_front || anyD.card_back)) {
      preview.card = { front: anyD.card_front ?? null, back: anyD.card_back ?? null, images: [] };
    }
    previewData.value = preview;
  } catch (e) {
    console.warn('[Materials] 预览加载失败', e);
    ElMessage.error('预览加载失败，请稍后再试');
    previewOpen.value = false;
  } finally {
    previewLoading.value = false;
  }
}

function openCardDetail(it: LibraryMaterial) {
  if (!it?.id) return;
  router.push(`/materials/detail?subject=${subject.value}&id=${it.id}`);
}
const summary = ref<{ studied: number; total: number; percentage: number } | null>(null);

const pageEmpty = computed(() => SECTIONS.every((s) => !(data[s.key] || []).length));

function itemsOf(key: string): LibraryMaterial[] {
  return data[key] || [];
}
function visible(key: string): LibraryMaterial[] {
  return visibleItems(itemsOf(key), Boolean(folded[key]));
}
function toggleFold(key: string) {
  folded[key] = !folded[key];
}

/** 单张建卡弹窗（2026-11-25）：与建卡页 Tab① 共用 CardCreateForm */
/* ---------------- 专属资料库（2026-11-25） ---------------- */
const batchOpen = ref(false);
/* T72'：解析试卷建卷 */
const parseOpen = ref(false);
/* 需求1：逐张创建卡片（单张 + 配图） */
const createCardOpen = ref(false);
/* 需求3/4：回收站 + 改答案 */
const recycleOpen = ref(false);
const recycleLoading = ref(false);
const recycleKeepDays = ref(7);
const recycleItems = ref<Array<{ id: number; title: string; deleted_at: string; days_left: number; legacy?: boolean }>>([]);
const answerInput = ref<HTMLInputElement | null>(null);
const answeringId = ref<number | null>(null);
const cardImportOpen = ref(false);
const mineItems = ref<LibraryMaterial[]>([]);
const sharedItems = ref<LibraryMaterial[]>([]);

function typeLabel(t: string): string {
  return ({ article: '文章', lecture: '讲义', paper: '试卷', card: '卡片', video_intro: '视频', video_advanced: '视频' } as Record<string, string>)[t] || '资料';
}

/** 我的私有 + 老师分享：单独两个请求，失败不影响公共分区 */
async function loadMineAndShared(): Promise<void> {
  const s = subject.value;
  try {
    const [mine, shared] = await Promise.all([
      fetchLibraryList({ subject: s, scope: 'mine', pageSize: 50 }),
      fetchLibraryList({ subject: s, scope: 'shared', pageSize: 50 })
    ]);
    mineItems.value = mine.items || [];
    sharedItems.value = shared.items || [];
  } catch (e) {
    console.warn('[Materials] 专属/分享加载失败', e);
  }
}

/* ---------------- 需求3：删除 / 回收站 ---------------- */
async function removeMine(it: LibraryMaterial): Promise<void> {
  try {
    const res = await fetch(`/api/materials/my/${it.id}`, { method: 'DELETE', headers: authHeaders() });
    const data = await res.json();
    if (!res.ok) throw new Error(data?.detail || `删除失败（${res.status}）`);
    ElMessage.success(data?.note || '已移入回收站（7 天后自动清理）');
    await loadMineAndShared();
    await loadAll();
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '删除失败');
  }
}

function fmtDeleted(v?: string | null): string {
  // 后端给的是带 +08:00 的 ISO；回收站里显示成「11-26 16:12」即可
  if (!v) return '较早';
  const d = new Date(v);
  if (Number.isNaN(d.getTime())) return String(v);
  const p = (n: number) => String(n).padStart(2, '0');
  return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

async function openRecycle(): Promise<void> {
  recycleOpen.value = true;
  recycleLoading.value = true;
  try {
    const res = await fetch('/api/materials/my/recycle', { headers: authHeaders() });
    const data = await res.json();
    recycleKeepDays.value = data?.keep_days ?? 7;
    recycleItems.value = data?.items || [];
  } catch {
    recycleItems.value = [];
  } finally {
    recycleLoading.value = false;
  }
}

async function restoreMine(it: { id: number; title: string }): Promise<void> {
  try {
    const res = await fetch(`/api/materials/my/${it.id}/restore`, { method: 'POST', headers: authHeaders() });
    if (!res.ok) throw new Error('恢复失败');
    ElMessage.success('已恢复');
    recycleItems.value = recycleItems.value.filter((x) => x.id !== it.id);
    await loadMineAndShared();
    await loadAll();
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '恢复失败');
  }
}

/* ---------------- 需求4：改答案（重传答案文件） ---------------- */
function authHeaders(): Record<string, string> {
  try {
    const st = JSON.parse(localStorage.getItem('__VTJ_AUTH_STATE__') || 'null');
    return st?.token ? { Authorization: `Bearer ${st.token}` } : {};
  } catch {
    return {};
  }
}

/* ============================================================
 * 2026-11-28（软门槛 B）：卷状态 → 卡片徽标 / 进入考试闸门 / 补答案抽屉
 * 依据：docs/superpowers/specs/上传软门槛与补答案页_设计_v1.md
 * ============================================================ */
type MyExamState = {
  ready?: boolean;
  reason?: string;
  answers_pending?: boolean;
  answers_pending_count?: number;
  answers_missing?: number | null;
  question_count?: number;
};

function examOf(it: LibraryMaterial): MyExamState | null {
  const p = it.paper as { exam?: MyExamState } | null | undefined;
  return p?.exam ?? null;
}

function isExamReady(it: LibraryMaterial): boolean {
  return Boolean(examOf(it)?.ready);
}

function isPendingAnswers(it: LibraryMaterial): boolean {
  return examOf(it)?.reason === 'answers_pending';
}

function pendingAnswerCount(it: LibraryMaterial): number {
  const e = examOf(it);
  return e?.reason === 'answers_pending' ? Number(e.answers_pending_count || 0) : 0;
}

/** 进不去时鼠标悬停看到的原因（与后端 reason 一一对应，不自己算时间） */
function examBlockedReason(it: LibraryMaterial): string {
  switch (examOf(it)?.reason) {
    case 'answers_pending':
      return '答案没录全，补齐后才能开考（点「补答案」）';
    case 'closed':
      return '考试已关闭';
    case 'no_questions':
      return '这张卷还没有题目';
    case 'draft':
      return '试卷未发布';
    case 'not_started':
      return '未到开考时间';
    case 'expired':
      return '考试已结束';
    default:
      return '当前不可进入考试';
  }
}

function examBadge(
  it: LibraryMaterial
): { text: string; tone: 'ok' | 'warn' | 'muted'; title: string } | null {
  if (it.type !== 'paper') return null;
  const p = it.paper as { exam_paper_id?: number | null } | null | undefined;
  if (!p?.exam_paper_id) return null;
  const e = examOf(it);
  if (!e) return null;
  if (e.reason === 'answers_pending') {
    const n = pendingAnswerCount(it);
    return { text: `待补答案 · 缺 ${n || '?'} 题`, tone: 'warn', title: examBlockedReason(it) };
  }
  if (e.ready) return { text: '可开考', tone: 'ok', title: '答案齐全，可以直接进入考试' };
  if (e.reason === 'no_questions') return { text: '无题', tone: 'warn', title: examBlockedReason(it) };
  return { text: '不可考', tone: 'muted', title: examBlockedReason(it) };
}

/** 补答案抽屉状态（组件见 components/materials/MyAnswerDrawer.vue） */
const answerDrawer = reactive({
  open: false,
  mid: 0,
  pid: null as number | null,
  title: '',
  pending: null as number | null,
  hint: ''
});

function openAnswerDrawer(it: LibraryMaterial): void {
  const p = it.paper as { exam_paper_id?: number | null } | null | undefined;
  answerDrawer.mid = it.id;
  answerDrawer.pid = p?.exam_paper_id ?? null;
  answerDrawer.title = it.title;
  answerDrawer.pending = pendingAnswerCount(it) || null;
  answerDrawer.hint = isPendingAnswers(it) ? '补齐后这套卷会自动转为可开考' : '';
  answerDrawer.open = true;
}

async function onAnswerDrawerDone(payload: { examReady: boolean }): Promise<void> {
  await loadMineAndShared();
  await loadAll();
  if (payload.examReady) answerDrawer.pending = null;
}

/** 兼容旧入口：卡片上的「改答案」现在统一走补答案抽屉 */
function pickAnswers(it: LibraryMaterial): void {
  openAnswerDrawer(it);
}

async function onAnswerPicked(e: Event): Promise<void> {
  const f = (e.target as HTMLInputElement).files?.[0];
  const mid = answeringId.value;
  (e.target as HTMLInputElement).value = '';
  if (!f || !mid) return;
  try {
    const data = await postAnswers(mid, f, false);
    ElMessage.success(data?.note || `已更新 ${data?.changed ?? 0} 题答案`);
    // D84-A：题本里有、卷里缺的题（当初缺答案没收录）——问一句要不要用这份答案补建
    const missing = Number(data?.missing_in_bank || 0);
    if (missing > 0) {
      try {
        await ElMessageBox.confirm(
          `题本里还有 ${missing} 题没进卷（当初缺答案）。这份答案能覆盖它们，要补建进卷吗？`,
          '补建缺答案的题',
          { confirmButtonText: '补建', cancelButtonText: '先不补', type: 'warning' }
        );
      } catch {
        return;            // 用户选择"先不补"
      }
      const done = await postAnswers(mid, f, true);
      ElMessage.success(done?.note || `已补建 ${done?.appended ?? 0} 题`);
      await loadMineAndShared();
      await loadAll();
    }
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '更新失败');
  }
}

async function postAnswers(
  mid: number,
  file: File,
  appendMissing: boolean
): Promise<Record<string, any>> {
  const form = new FormData();
  form.append('answer_file', file, file.name);
  if (appendMissing) form.append('append_missing', 'true');
  const res = await fetch(`/api/materials/my/paper/${mid}/answers`, {
    method: 'POST', headers: authHeaders(), body: form
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data?.detail || `更新失败（${res.status}）`);
  return data;
}

async function onCardCreated(payload: Record<string, unknown>): Promise<void> {
  createCardOpen.value = false;
  ElMessage.success('卡片已创建，可在「我的专属资料」里看到');
  if (payload?.subject && payload.subject !== subject.value) {
    await router.replace({ path: route.path, query: { ...route.query, subject: String(payload.subject) } });
  }
  await loadMineAndShared();
  await loadAll();
}

async function onPaperBuilt(payload: { count: number }): Promise<void> {
  // 弹窗自己留在第 3 步显示成功态，这里只刷新列表
  await loadMineAndShared();
  await loadAll();
  ElMessage.success(`已建卷（${payload.count} 题），可以在「我的专属资料」里进入考试`);
}

async function onPrivateUploaded(): Promise<void> {
  await loadMineAndShared();
  await loadAll();
}

/**
 * D79（2026-11-27）：从「上传资料」弹窗的次要链接进入三步解析建卷。
 * 为什么要先关上传弹窗：两个弹窗都是 fixed 遮罩，叠在一起会把解析弹窗压在下面点不到。
 */
function startParseFromUpload(): void {
  batchOpen.value = false;
  parseOpen.value = true;
}

/* ---------------- 检索（方案 B） ---------------- */
const keyword = ref('');
const searchTotal = ref(0);
const searchInput = ref<HTMLInputElement | null>(null);
const searchWords = computed(() => splitKeywords(keyword.value));
const recent = ref<string[]>([]);
const searchFocused = ref(false);
let searchTimer: number | undefined;
let blurTimer: number | undefined;

function onSearchFocus(): void {
  window.clearTimeout(blurTimer);
  recent.value = loadRecentSearches();
  searchFocused.value = true;
}
function onSearchBlur(): void {
  blurTimer = window.setTimeout(() => {
    searchFocused.value = false;
  }, 150);
}
function pickRecent(word: string): void {
  keyword.value = word;
  searchFocused.value = false;
  runSearchNow();
}
function onClearRecent(): void {
  clearRecentSearches();
  recent.value = [];
}
function hl(text?: string | null): string {
  return highlightHtml(text || '', searchWords.value);
}
function scheduleSearch(): void {
  window.clearTimeout(searchTimer);
  searchTimer = window.setTimeout(() => {
    void loadAll();
  }, 300);
}
function runSearchNow(): void {
  window.clearTimeout(searchTimer);
  void loadAll();
}
function clearSearch(): void {
  window.clearTimeout(searchTimer);
  keyword.value = '';
  searchTotal.value = 0;
  void loadAll();
}
function onSlashShortcut(e: KeyboardEvent): void {
  if (e.key !== '/' || e.metaKey || e.ctrlKey || e.altKey) return;
  const el = e.target as HTMLElement | null;
  const tag = (el?.tagName || '').toLowerCase();
  if (tag === 'input' || tag === 'textarea' || el?.isContentEditable) return;
  e.preventDefault();
  searchInput.value?.focus();
}
watch(keyword, () => {
  if (!keyword.value.trim()) searchTotal.value = 0;
  scheduleSearch();
});
onMounted(() => {
  window.addEventListener('keydown', onSlashShortcut);
});
onBeforeUnmount(() => {
  window.clearTimeout(searchTimer);
  window.clearTimeout(blurTimer);
  window.removeEventListener('keydown', onSlashShortcut);
});

async function loadAll() {
  loading.value = true;
  const s = subject.value;
  const kw = keyword.value.trim();
  let hits = 0;
  await Promise.all(
    SECTIONS.map(async (sec) => {
      try {
        const res = await fetchLibraryList({ subject: s, type: sec.key, pageSize: 50, keyword: kw || undefined });
        data[sec.key] = res.items || [];
        hits += Number(res.total || 0);
      } catch (e) {
        console.warn('[Materials] 分区加载失败:', sec.key, e);
        data[sec.key] = [];
      }
    })
  );
  searchTotal.value = kw ? hits : 0;
  // 专属/分享分区只在不检索时刷新，避免每次输入都多打两个请求
  if (!kw) void loadMineAndShared();
  if (kw && hits > 0) {
    recent.value = pushRecentSearch(kw);
  }
  loading.value = false;
  loadSummary();
}

watch(keyword, () => {
  if (!keyword.value.trim()) {
    searchTotal.value = 0;
  }
  scheduleSearch();
});

onMounted(() => {
  window.addEventListener('keydown', onSlashShortcut);
});
onBeforeUnmount(() => {
  window.clearTimeout(searchTimer);
  window.removeEventListener('keydown', onSlashShortcut);
});

async function loadSummary() {
  const token = (window as any).__VTJ_AUTH__;
  if (!token?.isLoggedIn?.()) {
    summary.value = null;
    return;
  }
  try {
    summary.value = await fetchLibraryProgressSummary(subject.value);
  } catch (e) {
    console.warn('[Materials] 进度加载失败:', e);
    summary.value = null;
  }
}

function switchSubject(key: LibrarySubject) {
  router.push(`/materials/${key}`);
}
function go(path: string) {
  router.push(path);
}

/** 打开阅读器：拉详情补正文/原件/大纲（列表不含正文，避免列表响应过大） */
const reader = reactive({
  open: false,
  loading: false,
  title: '',
  html: '',
  meta: '',
  files: [] as MaterialFileItem[],
  /** P1-A：资料级页数/字数，给原件查看器的信息条用（取不到就是 null，不估算） */
  doc: null as null | {
    word_count_label?: string;
    chapter_count?: number | null;
    pages?: number | null;
    pages_source?: string | null;
  },
  materialId: 0,
  marked: false
});

/** P1-A：阅读器「内容 / 原件」页签；正文为空时默认落到原件 */
const readerTab = ref<'content' | 'orig'>('content');
const readerHasBody = computed(() => Boolean(reader.html) || reader.files.length > 0);

async function openReader(it: LibraryMaterial) {
  reader.open = true;
  reader.loading = true;
  reader.title = it.title;
  reader.html = '';
  reader.meta = '';
  reader.files = [];
  reader.doc = null;
  reader.materialId = it.id;
  reader.marked = Boolean(it.is_studied);
  try {
    const d: LibraryMaterialDetail = await fetchLibraryDetail(it.id);
    // P1-A：优先用服务端已消毒的 content_html（与管理员预览同一份内容），老接口回落 content
    reader.html = d.content_html || d.content || '';
    reader.files = d.files || [];
    reader.doc = d.doc
      ? {
          word_count_label: d.doc.word_count_label,
          chapter_count: d.doc.chapter_count,
          pages: d.doc.pages ?? null,
          pages_source: d.doc.pages_source ?? null
        }
      : null;
    // 正文空但有原件 → 直接给原件视图（不再让学生为了看内容去下载）
    readerTab.value = reader.html ? 'content' : 'orig';
    if (it.type === 'lecture') {
      const doc = d.doc_meta;
      const bits: string[] = [];
      if (doc?.chapter_count) bits.push(`${doc.chapter_count} 章`);
      if (doc?.word_count) bits.push(`${doc.word_count} 字`);
      reader.meta = bits.join(' · ');
    }
    if (!readerHasBody.value) {
      reader.meta = '这份资料暂时没有可读内容。';
    }
  } catch (e: any) {
    ElMessage.error('打开失败：' + (e?.message || '网络异常'));
  } finally {
    reader.loading = false;
  }
}

async function markStudied() {
  if (!reader.materialId) return;
  try {
    await reportLibraryProgress({ materialId: reader.materialId, progressPercent: 100, completed: true });
    reader.marked = true;
    ElMessage.success('已标记学完，学习进度 +1');
    loadSummary();
  } catch (e: any) {
    ElMessage.error('标记失败：' + (e?.message || '网络异常'));
  }
}

/** 下载：走后端鉴权端点（原件不在公开目录），失败给明确提示 */
async function download(it: LibraryMaterial) {
  try {
    const d = await fetchLibraryDetail(it.id);
    const files = d.files || [];
    if (!files.length) {
      ElMessage.warning('这份资料没有原件');
      return;
    }
    for (const f of files) await downloadMaterialFile(f);
  } catch (e: any) {
    ElMessage.error('下载失败：' + (e?.message || '网络异常'));
  }
}
async function downloadFile(f: MaterialFileItem) {
  try {
    await downloadMaterialFile(f);
  } catch (e: any) {
    ElMessage.error('下载失败：' + (e?.message || '网络异常'));
  }
}

/** 视频：详情里拿 video_url */
const video = reactive({ open: false, title: '', url: '' });
async function openVideo(it: LibraryMaterial) {
  video.title = it.title;
  video.url = '';
  video.open = true;
  try {
    const d = await fetchLibraryDetail(it.id);
    video.url = d.video_url || '';
    if (!video.url) ElMessage.warning('该视频资源暂不可用');
  } catch (e: any) {
    ElMessage.error('视频加载失败：' + (e?.message || '网络异常'));
  }
}

/** 去考试：进考试页（那里有「开始考试/继续考试」与历史成绩） */
function goExam(it: LibraryMaterial) {
  if (!canExam(it)) return;
  router.push('/student/papers');
}

watch(subject, () => loadAll());
onMounted(loadAll);
</script>

<style scoped>
.mp {
  min-height: 100vh;
  padding: 20px 28px 48px;
  background: #f5f7fb;
  font-family: 'Noto Sans SC', 'PingFang SC', 'Microsoft YaHei', sans-serif;
  color: #1f2d3d;
}
/* ---------- 返回首页（2026-11-12） ---------- */
.mp-crumb {
  display: flex;
  margin-bottom: 10px;
}
.mp-back {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 7px 14px;
  border-radius: 8px;
  border: 1px solid var(--c);
  background: #fff;
  color: var(--c);
  font-size: 13px;
  font-weight: 600;
  line-height: 1;
  cursor: pointer;
  transition: background 0.2s, color 0.2s;
}
.mp-back:hover {
  background: var(--c);
  color: #fff;
}
/* ---------- 头部 ---------- */
.mp-head {
  display: flex;
  align-items: center;
  gap: 24px;
  padding: 18px 22px;
  background: #fff;
  border: 1px solid #e8ecf3;
  border-radius: 14px;
  margin-bottom: 18px;
  flex-wrap: wrap;
}
.mp-title h1 {
  margin: 0;
  font-size: 20px;
  color: var(--c);
}
.mp-sub {
  margin: 6px 0 0;
  font-size: 13px;
  color: #8896ab;
}
.mp-tabs {
  display: flex;
  gap: 8px;
  margin-left: auto;
}
.mp-tab {
  padding: 7px 20px;
  border-radius: 8px;
  border: 1px solid #e3e8f0;
  background: #fff;
  color: #5a6b85;
  cursor: pointer;
  font-size: 14px;
  transition: all 0.15s;
}
.mp-tab.on {
  background: var(--c);
  border-color: var(--c);
  color: #fff;
}
.mp-progress {
  min-width: 180px;
  font-size: 13px;
  color: #5a6b85;
}
/* ───────── 检索框（2026-11-25，方案 B）───────── */
.mp-search {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-left: auto;
  order: 3;
}
.mp-search__count {
  font-size: 12.5px;
  font-weight: 700;
  color: var(--c, #2c58be);
  white-space: nowrap;
}
.mp-search__rank {
  font-style: normal;
  font-weight: 500;
  color: var(--app-text-sub, #5f6b80);
}
.mp-search__box {
  position: relative;
  display: inline-flex;
  align-items: center;
}
/* D21：最近搜索下拉 */
.mp-search__wrap {
  position: relative;
}
.mp-recent {
  position: absolute;
  top: calc(100% + 6px);
  right: 0;
  z-index: 40;
  width: 250px;
  padding: 8px 10px 10px;
  border: 1px solid var(--app-line, #e6eaf2);
  border-radius: 12px;
  background: #fff;
  box-shadow: 0 12px 28px rgba(16, 42, 71, 0.12);
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.mp-recent__head {
  width: 100%;
  display: flex;
  justify-content: space-between;
  font-size: 11.5px;
  color: var(--app-text-weak, #6b7387);
  margin-bottom: 2px;
}
.mp-recent__clear {
  border: 0;
  background: none;
  color: var(--app-text-weak, #6b7387);
  font-size: 11.5px;
  cursor: pointer;
  padding: 0;
}
.mp-recent__chip {
  border: 1px solid var(--app-line, #e6eaf2);
  background: #f7f9fc;
  color: var(--app-text-sub, #5f6b80);
  border-radius: 999px;
  padding: 3px 10px;
  font-size: 12px;
  cursor: pointer;
}
.mp-recent__chip:hover {
  border-color: var(--c, #2c58be);
  color: var(--c, #2c58be);
}
.mp-search__icon {
  position: absolute;
  left: 10px;
  font-size: 14px;
  color: var(--app-text-weak, #6b7387);
  pointer-events: none;
}
.mp-search__input {
  width: 250px;
  height: 34px;
  padding: 0 30px 0 30px;
  border: 1px solid var(--app-line, #e6eaf2);
  border-radius: 999px;
  background: #fff;
  font-size: 13px;
  color: var(--app-text, #1a2030);
  outline: none;
  transition: border-color 0.15s, box-shadow 0.15s;
}
.mp-search__input:focus {
  border-color: var(--c, #2c58be);
  box-shadow: 0 0 0 3px rgba(44, 88, 190, 0.12);
}
.mp-search__input::-webkit-search-cancel-button {
  display: none;
}
.mp-search__clear {
  position: absolute;
  right: 8px;
  border: 0;
  background: none;
  color: var(--app-text-weak, #6b7387);
  font-size: 13px;
  cursor: pointer;
  line-height: 1;
  padding: 2px;
}
.mp-search__clear:hover {
  color: var(--c, #2c58be);
}
@media (max-width: 1200px) {
  .mp-search {
    margin-left: 0;
    width: 100%;
    justify-content: flex-end;
  }
  .mp-search__input {
    width: 220px;
  }
}
/* 命中片段行（检索态才渲染） */
.mp-card-hit {
  margin: 4px 0 0;
  font-size: 12px;
  line-height: 1.6;
  color: var(--app-text-sub, #5f6b80);
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
:deep(mark.ms-hit) {
  background: #fff2b8;
  color: inherit;
  border-radius: 3px;
  padding: 0 1px;
}
.mp-bar {
  height: 6px;
  border-radius: 3px;
  background: #e9edf6;
  margin-top: 6px;
  overflow: hidden;
}
.mp-bar i {
  display: block;
  height: 100%;
  background: var(--c);
  border-radius: 3px;
  transition: width 0.3s;
}
/* ---------- 分区 ---------- */
.mp-section {
  background: #fff;
  border: 1px solid #e8ecf3;
  border-radius: 14px;
  padding: 16px 20px 20px;
  margin-bottom: 16px;
}
.mp-sec-head {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 14px;
}
.mp-sec-head h2 {
  margin: 0;
  font-size: 16px;
}
.mp-sec-icon {
  margin-right: 6px;
}
.mp-sec-tools {
  margin-left: auto;
  display: flex;
  align-items: center;
  gap: 10px;
}
.mp-hint {
  font-size: 12px;
  color: #8896ab;
}
.mp-more {
  border: none;
  background: none;
  color: var(--c);
  font-size: 13px;
  cursor: pointer;
}
/* ---------- 卡片 ---------- */
.mp-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(260px, 1fr));
  gap: 14px;
}
.mp-grid--video {
  grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
}
.mp-card {
  border: 1px solid #e8ecf3;
  border-radius: 12px;
  padding: 14px 16px 16px;
  background: #fbfcff;
  cursor: pointer;
  transition: box-shadow 0.15s, transform 0.15s;
  display: flex;
  flex-direction: column;
  min-height: 150px;
}
.mp-card:hover {
  box-shadow: 0 6px 18px rgba(64, 84, 224, 0.1);
  transform: translateY(-1px);
}
.mp-card--lecture {
  border-color: #c7d2fe;
  background: #fbfcff;
}
.mp-card--paper {
  border-color: #a7f3d0;
  background: #fbfefc;
}
.mp-card h3 {
  margin: 8px 0 6px;
  font-size: 15px;
  line-height: 1.45;
  overflow: hidden;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
}
.mp-card-meta {
  margin: 0 0 6px;
  font-size: 12px;
  color: #5a6b85;
  line-height: 1.5;
}
.mp-meta-line {
  color: #8896ab;
}
.mp-file-line {
  margin: 0 0 12px;
  font-size: 12px;
  color: #8896ab;
}
.mp-no-file {
  color: #c2410c;
}
.mp-card-cover {
  height: 84px;
  border-radius: 8px;
  background: #eef1f8;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 28px;
}
.mp-tag {
  display: inline-block;
  padding: 2px 8px;
  border-radius: 10px;
  background: #eef1ff;
  color: #4054e0;
  font-size: 12px;
}
.mp-tag--kind {
  background: #e7f7f1;
  color: #0f766e;
  margin-left: 6px;
}
/* 2026-11-28（软门槛 B）：卡片上的考试状态徽标（可开考 / 待补答案·缺 N 题 / 不可考） */
.mp-exam-tag {
  display: inline-block;
  margin-left: 6px;
  padding: 2px 8px;
  border-radius: 10px;
  font-size: 12px;
  border: 1px solid transparent;
  cursor: help;
}
.mp-exam-tag--ok {
  background: #eaf9f0;
  color: #0b7a3b;
  border-color: #a8e3c1;
}
.mp-exam-tag--warn {
  background: #fff7e6;
  color: #8a5a00;
  border-color: #f7d68a;
}
.mp-exam-tag--muted {
  background: #f2f4f7;
  color: #6b7a90;
  border-color: #e5e9f0;
}
.mp-card-top {
  min-height: 20px;
}
/* ---------- 按钮 ---------- */
.mp-actions {
  display: flex;
  gap: 8px;
  margin-top: auto;
  flex-wrap: wrap;
}
.mp-btn {
  padding: 6px 14px;
  border-radius: 8px;
  border: 1px solid var(--c);
  background: #fff;
  color: var(--c);
  font-size: 13px;
  cursor: pointer;
}
.mp-btn:disabled {
  border-color: #e3e8f0;
  color: #b6c0d1;
  background: #f7f8fb;
  cursor: not-allowed;
}
.mp-btn--primary {
  background: var(--c);
  color: #fff;
}
.mp-btn--primary:disabled {
  background: #f1f3f7;
  color: #b6c0d1;
}
.mp-btn--go {
  background: #10b981;
  border-color: #10b981;
  color: #fff;
}
.mp-btn--off {
  background: #f1f3f7;
  border-color: #f1f3f7;
  color: #8896ab;
}
.mp-btn--mini {
  padding: 3px 10px;
  font-size: 12px;
}
.mp-off-note {
  margin: 10px 0 0;
  font-size: 11px;
  color: #0f766e;
  line-height: 1.5;
}
/* ---------- 卡片翻转 ---------- */
.mp-cards {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(200px, 1fr));
  gap: 14px;
}
.mp-flip {
  perspective: 1000px;
  height: 150px;
  cursor: pointer;
}
.mp-flip-inner {
  position: relative;
  width: 100%;
  height: 100%;
  transition: transform 0.45s;
  transform-style: preserve-3d;
}
.mp-flip.flipped .mp-flip-inner {
  transform: rotateY(180deg);
}
.mp-flip-face {
  position: absolute;
  inset: 0;
  backface-visibility: hidden;
  border-radius: 12px;
  border: 1px solid #e8ecf3;
  padding: 14px;
  background: #fff;
  overflow: auto;
  font-size: 13px;
  line-height: 1.6;
}
.mp-flip-face.back {
  transform: rotateY(180deg);
  background: #fbfcff;
}
.mp-flip-face i {
  position: absolute;
  bottom: 8px;
  right: 12px;
  font-size: 11px;
  color: #b6c0d1;
  font-style: normal;
}
/* ---------- 阅读器 ---------- */
/* 自绘弹层（不用 el-dialog，原因见模板里的注释） */
.mp-mask {
  position: fixed;
  inset: 0;
  background: rgba(17, 24, 39, 0.45);
  display: flex;
  align-items: flex-start;
  justify-content: center;
  padding: 5vh 16px;
  z-index: 3000;
}
.mp-modal {
  width: min(820px, 100%);
  max-height: 88vh;
  background: #fff;
  border-radius: 14px;
  box-shadow: 0 18px 48px rgba(15, 23, 42, 0.24);
  display: flex;
  flex-direction: column;
  overflow: hidden;
}
.mp-modal--wide {
  width: min(900px, 100%);
}
.mp-modal-head {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 14px 18px;
  border-bottom: 1px solid #eef1f6;
}
.mp-modal-head h3 {
  margin: 0;
  font-size: 16px;
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.mp-modal-x {
  border: none;
  background: none;
  font-size: 22px;
  line-height: 1;
  color: #8896ab;
  cursor: pointer;
}
.mp-modal-body {
  padding: 16px 18px;
  overflow: auto;
}
.mp-modal-foot {
  display: flex;
  gap: 10px;
  justify-content: flex-end;
  padding: 12px 18px;
  border-top: 1px solid #eef1f6;
}
.mp-article {
  max-height: 62vh;
  overflow: auto;
  line-height: 1.85;
  font-size: 14px;
}
.mp-article :deep(img) {
  max-width: 100%;
  border-radius: 6px;
}
.mp-reader-meta {
  font-size: 12px;
  color: #8896ab;
  margin-bottom: 10px;
}
.mp-reader-empty {
  padding: 28px 12px;
  text-align: center;
  color: #8896ab;
  font-size: 13px;
  background: #f7f8fb;
  border-radius: 10px;
}
.mp-reader-loading {
  padding: 40px;
  text-align: center;
  color: #8896ab;
}
/* P1-A（2026-11-24）：阅读器「内容 / 原件」页签 */
.mp-reader-tabs {
  display: flex;
  gap: 8px;
  margin-bottom: 12px;
}
.mp-reader-tab {
  padding: 5px 16px;
  border: 1px solid #dbe2ee;
  border-radius: 999px;
  background: #f5f7fb;
  color: #5b6b82;
  font-size: 13px;
  cursor: pointer;
  font-family: inherit;
}
.mp-reader-tab.is-on {
  border-color: #2c58be;
  background: #fff;
  color: #2c58be;
  font-weight: 700;
}
.mp-reader-files {
  margin-top: 16px;
  border-top: 1px dashed #e3e8f0;
  padding-top: 12px;
}
.mp-reader-files-title {
  margin: 0 0 8px;
  font-size: 13px;
  color: #5a6b85;
}
.mp-reader-files ul {
  list-style: none;
  margin: 0;
  padding: 0;
}
.mp-reader-files li {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 6px 0;
  font-size: 13px;
}
.mp-reader-files li span {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.mp-reader-files em {
  color: #8896ab;
  font-style: normal;
  font-size: 12px;
}
/* ---------- 空/骨架 ---------- */
.mp-skeleton {
  display: grid;
  gap: 14px;
}
.mp-skeleton-row {
  height: 120px;
  border-radius: 14px;
  background: linear-gradient(90deg, #eef1f8 25%, #f6f8fc 37%, #eef1f8 63%);
  background-size: 400% 100%;
  animation: mp-shimmer 1.4s ease infinite;
}
@keyframes mp-shimmer {
  0% { background-position: 100% 50%; }
  100% { background-position: 0 50%; }
}
.mp-empty {
  padding: 80px 20px;
  text-align: center;
  color: #8896ab;
  background: #fff;
  border-radius: 14px;
  border: 1px solid #e8ecf3;
}
.mp-empty-icon {
  font-size: 44px;
  margin-bottom: 12px;
}
.mp-empty-btns {
  margin-top: 18px;
  display: flex;
  gap: 10px;
  justify-content: center;
}
.mp-empty-btns button {
  padding: 8px 18px;
  border-radius: 8px;
  border: 1px solid var(--c);
  background: var(--c);
  color: #fff;
  cursor: pointer;
}
.mp-empty-btns button.ghost {
  background: #fff;
  color: var(--c);
}
/* 平板/窄屏：双列 → 单列 */
@media (max-width: 768px) {
  .mp {
    padding: 12px 12px 32px;
  }
  .mp-head {
    gap: 12px;
  }
  .mp-tabs {
    margin-left: 0;
    width: 100%;
  }
  .mp-grid,
  .mp-grid--video,
  .mp-cards {
    grid-template-columns: 1fr;
  }
}
</style>

<style scoped>
/* P2（2026-11-22）：学生端资料页「上传我的卡片」动作行。
   颜色走 var(--c)（本页三科主题色）并带 fallback，后续做主题对齐时只改这一处。 */
.mp-upload-row {
  margin-top: 10px;
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
/* 2026-11-28：上传提醒（Word 优先，扫描版 PDF 慢） */
.mp-format-tip {
  margin: 8px 0 0;
  font-size: 12px;
  line-height: 1.65;
  color: var(--adm-text-weak, #6b7280);
  background: #f7f9fc;
  border: 1px solid #e6ecf5;
  border-radius: 8px;
  padding: 6px 10px;
  display: inline-block;
}
.mp-format-tip b { color: #b4620a; font-weight: 700; }
.mp-upload {
  border: 1px solid var(--c, #2c58be);
  background: var(--c, #2c58be);
  color: #fff;
  border-radius: 10px;
  padding: 8px 16px;
  font-size: 13.5px;
  font-weight: 600;
  cursor: pointer;
  transition: transform 0.12s ease, box-shadow 0.12s ease;
}
.mp-upload:hover {
  transform: translateY(-1px);
  box-shadow: 0 6px 16px rgba(44, 88, 190, 0.22);
}
/* 2026-11-25：主按钮（上传我的卡片）+ 次按钮（＋ 创建）——次按钮描边同色，避免两个实心抢眼 */
.mp-upload--ghost {
  background: #fff;
  color: var(--c, #2c58be);
}
.mp-upload--ghost:hover {
  background: #fff;
  box-shadow: 0 4px 12px rgba(26, 43, 95, 0.12);
}
/* 2026-11-26 需求3：删除按钮——红色描边，和"进入考试/改答案"区分开 */
.mp-upload--danger {
  color: #b3261e;
  border-color: #f0b8ae;
}
.mp-upload--danger:hover {
  box-shadow: 0 4px 12px rgba(179, 38, 30, 0.16);
}
/* 2026-11-28（软门槛 B）：待补答案时的「补答案 ⚠」按钮 —— 橙色描边，与徽标同色系 */
.mp-upload--warn {
  color: #8a5a00;
  border-color: #f7d68a;
  background: #fff7e6;
  font-weight: 700;
}
.mp-upload--warn:hover {
  box-shadow: 0 4px 12px rgba(245, 158, 11, 0.2);
}
/* 进入考试置灰时不要有 hover 阴影 */
.mp-upload:disabled,
.mp-upload:disabled:hover {
  opacity: 0.45;
  cursor: not-allowed;
  box-shadow: none;
}
/* 2026-11-26 需求2/3/4：私有试卷卡最多 5 个按钮（打开/进入考试/预览/改答案/删除），
   统一收紧内边距，保证 1440 宽四列时一行放得下，不再折行。 */
.mp-ops {
  display: flex;
  gap: 6px;
  margin-top: 8px;
  flex-wrap: wrap;
}
.mp-ops .mp-upload {
  padding: 5px 9px;
  font-size: 12px;
  border-radius: 8px;
  white-space: nowrap;
}
/* 需求3：回收站弹层 */
.rc-mask {
  position: fixed;
  inset: 0;
  z-index: 3100;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 20px;
  background: rgba(16, 22, 34, 0.45);
}
.rc {
  width: min(620px, 96vw);
  max-height: 82vh;
  display: flex;
  flex-direction: column;
  background: #fff;
  border-radius: 16px;
  box-shadow: 0 24px 60px rgba(15, 23, 42, 0.32);
  overflow: hidden;
}
.rc-hd {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  padding: 14px 18px;
  border-bottom: 1px solid var(--app-line, #e6eaf2);
}
.rc-hd b { font-size: 15px; color: var(--app-brand, #1a2b5f); }
.rc-sub { margin-left: 10px; font-size: 11.5px; color: #8896ab; }
.rc-x { border: 0; background: none; font-size: 15px; color: #6b7387; cursor: pointer; }
.rc-bd { padding: 10px 18px; overflow: auto; }
.rc-state { padding: 26px 0; text-align: center; font-size: 12.5px; color: #8896ab; }
.rc-list { list-style: none; margin: 0; padding: 0; }
.rc-item {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 10px 12px;
  border: 1px solid var(--app-line, #e6eaf2);
  border-radius: 10px;
  margin-bottom: 8px;
}
.rc-item__main { flex: 1; min-width: 0; }
.rc-item__main b { display: block; font-size: 13px; color: #1a2030; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.rc-item__meta { font-size: 11.5px; color: #8896ab; }
.rc-ft { padding: 12px 18px 16px; border-top: 1px solid var(--app-line, #e6eaf2); display: flex; justify-content: flex-end; }
.rc-btn { height: 32px; padding: 0 14px; border-radius: 9px; border: 1px solid var(--app-line, #e6eaf2); background: #fff; color: #41506a; font-size: 12.5px; font-weight: 600; cursor: pointer; }
.rc-btn--primary { background: var(--app-brand, #1a2b5f); border-color: var(--app-brand, #1a2b5f); color: #fff; }

/* 2026-11-25（专属资料库）：私有分区标记 */
.mp-private__badge {
  margin-left: 8px;
  font-size: 11.5px;
  font-weight: 600;
  color: #b45309;
  background: #fff2e3;
  border: 1px solid #f3d3ab;
  border-radius: 6px;
  padding: 1px 7px;
}
.mp-private__tag {
  background: #fff2e3;
  border-color: #f3d3ab;
  color: #b45309;
}
@media (max-width: 640px) {
  .mp-upload { padding: 7px 12px; font-size: 13px; }
}
/* ───────── ③ 学生端 = 方案乙（只统一骨架，2026-11-25）─────────
   决议：学生端保留科目主色 `--c`（行测蓝 / 申论绿 / 公专琥珀），
   这里只把「字体 / 中性色 / 圆角 / 阴影」对齐全局 token，避免各页各写一套灰。
   见 docs/superpowers/specs/页面主题统一_与首页一致_设计方案_v1.md */
.mp { background: var(--app-bg); font-family: var(--app-font); color: var(--app-text); }
.mp-sub, .mp-hint, .mp-card-meta, .mp-meta-line, .mp-file-line, .mp-progress { color: var(--app-text-sub); }
.mp-head { border-color: var(--app-line); border-radius: var(--app-r-card); }
.mp-section, .mp-card { border-color: var(--app-line); border-radius: var(--app-r-card); box-shadow: var(--app-shadow-card); }
.mp-tab { border-radius: var(--app-r-ctl); border-color: var(--app-line); }
.mp-back { border-radius: var(--app-r-ctl); }
.mp-bar { background: var(--app-line-soft); }
</style>
