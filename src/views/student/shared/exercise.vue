<!-- 答题练习页面（含答题卡、收藏/笔记/标记） -->
<template>
  <div class="exercise-page">
    <!-- 顶部导航栏 -->
    <div class="ex-header">
      <button class="ex-back-btn" @click="handleBack">
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round"><polyline points="15 18 9 12 15 6"></polyline></svg>
        <span>返回题库</span>
      </button>
      <div class="ex-title">
        <span class="ex-subject-tag">{{ subjectLabel }}</span>
        <span class="ex-subcat-name">{{ subcategory }}</span>
      </div>
      <div class="ex-header-right">
        <!-- 做题 / 背题模式切换：背题模式直接展示答案与解析，适合记忆型复习 -->
        <div class="ex-mode-switch">
          <button :class="['ex-mode-btn', { active: !isMemorize }]" @click="setMode('practice')">做题模式</button>
          <button :class="['ex-mode-btn', { active: isMemorize }]" @click="setMode('memorize')">背题模式</button>
        </div>
        <!-- 答题卡按钮 -->
        <button class="ex-answer-sheet-btn" @click="toggleAnswerSheet" title="答题卡">
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/></svg>
          <span>答题卡</span>
        </button>
        <div
          :class="['ex-timer', { 'is-overtime': limitLabel.indexOf('已超时') === 0 }]"
          v-if="state.questions.length"
        >
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"></circle><polyline points="12 6 12 12 16 14"></polyline></svg>
          <!-- 蓝图带限时则显示剩余时间，超时只标红提示，不强制交卷 -->
          <span>{{ limitLabel || formattedTime }}</span>
        </div>
      </div>
    </div>

    <!-- 加载/空状态 -->
    <div class="ex-loading" v-if="state.loading">
      <div class="loading-spinner"></div>
      <span>正在加载题目...</span>
    </div>
    <div class="ex-empty" v-else-if="!state.questions.length && !state.loading">
      <div class="empty-icon">
        <svg width="64" height="64" viewBox="0 0 24 24" fill="none" stroke="#c41e3a" stroke-width="1" opacity="0.4"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"></path><polyline points="14 2 14 8 20 8"></polyline></svg>
      </div>
      <h3>暂无题目</h3>
      <p>该分类下没有可练习的题目，请先去题库导入</p>
      <button class="btn-ex-primary" @click="handleBack">返回题库</button>
    </div>

    <!-- 答题区域 -->
    <template v-if="state.questions.length && !state.loading && state.currentIndex < state.questions.length">
      <!-- 进度条 -->
      <div class="ex-progress-bar">
        <div class="progress-fill" :style="{ width: ((state.currentIndex / state.questions.length) * 100) + '%' }"></div>
      </div>
      <div class="ex-progress-label">
        <span>第 {{ state.currentIndex + 1 }} / {{ state.questions.length }} 题</span>
        <span class="ex-live-stats">
          已答 {{ answeredCount }} / {{ state.questions.length }}
          <template v-if="state.submitted"> · 得分 {{ state.score }} · 正确率 {{ state.accuracy }}% · 用时 {{ formattedTime }}</template>
        </span>
      </div>
      <!-- 交卷后的成绩条：固定在题目区顶部，避免长卷滚动后看不到关键结果 -->
      <div v-if="state.submitted" class="ex-result-bar">
        <div class="ex-result-item"><span>得分</span><b>{{ state.score }}</b></div>
        <div class="ex-result-item"><span>正确率</span><b>{{ state.accuracy }}%</b></div>
        <div class="ex-result-item"><span>正确 / 错误</span><b class="ok">{{ state.correctCount }}</b> / <b class="fail">{{ state.wrongCount }}</b></div>
        <div class="ex-result-item"><span>用时</span><b>{{ formattedTime }}</b></div>
        <div class="ex-result-actions">
          <button class="btn-ex-outline" @click="continuePractice">继续练习</button>
          <button class="btn-ex-primary" @click="nextSet">下一套（优先未做）</button>
          <button class="btn-ex-outline" @click="backToBank">返回题库</button>
        </div>
      </div>

      <!-- 题目卡片 -->
      <div class="ex-question-card">
        <div class="ex-q-header">
          <span class="ex-q-num">第 {{ state.currentIndex + 1 }} 题</span>
          <span class="ex-q-type-badge" :class="getTypeBadgeClass(currentQ)" v-if="currentQ.question_type_detail">
            {{ getTypeBadgeLabel(currentQ.question_type_detail) }}
          </span>
          <span class="ex-q-difficulty" v-if="currentQ.difficulty">
            难度：{{ getDifficultyLabel(currentQ.difficulty) }}
          </span>
          <!-- 操作按钮组 -->
          <div class="ex-q-actions">
            <button
              class="ex-action-btn"
              :class="{ 'action-active': currentActions.favorited }"
              @click="toggleFavorite"
              :title="currentActions.favorited ? '取消收藏' : '收藏'"
            >
              <svg width="16" height="16" viewBox="0 0 24 24" :fill="currentActions.favorited ? '#f5a623' : 'none'" :stroke="currentActions.favorited ? '#f5a623' : '#8899aa'" stroke-width="2"><polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/></svg>
              <span>{{ currentActions.favorited ? '已收藏' : '收藏' }}</span>
            </button>
            <button
              class="ex-action-btn"
              :class="{ 'action-active': currentActions.hasNote }"
              @click="openNoteEditor"
              title="笔记"
            >
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" :stroke="currentActions.hasNote ? '#4a90d9' : '#8899aa'" stroke-width="2" stroke-linecap="round"><path d="M12 20h9"/><path d="M16.5 3.5a2.121 2.121 0 0 1 3 3L7 19l-4 1 1-4L16.5 3.5z"/></svg>
              <span>{{ currentActions.hasNote ? '已笔记' : '笔记' }}</span>
            </button>
            <button
              class="ex-action-btn"
              :class="{ 'action-active': currentActions.hasMarker }"
              @click="openMarkerPopup"
              title="标记"
            >
              <svg width="16" height="16" viewBox="0 0 24 24" :fill="currentActions.hasMarker ? '#e8384f' : 'none'" :stroke="currentActions.hasMarker ? '#e8384f' : '#8899aa'" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 15s1-1 4-1 5 2 8 2 4-1 4-1V3s-1 1-4 1-5-2-8-2-4 1-4 1z"/><line x1="4" y1="22" x2="4" y2="15"/></svg>
              <span>{{ currentActions.markerLabel || '标记' }}</span>
            </button>
          </div>
        </div>
        <!-- B4: 复合题材料（可折叠，仅 group_id>0 时显示） -->
        <div v-if="currentQ.group_id" class="ex-group-material">
          <button class="ex-material-toggle" @click="state.materialExpanded = !state.materialExpanded">
            <span>📑 题组材料</span>
            <span class="material-arrow">{{ state.materialExpanded ? '▲' : '▼' }}</span>
          </button>
          <div v-show="state.materialExpanded" class="ex-material-body" v-html="renderContent(state.groupMaterial)"></div>
        </div>
        <div class="ex-q-content" v-html="renderContent(currentQ.question_content)"></div>

        <!-- P1-6: 主观题作答区（无选项，纯文本作答） -->
        <div v-if="currentQ.is_subjective" class="ex-subjective">
          <div class="ex-subjective-meta" v-if="hasSubjectiveMeta">
            <span v-if="currentQ.score !== null && currentQ.score !== undefined && currentQ.score !== ''" class="ex-subjective-score">
              分值：{{ currentQ.score }} 分
            </span>
            <span v-if="currentQ.requirements" class="ex-subjective-req">
              <strong>作答要求：</strong>
              <span v-html="renderContent(currentQ.requirements)"></span>
            </span>
          </div>
          <textarea
            v-model="subjectiveAnswer"
            class="ex-subjective-input"
            rows="10"
            placeholder="请在此作答..."
          ></textarea>
          <div class="ex-subjective-count">已写 {{ subjectiveWordCount }} 字</div>
        </div>

        <!-- 选项（主观题不渲染选项） -->
        <div class="ex-options" v-if="!currentQ.is_subjective">
          <label
            v-if="isMultiSelect(currentQ)"
            class="ex-option"
            :class="{ 'opt-selected': isMultiOptSelected(opt.key) }"
            v-for="opt in parsedOptions"
            :key="opt.key"
          >
            <input type="checkbox" :value="opt.key" v-model="multiAnswers" class="ex-checkbox" />
            <span class="opt-key">{{ opt.key }}</span>
            <span class="opt-value" v-html="renderContent(opt.value)"></span>
          </label>
          <div
            v-else
            class="ex-option"
            :class="{
              'opt-selected': state.userAnswers[state.currentIndex] === opt.key,
              'opt-correct': showAnswerPanel && isCorrectKey(opt.key),
              'opt-wrong': state.submitted && state.userAnswers[state.currentIndex] === opt.key && !isCorrectKey(opt.key)
            }"
            v-for="opt in parsedOptions"
            :key="opt.key"
            @click="!showAnswerPanel && selectAnswer(opt.key)"
          >
            <span class="opt-key">{{ opt.key }}</span>
            <span class="opt-value" v-html="renderContent(opt.value)"></span>
          </div>
        </div>

        <!-- 背题模式 / 交卷后：答案与解析直接展示在当前题下方 -->
        <div v-if="showAnswerPanel" class="ex-answer-panel">
          <div class="ex-answer-head">
            <span class="ex-answer-badge">{{ isMemorize ? '背题模式' : '答题结果' }}</span>
            <span class="ex-answer-line">正确答案：<strong>{{ currentQ.answer || (currentQ.is_subjective ? '参考作答' : '暂无') }}</strong></span>
          </div>
          <div v-if="currentQ.is_subjective && currentQ.answer" class="ex-reference">
            <div class="ex-analysis-title">📝 参考答案</div>
            <div class="ex-analysis-body" v-html="renderContent(currentQ.answer)"></div>
          </div>
          <div v-if="currentQ.answer_analysis" class="ex-analysis">
            <div class="ex-analysis-title">📖 答案解析</div>
            <div class="ex-analysis-body" v-html="renderContent(currentQ.answer_analysis)"></div>
          </div>
          <div v-else class="ex-analysis-empty">该题暂无答案解析</div>
        </div>
      </div>

      <!-- 底部操作栏 -->
      <div class="ex-actions">
        <button class="btn-ex-outline" :disabled="state.currentIndex === 0" @click="prevQuestion">
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><polyline points="15 18 9 12 15 6"></polyline></svg>
          上一题
        </button>
        <div class="ex-dot-nav">
          <span
            v-for="(_, idx) in state.questions"
            :key="idx"
            class="dot"
            :class="{ 'dot-active': idx === state.currentIndex, 'dot-done': state.userAnswers[idx] }"
            @click="state.currentIndex = idx"
          ></span>
        </div>
        <button v-if="state.currentIndex < state.questions.length - 1" class="btn-ex-primary" @click="nextQuestion">
          下一题
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><polyline points="9 18 15 12 9 6"></polyline></svg>
        </button>
        <button v-else-if="!state.submitted" class="btn-ex-submit" @click="handleSubmit">
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><polyline points="20 6 9 17 4 12"></polyline></svg>
          交卷
        </button>
        <button v-else class="btn-ex-primary" @click="backToBank">返回题库</button>
      </div>
    </template>

    <!-- ========== 答题卡弹窗 ========== -->
    <div class="ex-sheet-overlay" v-if="state.showAnswerSheet" @click.self="toggleAnswerSheet">
      <div class="ex-sheet-panel">
        <div class="ex-sheet-header sheet-head">
          <div class="sheet-headline">
            <h3>答题卡</h3>
            <span class="sheet-progress">已答 {{ answeredCount }} / {{ state.questions.length }}</span>
          </div>
          <button class="ex-sheet-close" aria-label="关闭答题卡" @click="toggleAnswerSheet">&times;</button>
        </div>
        <div class="sheet-stats-row">
          <span class="sheet-stat is-answered">已答 <b>{{ answeredCount }}</b></span>
          <span class="sheet-stat is-empty">未答 <b>{{ unansweredCount }}</b></span>
          <span class="sheet-stat">收藏 <b>{{ favoritedCount }}</b></span>
          <span class="sheet-stat">标记 <b>{{ markedCount }}</b></span>
        </div>
        <div class="sheet-legend" v-if="!state.submitted">
          <span class="legend-item"><i class="legend-dot is-answered"></i>已答 {{ answeredCount }}</span>
          <span class="legend-item"><i class="legend-dot is-blank"></i>未答 {{ unansweredCount }}</span>
        </div>
        <div class="sheet-legend" v-else>
          <span class="legend-item"><i class="legend-dot is-right"></i>正确 {{ correctCount }}</span>
          <span class="legend-item"><i class="legend-dot is-wrong"></i>错误 {{ wrongCount }}</span>
          <span class="legend-item"><i class="legend-dot is-blank"></i>未答 {{ unansweredCount }}</span>
          <button
            class="sheet-filter"
            :class="{ 'is-active': state.sheetOnlyWrong }"
            @click="state.sheetOnlyWrong = !state.sheetOnlyWrong"
          >{{ state.sheetOnlyWrong ? '显示全部' : '只看错题' }}</button>
        </div>
        <div class="ex-sheet-grid" v-if="sheetIndices.length">
          <div
            v-for="idx in sheetIndices"
            :key="idx"
            class="ex-sheet-cell"
            :class="{
              'cell-current': idx === state.currentIndex,
              'cell-answered': !state.submitted && state.userAnswers[idx],
              'cell-right': sheetStatus(idx) === 'right',
              'cell-wrong': sheetStatus(idx) === 'wrong',
              'cell-fav': (state.questionActions[state.questions[idx].question_id] || {}).favorited,
              'cell-marked': (state.questionActions[state.questions[idx].question_id] || {}).hasMarker
            }"
            @click="jumpToQuestion(idx)"
          >
            <span class="cell-num">{{ idx + 1 }}</span>
            <!-- 对错只用符号+颜色表达，不直接显示答案字母，避免答题卡变成答案表 -->
            <span class="cell-mark" v-if="sheetStatus(idx) === 'right'">✓</span>
            <span class="cell-mark" v-else-if="sheetStatus(idx) === 'wrong'">✕</span>
            <span class="cell-dot" v-else-if="state.userAnswers[idx]"></span>
            <span class="cell-dot is-empty" v-else>·</span>
          </div>
        </div>
        <p class="sheet-empty" v-else>本卷没有错题，继续保持。</p>
      </div>
    </div>

    <!-- ========== 笔记编辑弹窗 ========== -->
    <div class="ex-sheet-overlay" v-if="state.showNoteEditor" @click.self="closeNoteEditor">
      <div class="ex-note-panel">
        <div class="ex-sheet-header">
          <h3>题目笔记</h3>
          <button class="ex-sheet-close" @click="closeNoteEditor">&times;</button>
        </div>
        <textarea
          class="ex-note-textarea"
          v-model="state.noteText"
          placeholder="记录你的解题思路、易错点..."
          rows="6"
        ></textarea>
        <div class="ex-note-actions">
          <button class="btn-ex-outline" v-if="currentActions.hasNote" @click="deleteNote">删除笔记</button>
          <button class="btn-ex-primary" @click="saveNote">保存笔记</button>
        </div>
      </div>
    </div>

    <!-- ========== 标记类型选择弹窗 ========== -->
    <div class="ex-sheet-overlay" v-if="state.showMarkerPopup" @click.self="closeMarkerPopup">
      <div class="ex-marker-panel">
        <div class="ex-sheet-header">
          <h3>选择标记类型</h3>
          <button class="ex-sheet-close" @click="closeMarkerPopup">&times;</button>
        </div>
        <div class="ex-marker-grid">
          <button
            v-for="mt in markerTypes"
            :key="mt.value"
            class="ex-marker-option"
            :class="{ 'marker-active': currentActions.markerType === mt.value }"
            @click="setMarker(mt.value, mt.label)"
          >
            <span class="marker-icon">{{ mt.icon }}</span>
            <span class="marker-label">{{ mt.label }}</span>
          </button>
        </div>
        <button v-if="currentActions.hasMarker" class="btn-ex-outline marker-remove" @click="removeMarker">取消标记</button>
      </div>
    </div>
  </div>
</template>

<script>
import { defineComponent, reactive, computed, watch } from 'vue';
import { renderQuestionContent } from '@/utils/questionRender';

var apiBase = '/api/questions';

export default defineComponent({
  name: 'ExercisePage',
  setup() {
    var state = reactive({
      questions: [],
      currentIndex: 0,
      userAnswers: {},
      loading: true,
      seconds: 0,
      timerInterval: null,
      // 答题卡
      showAnswerSheet: false,
      // 交卷后只看错题
      sheetOnlyWrong: false,
      // 操作状态: { question_id: { favorited, hasNote, hasMarker, markerType, markerLabel } }
      questionActions: {},
      // 笔记编辑
      showNoteEditor: false,
      noteText: '',
      // 标记选择
      showMarkerPopup: false,
      // B4: 复合题材料（可折叠）
      materialExpanded: true,
      groupMaterial: '',       // 当前题组共享材料（HTML）
      _groupCache: {},         // group_id → 材料（会话内缓存）
      // 做题 / 背题模式：背题模式直接展示答案与解析
      mode: 'practice',
      // 艾宾浩斯复习模式：题目来自 /api/review/due 排程，交卷后逐题回写复习结果
      reviewMode: false,
      // 交卷后停留本页做逐题回顾，不再强制跳转结果页
      submitted: false,
      score: 0,
      accuracy: 0,
      correctCount: 0,
      wrongCount: 0,
      resultDetails: [],
      // 练习草稿：从服务端 practice_draft 还原时置 true（顶部会提示"已恢复上次进度"）
      resumedFromDraft: false,
      // 草稿自动保存定时器（10s），与计时器分开，避免互相 clear
      draftTimer: null,
      // 套次与排除题：交卷后「继续练习/下一套」在同一范围重新抽题，不重复已做
      round: 1,
      excludeIds: [],
    });

    var markerTypes = [
      { value: 'important', label: '重要', icon: '⭐' },
      { value: 'difficult', label: '难题', icon: '🔴' },
      { value: 'confusing', label: '易混', icon: '🔄' },
      { value: 'tricky', label: '陷阱', icon: '⚠️' },
      { value: 'frequent', label: '高频', icon: '🔥' },
    ];

    return { state, markerTypes };
  },
  computed: {
    subjectLabel() {
      var m = { xc: '行测', sl: '申论', ga: '公专' };
      return m[this.$route.query.subject] || '练习';
    },
    subcategory() {
      // 优先显示考点名称（快速练习三级分类）
      var kpName = this.$route.query.kpName;
      if (kpName) return decodeURIComponent(kpName);
      var bp = this.blueprint();
      if (bp && bp.label) return bp.label;
      return this.$route.query.subcategory || '';
    },
    // 限时标签：蓝图里 minutes>0 时给出"剩余 M:SS"，超时只提示不强制交卷
    limitLabel() {
      var bp = this.blueprint();
      if (!bp || !bp.minutes) return '';
      var left = bp.minutes * 60 - (this.state.seconds || 0);
      if (left <= 0) return '已超时 ' + this.formatClock(-left);
      return '剩余 ' + this.formatClock(left);
    },
    currentQ() {
      return this.state.questions[this.state.currentIndex] || {};
    },
    isMemorize() {
      return this.state.mode === 'memorize';
    },
    showAnswerPanel() {
      return this.state.submitted || this.isMemorize;
    },
    // 多选答案数组(自动同步checkbox v-model)
    multiAnswers: {
      get() {
        var ans = this.state.userAnswers[this.state.currentIndex];
        return Array.isArray(ans) ? ans : (ans ? [ans] : []);
      },
      set(val) {
        this.state.userAnswers[this.state.currentIndex] = val;
        this.queueDraftSave();
      }
    },
    // P1-6: 主观题作答文本（存于 userAnswers，与客观题同一容器，切题自动保留）
    subjectiveAnswer: {
      get() {
        var ans = this.state.userAnswers[this.state.currentIndex];
        return typeof ans === 'string' ? ans : '';
      },
      set(val) {
        this.state.userAnswers[this.state.currentIndex] = val;
        this.queueDraftSave();
      }
    },
    // 字数统计：非空白字符数
    subjectiveWordCount() {
      return (this.subjectiveAnswer || '').replace(/\s/g, '').length;
    },
    hasSubjectiveMeta() {
      var q = this.currentQ || {};
      var hasScore = q.score !== null && q.score !== undefined && q.score !== '';
      return !!(hasScore || q.requirements);
    },
    parsedOptions() {
      // P1-6: 主观题没有选项，直接返回空数组，避免补全 A-D「待补充」
      if (this.currentQ.is_subjective) return [];
      var raw = this.currentQ.options;
      var opts = [];

      // 防御1: 如果是JSON字符串，先parse
      if (typeof raw === 'string') {
        try { raw = JSON.parse(raw); } catch(e) { raw = []; }
      }
      if (!Array.isArray(raw)) raw = [];

      // 防御2: 遍历，将各种格式统一为 {key, value}
      var labels = ['A', 'B', 'C', 'D'];
      for (var i = 0; i < raw.length; i++) {
        var item = raw[i];
        if (item && typeof item === 'object' && !Array.isArray(item)) {
          // 对象格式: {key: "A", value: "xxx"} 或 {label: "A", text: "xxx"}
          var k = (item.key || item.label || '').toString().toUpperCase();
          var v = item.value || item.text || '';
          if (typeof v === 'object') { v = JSON.stringify(v); }
          if (k && labels.indexOf(k) >= 0) {
            opts.push({ key: k, value: String(v) });
          }
        } else if (typeof item === 'string') {
          // 字符串格式: "A. xxx" 或纯文本
          var m = item.match(/^([A-D])[.\、\s]+(.+)/);
          if (m) {
            opts.push({ key: m[1], value: m[2] });
          }
        }
      }

      // 防御3: 补全缺失的A/B/C/D
      var existing = {};
      for (var j = 0; j < opts.length; j++) {
        existing[opts[j].key] = true;
      }
      for (var n = 0; n < labels.length; n++) {
        if (!existing[labels[n]]) {
          opts.push({ key: labels[n], value: '(待补充)' });
        }
      }

      // 只保留A-D，排序
      opts = opts.filter(function(o) { return labels.indexOf(o.key) >= 0; });
      opts.sort(function(a, b) { return a.key.localeCompare(b.key); });
      return opts;
    },
    formattedTime() {
      var m = Math.floor(this.state.seconds / 60);
      var s = this.state.seconds % 60;
      return (m < 10 ? '0' + m : m) + ':' + (s < 10 ? '0' + s : s);
    },
    currentActions() {
      var qid = this.currentQ.question_id;
      return this.state.questionActions[qid] || { favorited: false, hasNote: false, hasMarker: false, markerType: '', markerLabel: '' };
    },
    answeredCount() {
      var questions = this.state.questions;
      var cnt = 0;
      for (var i = 0; i < questions.length; i++) {
        if (this.state.userAnswers[i]) cnt++;
      }
      return cnt;
    },
    unansweredCount() {
      return this.state.questions.length - this.answeredCount;
    },
    favoritedCount() {
      var actions = this.state.questionActions;
      var cnt = 0;
      var questions = this.state.questions;
      for (var i = 0; i < questions.length; i++) {
        var act = actions[questions[i].question_id];
        if (act && act.favorited) cnt++;
      }
      return cnt;
    },
    markedCount() {
      var actions = this.state.questionActions;
      var cnt = 0;
      var questions = this.state.questions;
      for (var i = 0; i < questions.length; i++) {
        var act = actions[questions[i].question_id];
        if (act && act.hasMarker) cnt++;
      }
      return cnt;
    },
    // 答题卡格子索引：交卷后「只看错题」时只保留判错的题
    sheetIndices() {
      var list = [];
      for (var i = 0; i < this.state.questions.length; i++) {
        if (this.state.sheetOnlyWrong && this.sheetStatus(i) !== 'wrong') continue;
        list.push(i);
      }
      return list;
    },
  },
  watch: {
    currentQ: function() {
      this.loadQuestionActions();
      this.ensureGroupMaterial();
    }
  },
  mounted() {
    this.loadQuestions();
  },
  beforeUnmount() {
    if (this.state.timerInterval) clearInterval(this.state.timerInterval);
    // 离开页面立刻存一次草稿：定时器 10s 内关页最多丢 10 秒，这里再收一次尾
    if (this.state.draftTimer) clearInterval(this.state.draftTimer);
    if (!this.state.submitted) this.saveDraft(true);
  },
  methods: {
    // === B4: 复合题材料加载（会话内缓存，切题不重复请求） ===
    ensureGroupMaterial() {
      var q = this.currentQ || {};
      var gid = q.group_id;
      if (!gid) {
        this.state.groupMaterial = '';
        return;
      }
      if (this.state._groupCache[gid]) {
        this.state.groupMaterial = this.state._groupCache[gid];
        return;
      }
      var self = this;
      fetch('/api/questions/group/' + gid)
        .then(function (r) { return r.json(); })
        .then(function (data) {
          if (data && data.group) {
            var html = data.group.shared_content || '';
            self.state._groupCache[gid] = html;
            // 仅当用户仍停留在此题组时更新（防竞态）
            if ((self.currentQ || {}).group_id === gid) {
              self.state.groupMaterial = html;
            }
          }
        })
        .catch(function (e) { console.error('题组材料加载失败:', e); });
    },

    // === 题型判定 ===
    isMultiSelect(q) {
      var t = (q.question_type_detail || '').toLowerCase();
      return t.indexOf('多选') >= 0 || t.indexOf('不定项') >= 0;
    },
    isMultiOptSelected(key) {
      var ans = this.state.userAnswers[this.state.currentIndex];
      if (Array.isArray(ans)) return ans.indexOf(key) >= 0;
      return ans === key;
    },
    getTypeBadgeLabel(type) {
      if (!type) return '';
      var t = type.toString();
      if (t.indexOf('多选') >= 0 || t.indexOf('不定项') >= 0) return '[多选]';
      if (t.indexOf('单选') >= 0 || t.indexOf('选择') >= 0) return '[单选]';
      if (t.indexOf('论述') >= 0 || t.indexOf('论证') >= 0) return '[论述]';
      if (t.indexOf('写作') >= 0 || t.indexOf('作文') >= 0 || t.indexOf('应用文') >= 0) return '[写作]';
      if (t.indexOf('案例') >= 0) return '[案例]';
      if (t.indexOf('简答') >= 0) return '[简答]';
      return '[单选]';
    },
    getTypeBadgeClass(q) {
      var t = (q.question_type_detail || '').toString();
      if (t.indexOf('多选') >= 0 || t.indexOf('不定项') >= 0) return 'type-multi';
      if (t.indexOf('论述') >= 0 || t.indexOf('论证') >= 0) return 'type-discuss';
      if (t.indexOf('写作') >= 0 || t.indexOf('作文') >= 0 || t.indexOf('应用文') >= 0) return 'type-writing';
      if (t.indexOf('案例') >= 0) return 'type-case';
      if (t.indexOf('简答') >= 0) return 'type-essay';
      return 'type-single';
    },
    // === 内容渲染（第9层防线：前端智能重试） ===
    // 题干/选项/解析统一走 renderer：兼容转义 <img>、[IMAGE:]、相对路径与裂图兜底
    renderContent(text) {
      return renderQuestionContent(text);
    },
    setMode(mode) {
      this.state.mode = mode === 'memorize' ? 'memorize' : 'practice';
    },
    // 背题/交卷后判断某个选项是否为正确答案（多选题支持字符串包含）
    isCorrectKey(key) {
      var answer = String((this.currentQ || {}).answer || '').toUpperCase();
      return !!key && answer.indexOf(String(key).toUpperCase()) >= 0;
    },
    getDifficultyLabel(d) {
      var labels = ['', '★', '★★', '★★★', '★★★★', '★★★★★'];
      return labels[d] || '★★★';
    },

    getFetch() {
      return (window.__VTJ_AUTH__ && window.__VTJ_AUTH__.apiFetch)
        ? window.__VTJ_AUTH__.apiFetch
        : function(url, opts) { return fetch(url, opts); };
    },

    // 练习蓝图：练习中心把 {科目/考点/子科目/年份/题型/顺序/题量/时长} 序列化成
    // base64 放在 blueprint 查询参数里，这里解码成对象。
    // 为什么不放 sessionStorage：刷新、复制链接、新标签页都能原样复原同一份练习。
    blueprint() {
      var raw = this.$route.query.blueprint;
      if (!raw) return null;
      try {
        var json = decodeURIComponent(escape(atob(decodeURIComponent(String(raw)))));
        var bp = JSON.parse(json);
        return bp && typeof bp === 'object' ? bp : null;
      } catch (e) {
        console.warn('[蓝图] 解析失败，回退到普通练习参数:', e);
        return null;
      }
    },

    formatClock(seconds) {
      var s = Math.max(0, Math.round(seconds));
      var m = Math.floor(s / 60);
      var r = s % 60;
      return m + ':' + (r < 10 ? '0' + r : r);
    },

    // 蓝图 → 快速练习取题 URL。口径必须与后端 /blueprint 预览一致，
    // 否则会出现"预览 63 题、进来 0 题"。
    buildBlueprintUrl(bp) {
      var params = [];
      var pointIds = Array.isArray(bp.pointIds) ? bp.pointIds.filter(function(x) { return x; }) : [];
      var scIds = Array.isArray(bp.subCategoryIds) ? bp.subCategoryIds : [];
      params.push('limit=' + (bp.count || 20));
      if (pointIds.length) {
        // 按考点练习：只按考点取题。绝不能同时带 subCategoryIds —— 后端看到
        // 子科目列表会走「多子科目联合」分支，把整个子科目的题全端出来，
        // 用户点的是"某一考点"，进来却是整模块。
        params.push('knowledge_point_ids=' + pointIds.join(','));
      } else if (scIds.length) {
        // 按子科目/自定义范围：knowledge_point_ids 只是后端的非空校验占位，
        // 真正生效的是 subCategoryIds。
        params.push('knowledge_point_ids=' + scIds[0]);
        params.push('subCategoryIds=' + scIds.join(','));
      }
      if (bp.subjectId) params.push('subjectId=' + bp.subjectId);
      if (bp.yearRange && String(bp.yearRange) !== '0') params.push('year=' + bp.yearRange);
      if (Array.isArray(bp.types) && bp.types.length) params.push('types=' + bp.types.join(','));
      if (bp.order) params.push('order=' + bp.order);
      return '/api/quick-practice/questions?' + params.join('&');
    },

    // ==== 练习草稿（服务端 practice_draft，30 天 TTL）====
    // 为什么放服务端而不是 localStorage：
    //   1) 一次练习 20~50 题的完整题目对象可达数百 KB，localStorage 5MB 上限而且换设备就读不到；
    //   2) 后端唯一键 (user_id, scope, scope_key) 天然做"同一题型只保留一份"，重进即覆盖；
    //   3) 与续答卷（/api/exams/records/{id}/resume）用两套存储互不干扰：草稿是"还没交卷的快照"。
    draftScope() {
      var q = this.$route.query || {};
      return (q.kpId || q.scId) ? 'type' : 'subject';
    },
    draftKey() {
      var q = this.$route.query || {};
      if (q.blueprint) {
        // 蓝图整串做键：同一份蓝图重复进入能续答，换范围则各自独立
        return 'bp:' + String(q.blueprint).slice(0, 40);
      }
      if (q.kpId) return 'kp:' + q.kpId;
      if (q.scId) return 'sc:' + q.scId;
      return 'sub:' + (q.subject || 'xc') + ':' + (q.subcategory || '');
    },
    async resumeDraft() {
      var self = this;
      try {
        var fetchFn = this.getFetch();
        var url = '/api/practice/draft?scope=' + encodeURIComponent(this.draftScope()) +
          '&scope_key=' + encodeURIComponent(this.draftKey());
        var res = await fetchFn(url, { headers: { 'Content-Type': 'application/json' } });
        if (!res.ok) return false;
        var draft = await res.json();
        // 只接受"完整题目对象"：老草稿存的是题目ID数组，没有题干无法渲染，当作没有草稿
        var qs = (Array.isArray(draft.questions) ? draft.questions : []).filter(function(q) {
          return q && typeof q === 'object' && (q.question_id !== undefined || q.id !== undefined);
        });
        if (!qs.length) return false;
        self.state.questions = qs;
        self.state.userAnswers = (draft.answers && typeof draft.answers === 'object') ? draft.answers : {};
        var cursor = Number(draft.cursor);
        self.state.currentIndex = (cursor >= 0 && cursor < qs.length) ? cursor : 0;
        self.state.resumedFromDraft = true;
        self.state.timerInterval = setInterval(function() { self.state.seconds++; }, 1000);
        self.loadQuestionActions();
        return true;
      } catch (e) {
        console.warn('[草稿] 读取失败:', e);
        return false;
      }
    },
    saveDraft(silent) {
      var self = this;
      if (!self.state.questions.length || self.state.submitted) return;
      var payload = {
        scope: self.draftScope(),
        scope_key: self.draftKey(),
        questions: self.state.questions,
        answers: self.state.userAnswers,
        cursor: self.state.currentIndex,
      };
      var fetchFn = self.getFetch();
      fetchFn('/api/practice/draft', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      }).catch(function(e) {
        if (!silent) console.warn('[草稿] 保存失败:', e);
      });
    },
    // 答题即存：1.5s 防抖，避免多选题连续勾选把接口打爆；
    // 与 10s 定时器、离开页面补存三层配合，任何一层成功都不会丢进度。
    queueDraftSave() {
      var self = this;
      if (self.state._draftDebounce) clearTimeout(self.state._draftDebounce);
      self.state._draftDebounce = setTimeout(function() { self.saveDraft(true); }, 1500);
    },
    clearDraft() {
      var fetchFn = this.getFetch();
      var url = '/api/practice/draft?scope=' + encodeURIComponent(this.draftScope()) +
        '&scope_key=' + encodeURIComponent(this.draftKey());
      fetchFn(url, { method: 'DELETE' }).catch(function() { /* 交卷后清草稿，失败不影响成绩 */ });
    },
    startDraftTimer() {
      var self = this;
      if (self.state.draftTimer) clearInterval(self.state.draftTimer);
      self.state.draftTimer = setInterval(function() { self.saveDraft(true); }, 10000);
    },

    // 前端兜底去重：移除题干内容高度相似的题目（>80%相似度）
    dedupQuestions(questions) {
      if (!questions || questions.length <= 1) return questions || [];
      var seen = [];
      var result = [];
      for (var i = 0; i < questions.length; i++) {
        var q = questions[i];
        var content = q.question_content || q.title || '';
        if (!content.trim()) {
          result.push(q);
          continue;
        }
        // 标准化：去除HTML标签和空白
        var norm = content.replace(/<[^>]+>/g, '').replace(/\s+/g, '').substring(0, 200);
        if (norm.length < 5) {
          result.push(q);
          continue;
        }
        var isDup = false;
        for (var j = 0; j < seen.length; j++) {
          var existNorm = seen[j];
          // 快速长度检查
          var lenRatio = Math.min(norm.length, existNorm.length) / Math.max(norm.length, existNorm.length);
          if (lenRatio < 0.5) continue;
          // 简单相似度：公共字符比例
          var common = 0;
          var shorter = norm.length < existNorm.length ? norm : existNorm;
          var longer = norm.length < existNorm.length ? existNorm : norm;
          for (var k = 0; k < shorter.length; k++) {
            if (longer.indexOf(shorter[k]) >= 0) common++;
          }
          var similarity = common / Math.max(norm.length, existNorm.length);
          if (similarity > 0.8) {
            isDup = true;
            break;
          }
        }
        if (!isDup) {
          seen.push(norm);
          result.push(q);
        }
      }
      return result;
    },

    async loadQuestions() {
      var self = this;
      self.state.loading = true;
      try {
        // === 认证守卫 ===
        if (window.__VTJ_AUTH__ && window.__VTJ_AUTH__.ensureAuth) {
          var isAuthed = await window.__VTJ_AUTH__.ensureAuth();
          if (!isAuthed) {
            self.state.loading = false;
            window.location.href = '/#/login';
            return;
          }
        }
        // 续答入口带 continue=1：优先还原服务端草稿，不再重新抽题
        // （重新抽题会换一批题目，用户上次的答案就全对不上了）
        if (String(self.$route.query.continue || '') === '1' && await self.resumeDraft()) {
          self.startDraftTimer();
          self.state.loading = false;
          return;
        }
        // 重新抽题（继续练习/下一套）时清掉上一轮交卷态，避免成绩条压在新题上
        self.state.submitted = false;
        self.state.score = 0;
        self.state.accuracy = 0;
        self.state.correctCount = 0;
        self.state.wrongCount = 0;
        self.state.resultDetails = [];
        self.state.sheetOnlyWrong = false;
        self.state.showAnswerSheet = false;
        var subject = self.$route.query.subject || 'xc';
        var kpId = self.$route.query.kpId || '';
        // scId=0 是「未分类」虚拟子科目，不能被 || '' 吞掉
        var scIdRaw = self.$route.query.scId;
        var scId = (scIdRaw === undefined || scIdRaw === null) ? '' : String(scIdRaw);
        var count = parseInt(self.$route.query.count || '20', 10);
        var yearRange = self.$route.query.yearRange || '';

        var url;
        var isReviewMode = String(self.$route.query.review || '') === '1';
        self.state.reviewMode = isReviewMode;
        if (isReviewMode) {
          // 艾宾浩斯复习：题目集合由后端排程决定（/api/quick-practice/questions?review=1），
          // 不受练习蓝图/考点参数影响，否则复习会练到队列之外的题。
          var reviewSubjectId = { xc: 1, sl: 2, ga: 3 }[subject] || '';
          url = '/api/quick-practice/questions?knowledge_point_ids=0&review=1&limit=' + count;
          if (reviewSubjectId) url += '&subjectId=' + reviewSubjectId;
        } else {
          var bp = self.blueprint();
          if (bp) {
            // 练习蓝图（练习中心 → 按考点/自定义刷题）：考点、子科目、年份、题型、
            // 顺序全部由蓝图决定，不在 URL 里逐个展开，避免参数爆炸。
            url = self.buildBlueprintUrl(bp);
          } else if (kpId) {
            // 通过考点ID加载题目（快速练习三级分类）
            url = '/api/quick-practice/questions?knowledge_point_ids=' + kpId + '&limit=' + count;
            if (yearRange && yearRange !== '0') {
              url += '&year=' + yearRange;
            }
          } else if (scId !== '') {
            // 通过子科目ID加载题目（自定义刷题）；0 号是未分类虚拟子科目
            var subjectIdMap = { xc: 1, sl: 2, ga: 3 };
            var subjectId = subjectIdMap[subject] || (/^[123]$/.test(subject) ? Number(subject) : '');
            url = '/api/quick-practice/questions?knowledge_point_ids=' + scId + '&limit=' + count + '&bySubCategory=true';
            if (subjectId) {
              url += '&subjectId=' + subjectId;
            }
            if (yearRange && yearRange !== '0') {
              url += '&year=' + yearRange;
            }
          } else {
            // 回退到旧版API
            var subcategory = self.$route.query.subcategory || '';
            url = '/api/questions/exercise/questions?subject=' + subject +
              '&subcategory=' + encodeURIComponent(subcategory) + '&count=' + count;
          }
        }

        // 「下一套优先未做」：把要排除的题追加给后端；复习队列不排除，按到期集合原样出
        if (!isReviewMode && self.state.excludeIds.length) {
          url += (url.indexOf('?') >= 0 ? '&' : '?') + 'excludeIds=' + self.state.excludeIds.join(',');
        }
        var fetchFn = self.getFetch();
        var res = await fetchFn(url, { headers: { 'Content-Type': 'application/json' } });
        if (!res.ok) return;
        var data = await res.json();
        if (data && data.items && data.items.length) {
          // 新API格式 (quick-practice) — 前端兜底去重
          self.state.questions = self.dedupQuestions(data.items);
          self.state.currentIndex = 0;
          self.state.userAnswers = {};
          self.state.questionActions = {};
          if (self.state.timerInterval) clearInterval(self.state.timerInterval);
          self.state.timerInterval = setInterval(function() {
            self.state.seconds++;
          }, 1000);
          self.loadQuestionActions();
        } else if (data && data.questions && data.questions.length) {
          // 旧API格式 — 前端兜底去重
          self.state.questions = self.dedupQuestions(data.questions);
          self.state.currentIndex = 0;
          self.state.userAnswers = {};
          self.state.questionActions = {};
          if (self.state.timerInterval) clearInterval(self.state.timerInterval);
          self.state.timerInterval = setInterval(function() {
            self.state.seconds++;
          }, 1000);
          self.loadQuestionActions();
        } else {
          self.state.questions = [];
        }
        // 从通知中心点具体某题进入时，定位到该题（不改变本轮题集）
        var focusQid = parseInt(self.$route.query.focusQid || '0', 10);
        if (focusQid && self.state.questions.length) {
          var focusIdx = self.state.questions.findIndex(function(q) { return Number(q.question_id) === focusQid; });
          if (focusIdx >= 0) self.state.currentIndex = focusIdx;
        }
      } catch (e) {
        console.warn('加载题目失败:', e);
      } finally {
        // 首题拉取成功才开始自动存草稿：空题库不该产生空草稿
        if (self.state.questions.length && !self.state.submitted) self.startDraftTimer();
        self.state.loading = false;
      }
    },

    async loadQuestionActions() {
      var qid = this.currentQ.question_id;
      if (!qid) return;
      // 如果已加载过则跳过
      if (this.state.questionActions[qid]) return;
      try {
        var fetchFn = this.getFetch();
        var res = await fetchFn(apiBase + '/' + qid + '/actions', {
          headers: { 'Content-Type': 'application/json' }
        });
        if (!res.ok) return;
        var data = await res.json();
        this.state.questionActions[qid] = {
          favorited: data.favorited || false,
          hasNote: data.note ? data.note.has_note : false,
          noteText: data.note ? data.note.note_text : '',
          hasMarker: data.marker ? data.marker.has_marker : false,
          markerType: data.marker ? data.marker.marker_type : '',
          markerLabel: data.marker ? data.marker.marker_label : '',
        };
      } catch (e) {
        console.warn('加载操作状态失败:', e);
      }
    },

    selectAnswer(key) {
      // 多选题由v-model数组自动管理，单选直接赋值
      var q = this.currentQ;
      if (this.isMultiSelect(q)) {
        var ans = this.state.userAnswers[this.state.currentIndex] || [];
        if (!Array.isArray(ans)) ans = [];
        var idx = ans.indexOf(key);
        if (idx >= 0) { ans.splice(idx, 1); }
        else { ans.push(key); }
        this.state.userAnswers[this.state.currentIndex] = ans;
      } else {
        this.state.userAnswers[this.state.currentIndex] = key;
      }
      this.queueDraftSave();
    },
    prevQuestion() {
      if (this.state.currentIndex > 0) this.state.currentIndex--;
    },
    nextQuestion() {
      if (this.state.currentIndex < this.state.questions.length - 1) {
        this.state.currentIndex++;
      }
    },

    // ========== 答题卡 ==========
    toggleAnswerSheet() {
      this.state.showAnswerSheet = !this.state.showAnswerSheet;
    },
    // 交卷后的单题判定：right / wrong / ''（未交卷或主观题）
    sheetStatus(idx) {
      if (!this.state.submitted) return '';
      var d = this.state.resultDetails[idx];
      if (!d || d.is_subjective || d.is_correct === null || d.is_correct === undefined) return '';
      return d.is_correct ? 'right' : 'wrong';
    },
    jumpToQuestion(idx) {
      this.state.currentIndex = idx;
      this.state.showAnswerSheet = false;
    },

    // ========== 收藏 ==========
    async toggleFavorite() {
      var qid = this.currentQ.question_id;
      if (!qid) return;
      try {
        var fetchFn = this.getFetch();
        var res = await fetchFn(apiBase + '/' + qid + '/favorite', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({})
        });
        if (!res.ok) return;
        var data = await res.json();
        // 更新本地状态
        if (!this.state.questionActions[qid]) {
          this.state.questionActions[qid] = { favorited: false, hasNote: false, hasMarker: false, markerType: '', markerLabel: '' };
        }
        this.state.questionActions[qid].favorited = data.favorited;
      } catch (e) {
        console.warn('收藏操作失败:', e);
      }
    },

    // ========== 笔记 ==========
    openNoteEditor() {
      var qid = this.currentQ.question_id;
      var act = this.state.questionActions[qid] || {};
      this.state.showNoteEditor = true;
      this.state.noteText = act.noteText || '';
    },
    closeNoteEditor() {
      this.state.showNoteEditor = false;
      this.state.noteText = '';
    },
    async saveNote() {
      var qid = this.currentQ.question_id;
      if (!qid || !this.state.noteText.trim()) return;
      try {
        var fetchFn = this.getFetch();
        var res = await fetchFn(apiBase + '/' + qid + '/note', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ note_text: this.state.noteText.trim() })
        });
        if (!res.ok) return;
        if (!this.state.questionActions[qid]) {
          this.state.questionActions[qid] = { favorited: false, hasNote: false, hasMarker: false, markerType: '', markerLabel: '' };
        }
        this.state.questionActions[qid].hasNote = true;
        this.state.questionActions[qid].noteText = this.state.noteText.trim();
        this.state.showNoteEditor = false;
        this.state.noteText = '';
      } catch (e) {
        console.warn('保存笔记失败:', e);
      }
    },
    async deleteNote() {
      var qid = this.currentQ.question_id;
      if (!qid) return;
      try {
        var fetchFn = this.getFetch();
        var res = await fetchFn(apiBase + '/' + qid + '/note', {
          method: 'DELETE',
          headers: { 'Content-Type': 'application/json' }
        });
        if (!res.ok) return;
        if (this.state.questionActions[qid]) {
          this.state.questionActions[qid].hasNote = false;
          this.state.questionActions[qid].noteText = '';
        }
        this.state.showNoteEditor = false;
        this.state.noteText = '';
      } catch (e) {
        console.warn('删除笔记失败:', e);
      }
    },

    // ========== 标记 ==========
    openMarkerPopup() {
      this.state.showMarkerPopup = true;
    },
    closeMarkerPopup() {
      this.state.showMarkerPopup = false;
    },
    async setMarker(type, label) {
      var qid = this.currentQ.question_id;
      if (!qid) return;
      try {
        var fetchFn = this.getFetch();
        var res = await fetchFn(apiBase + '/' + qid + '/marker', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ marker_type: type, marker_label: label })
        });
        if (!res.ok) return;
        if (!this.state.questionActions[qid]) {
          this.state.questionActions[qid] = { favorited: false, hasNote: false, hasMarker: false, markerType: '', markerLabel: '' };
        }
        this.state.questionActions[qid].hasMarker = true;
        this.state.questionActions[qid].markerType = type;
        this.state.questionActions[qid].markerLabel = label;
        this.state.showMarkerPopup = false;
      } catch (e) {
        console.warn('设置标记失败:', e);
      }
    },
    async removeMarker() {
      var qid = this.currentQ.question_id;
      if (!qid) return;
      try {
        var fetchFn = this.getFetch();
        var res = await fetchFn(apiBase + '/' + qid + '/marker', {
          method: 'DELETE',
          headers: { 'Content-Type': 'application/json' }
        });
        if (!res.ok) return;
        if (this.state.questionActions[qid]) {
          this.state.questionActions[qid].hasMarker = false;
          this.state.questionActions[qid].markerType = '';
          this.state.questionActions[qid].markerLabel = '';
        }
        this.state.showMarkerPopup = false;
      } catch (e) {
        console.warn('取消标记失败:', e);
      }
    },

    collectWrongAnswers(details) {
      // 对答错的题目异步收录到错题集 (fire-and-forget)
      var self = this;
      var subjectMap = { xc: 1, sl: 2, ga: 3 };
      var routeSubject = self.$route.query.subject || 'xc';
      var subjectId = subjectMap[routeSubject] || null;

      details.forEach(function(d) {
        // P1-6: 主观题不自动判分（is_correct=null），不收录为错题
        if (d.is_correct === false && d.question_id) {
          var fetchFn = self.getFetch();
          fetchFn('/api/wrong-questions/collect', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              question_id: d.question_id,
              subject_id: subjectId,
              is_correct: false
            })
          }).catch(function() { /* 静默 — 后端practice.py已做兜底收录 */ });
        }
      });
    },

    async submitPracticeRecords(details) {
      try {
        var self = this;
        var fetchFn = this.getFetch();
        // 从路由参数映射 subject_id
        var subjectMap = { xc: 1, sl: 2, ga: 3 };
        var routeSubject = self.$route.query.subject || 'xc';
        var subjectId = subjectMap[routeSubject] || null;

        var records = details.map(function(d) {
          return {
            question_id: d.question_id,
            subject_id: subjectId,
            is_correct: d.is_correct,
            user_answer: d.user_answer,
            time_spent: Math.round((self.state.seconds || 0) / (self.state.questions.length || 1)),
            source: '快速练习'
          };
        });

        // 练习蓝图的考点信息随交卷回传：「练习记录」按考点归类靠它。
        // 不回传时后端只能按题目主考点兜底（往往落到「其他（未细分）」）。
        var bp = self.blueprint();
        // 记录展示统一为「科目 · 知识点/考点」：后端只存 scope_name 字符串，
        // 不带科目时练习记录会退化成「政治理论」而看不出属于行测还是公专。
        var subjectText = { xc: '行测', sl: '申论', ga: '公专', 1: '行测', 2: '申论', 3: '公专' }[routeSubject] || '练习';
        var withSubject = function(label) {
          var text = String(label || '').trim();
          if (!text) return subjectText;
          return text.indexOf(subjectText) === 0 ? text : subjectText + ' · ' + text;
        };
        var scope = null;
        if (bp) {
          var pointIds = Array.isArray(bp.pointIds) ? bp.pointIds : [];
          var scIds = Array.isArray(bp.subCategoryIds) ? bp.subCategoryIds : [];
          if (pointIds.length) {
            scope = {
              type: 'point',
              id: pointIds[0],
              name: withSubject(bp.label || '考点练习'),
              sub_category_id: scIds[0] || null
            };
          } else if (scIds.length) {
            scope = {
              type: 'sub_category',
              id: scIds[0],
              name: withSubject(bp.label || '子科目练习'),
              sub_category_id: scIds[0]
            };
          }
        }

        var res = await fetchFn('/api/practice/batch-record', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ records: records, scope: scope })
        });

        if (!res.ok) {
          var errText = '';
          try { var errData = await res.json(); errText = errData.detail || errData.message || ''; } catch(e) {}
          return { success: false, error: '提交失败(HTTP ' + res.status + '): ' + (errText || '请检查网络连接') };
        }
        var data = await res.json();
        console.log('练习记录提交成功: ' + data.count + ' 条');
        return { success: true, count: data.count };
      } catch (e) {
        console.warn('提交练习记录失败:', e);
        return { success: false, error: '网络连接失败，请检查网络后重试' };
      }
    },

    /**
     * 把复习结果回写排程：POST /api/review/{question_id}/grade（result 1 对 0 错）。
     * 逐题发是因为后端按题更新 stability/next_due_at；失败不阻塞交卷流程。
     */
    async submitReviewGrades(details) {
      var fetchFn = this.getFetch();
      var objective = (details || []).filter(function(d) { return d.is_subjective !== true; });
      for (var i = 0; i < objective.length; i++) {
        var d = objective[i];
        try {
          await fetchFn('/api/review/' + d.question_id + '/grade', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ result: d.is_correct ? 1 : 0 }),
          });
        } catch (e) {
          // 单题回写失败不影响其他题：下次进入复习队列时该题仍是待复习
        }
      }
    },

    async handleSubmit() {
      var unanswered = 0;
      var questions = this.state.questions;
      for (var i = 0; i < questions.length; i++) {
        var ans = this.state.userAnswers[i];
        if (questions[i].is_subjective) {
          if (!ans || !String(ans).trim()) unanswered++;
        } else if (!ans) {
          unanswered++;
        }
      }
      if (unanswered > 0) {
        if (!confirm('还有 ' + unanswered + ' 道题未作答，确定交卷吗？')) return;
      }
      var correct = 0;
      var wrong = 0;
      var objectiveTotal = 0;
      var details = [];
      for (var j = 0; j < questions.length; j++) {
        var q = questions[j];
        var rawAns = this.state.userAnswers[j];
        // P1-6: 主观题不自动判分，不计入正确/错误，也不进错题集
        if (q.is_subjective) {
          var text = typeof rawAns === 'string' ? rawAns.trim() : '';
          details.push({
            question_id: q.question_id,
            question_content: q.question_content,
            options: [],
            user_answer: text || '未答',
            correct_answer: q.answer || '',
            is_correct: null,
            is_subjective: true,
            answer_analysis: q.answer_analysis || '',
            question_type_detail: q.question_type_detail || '主观题',
            difficulty: q.difficulty || 3,
          });
          continue;
        }
        objectiveTotal++;
        var userAns;
        if (Array.isArray(rawAns)) {
          userAns = rawAns.length ? rawAns.sort().join('') : '未答';
        } else {
          userAns = rawAns || '未答';
        }
        var correctAns = q.answer || '';
        // 多选题/数组答案：排序后比较字母串
        var isCorrect;
        if (Array.isArray(rawAns) && correctAns.length > 1) {
          var sortedUser = rawAns.slice().sort().join('');
          var sortedCorrect = correctAns.split('').sort().join('');
          isCorrect = sortedUser === sortedCorrect;
        } else {
          isCorrect = userAns === correctAns;
        }
        if (isCorrect) correct++; else wrong++;
        details.push({
          question_id: q.question_id,
          question_content: q.question_content,
          options: q.options,
          user_answer: userAns,
          correct_answer: correctAns,
          is_correct: isCorrect,
          is_subjective: false,
          answer_analysis: q.answer_analysis || '',
          question_type_detail: q.question_type_detail || '选择题',
          difficulty: q.difficulty || 3,
        });
      }
      // 得分分母只计客观题；全为主观题时记 0 分，避免除零
      var score = objectiveTotal ? Math.round((correct / objectiveTotal) * 100) : 0;
      var result = {
        total: questions.length,
        correct: correct,
        wrong: wrong,
        score: score,
        time: this.state.seconds,
        details: details,
        subject: this.$route.query.subject,
        subcategory: this.$route.query.subcategory,
      };
      sessionStorage.setItem('exercise_result', JSON.stringify(result));

      // 提交练习记录到后端 (await 确保完成后再跳转)
      var submitResult = await this.submitPracticeRecords(details);
      if (!submitResult.success) {
        alert('练习记录提交失败: ' + (submitResult.error || '未知错误') + '\n\n答题结果已保存，返回后可重试提交。');
      }

      // 复习模式：把每题的作答结果回写给艾宾浩斯排程（决定下一档间隔）
      if (this.state.reviewMode) this.submitReviewGrades(details);

      // 自动收录错题（fire-and-forget，不阻塞跳转）
      this.collectWrongAnswers(details);

      if (this.state.timerInterval) clearInterval(this.state.timerInterval);
      if (this.state.draftTimer) clearInterval(this.state.draftTimer);
      // 交卷后草稿即失效：留着会让"继续答题"把人带回已交卷的卷子
      this.clearDraft();
      this.state.submitted = true;
      this.state.score = score;
      this.state.correctCount = correct;
      this.state.wrongCount = wrong;
      this.state.accuracy = objectiveTotal ? Math.round((correct / objectiveTotal) * 100) : 0;
      this.state.resultDetails = details;
      this.state.showAnswerSheet = false;
      this.$nextTick(function () {
        window.scrollTo({ top: 0, behavior: 'smooth' });
      });
    },
    redrawSet(excludeIds) {
      var self = this;
      self.state.excludeIds = Array.isArray(excludeIds) ? excludeIds.filter(function(x) { return !!x; }) : [];
      self.state.round += 1;
      self.state.currentIndex = 0;
      self.state.userAnswers = {};
      self.state.questionActions = {};
      self.state.seconds = 0;
      self.state.showAnswerSheet = false;
      self.state.sheetOnlyWrong = false;
      if (self.state.timerInterval) clearInterval(self.state.timerInterval);
      if (self.state.draftTimer) clearInterval(self.state.draftTimer);
      self.state.timerInterval = null;
      self.state.draftTimer = null;
      self.clearDraft();
      self.loadQuestions();
    },
    // 继续练习：同范围换一批新题，排除本轮全部题
    continuePractice() {
      this.redrawSet(this.state.questions.map(function(q) { return q.question_id; }));
    },
    // 下一套：优先未做，只排除本轮做对的题；错题允许重现，符合「错题要再见一次」
    nextSet() {
      var wrong = {};
      (this.state.resultDetails || []).forEach(function(d) {
        if (d && d.is_correct === false) wrong[d.question_id] = true;
      });
      this.redrawSet(this.state.questions
        .filter(function(q) { return !wrong[q.question_id]; })
        .map(function(q) { return q.question_id; }));
    },
    backToBank() {
      if (this.state.timerInterval) clearInterval(this.state.timerInterval);
      // 题库页在 VTJ 动态路由 /page/question_bank；'/' 在学生端是首页
      this.$router.push('/page/question_bank');
    },
    handleBack() {
      this.backToBank();
    },
  },
});
</script>

 <style scoped>
.exercise-page {
  min-height: 100vh;
  background: linear-gradient(180deg, #f8f9fc 0%, #f1f3f8 100%);
  font-family: 'Noto Sans SC', 'PingFang SC', 'Microsoft YaHei', sans-serif;
  padding-bottom: 40px;
}
/* 顶部导航 */
.ex-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 16px 32px;
  background: linear-gradient(135deg, #0a1628 0%, #12233f 30%, #1a2a4a 100%);
  border-bottom: 2px solid rgba(200,22,30,0.25);
  box-shadow: 0 2px 10px rgba(0,0,0,0.3);
}
.ex-back-btn {
  display: flex;
  align-items: center;
  gap: 6px;
  background: rgba(255,255,255,0.08);
  border: 1px solid rgba(255,255,255,0.12);
  border-radius: 8px;
  color: #cfd8e3;
  padding: 8px 16px;
  font-size: 13px;
  cursor: pointer;
  transition: all 0.3s;
}
.ex-back-btn:hover { background: rgba(200,22,30,0.15); color: #fff; }
.ex-title { display: flex; align-items: center; gap: 12px; }
.ex-subject-tag {
  background: rgba(200,22,30,0.2);
  color: #e8384f;
  padding: 4px 14px;
  border-radius: 6px;
  font-size: 14px;
  font-weight: 700;
}
.ex-subcat-name { color: #ffffff; font-size: 16px; font-weight: 600; }
.ex-header-right { display: flex; align-items: center; gap: 16px; }
/* 答题卡按钮 */
.ex-answer-sheet-btn {
  display: flex;
  align-items: center;
  gap: 6px;
  background: rgba(255,255,255,0.1);
  border: 1px solid rgba(255,255,255,0.15);
  border-radius: 8px;
  color: #cfd8e3;
  padding: 8px 14px;
  font-size: 13px;
  cursor: pointer;
  transition: all 0.3s;
  font-weight: 500;
}
.ex-answer-sheet-btn:hover { background: rgba(200,22,30,0.2); color: #fff; border-color: rgba(200,22,30,0.4); }
.ex-timer {
  display: flex;
  align-items: center;
  gap: 8px;
  color: #8899aa;
  font-size: 18px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}
/* 超时：只换色提醒，不改变交互（用户仍可继续作答/交卷） */
.ex-timer.is-overtime { color: #ff8a8a; }
/* 加载 */
.ex-loading {
  display: flex;
  flex-direction: column;
  align-items: center;
  padding: 80px;
  color: #8899aa;
  gap: 16px;
}
.loading-spinner {
  width: 40px;
  height: 40px;
  border: 3px solid rgba(200,22,30,0.15);
  border-top: 3px solid #c41e3a;
  border-radius: 50%;
  animation: spin 0.8s linear infinite;
}
@keyframes spin { to { transform: rotate(360deg); } }
.ex-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  padding: 80px 32px;
  text-align: center;
}
.ex-empty h3 { color: #1a2b5f; margin: 16px 0 8px; font-size: 20px; }
.ex-empty p { color: #8899aa; margin-bottom: 24px; }
/* 进度条 */
.ex-progress-bar {
  max-width: 1380px;
  margin: 20px auto 8px;
  height: 4px;
  background: rgba(200,22,30,0.08);
  border-radius: 2px;
  overflow: hidden;
}
.progress-fill {
  height: 100%;
  background: linear-gradient(90deg, #c41e3a 0%, #e8384f 100%);
  border-radius: 2px;  transition: width 0.4s ease;
}
.ex-progress-label {
  max-width: 1380px;
  margin: 0 auto 16px;
  text-align: center;
  font-size: 20px;
  color: #8899aa;
}
/* 题目卡片 */
.ex-question-card {
  max-width: 1380px;
  margin: 0 auto;
  background: #ffffff;
  border-radius: 16px;
  padding: 28px 32px;
  box-shadow: 0 2px 20px #1a2b5f0f;
  border: 1px solid rgba(26,43,95,0.06);
  border-left: 4px solid #c41e3a;
}
.ex-q-header {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 18px;
  padding-bottom: 14px;
  border-bottom: 1px solid #f0f1f5;
  flex-wrap: wrap;
}
.ex-q-num {
  font-size: 16px;
  font-weight: 700;
  color: #c41e3a;
}
.ex-q-difficulty {
  font-size: 16px;
  color: #f5a623;
  letter-spacing: 2px;
}
/* 题型徽章 */
.ex-q-type-badge {
  font-size: 17px;
  padding: 4px 14px;
  border-radius: 8px;
  font-weight: 700;
  display: inline-block;
}
.type-single { background: #eff6ff; color: #3b82f6; }
.type-multi  { background: #fef3c7; color: #d97706; }
.type-discuss { background: #f5f3ff; color: #7c3aed; }
.type-writing { background: #ecfdf5; color: #059669; }
.type-case { background: #fef2f2; color: #dc2626; }
.type-essay { background: #f5f3ff; color: #7c3aed; }
/* 图片 */
.ex-q-content :deep(img.q-img),
.opt-value :deep(img.q-img) {
  max-width: 100%; max-height: 300px;
  display: block; margin: 10px auto; border-radius: 8px;
}
/* checkbox样式 */
.ex-checkbox {
  width: 18px; height: 18px;
  accent-color: #c41e3a; flex-shrink: 0;
  cursor: pointer;
}
/* 操作按钮组 */
.ex-q-actions {
  display: flex;
  align-items: center;
  gap: 4px;
  margin-left: auto;
}
.ex-action-btn {
  display: flex;
  align-items: center;
  gap: 4px;
  background: transparent;
  border: 1px solid transparent;
  border-radius: 6px;
  color: #8899aa;
  padding: 6px 10px;
  font-size: 16px;
  cursor: pointer;
  transition: all 0.2s;
  white-space: nowrap;
}
.ex-action-btn:hover { background: rgba(26,43,95,0.04); border-color: #e0e4ec; color: #555876; }
.ex-action-btn.action-active {
  border-color: rgba(26,43,95,0.08);
  background: rgba(26,43,95,0.03);
}
.ex-group-material {
  margin-bottom: 16px;
  border: 1px solid #d8e3f3;
  border-radius: 8px;
  background: #f5f8fd;
  overflow: hidden
}
.ex-material-toggle {
  width: 100%;
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 10px 14px;
  background: #eaf1fb;
  border: none;
  cursor: pointer;
  font-size: 14px;
  color: #2c5aa0;
  font-weight: 600
}
.material-arrow { font-size: 12px }
.ex-material-body {
  padding: 12px 14px;
  font-size: 15px;
  line-height: 1.8;
  color: #33375a;
  word-break: break-word
}
.ex-q-content {
  font-size: 16px;
  line-height: 1.8;
  color: #33375a;
  margin-bottom: 24px;
  word-break: break-word;
}
/* 选项 */
.ex-options {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.ex-option {
  display: flex;
  align-items: flex-start;
  gap: 14px;
  padding: 14px 18px;
  border: 1.5px solid #e8ecf2;
  border-radius: 12px;
  cursor: pointer;
  transition: all 0.25s;
  background: #fafbfd;
}
.ex-option:hover { border-color: rgba(200,22,30,0.3); background: #fef5f6; }
.opt-selected {
  border-color: #c41e3a;
  background: linear-gradient(135deg, rgba(200,22,30,0.06) 0%, rgba(200,22,30,0.02) 100%);
  box-shadow: 0 0 0 3px rgba(200,22,30,0.12);
}
.opt-key {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  border-radius: 50%;
  background: rgba(26,43,95,0.06);
  color: #1a2b5f;
  font-weight: 700;
  font-size: 14px;
  flex-shrink: 0;
  transition: all 0.25s;
}
.opt-selected .opt-key {
  background: #c41e3a;
  color: #ffffff;
}
.opt-value {
  font-size: 15px;
  color: #555876;
  line-height: 1.6;
  padding-top: 4px;
}
/* ===== P1-6: 主观题作答区 ===== */
.ex-subjective {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.ex-subjective-meta {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 8px 20px;
  padding: 10px 14px;
  background: #f8f9fc;
  border: 1px solid #e8ecf2;
  border-radius: 10px;
  font-size: 14px;
  line-height: 1.7;
  color: #555876;
  word-break: break-word;
}
.ex-subjective-score { color: #c41e3a; font-weight: 700; flex-shrink: 0; }
.ex-subjective-req { flex: 1; min-width: 200px; }
.ex-subjective-req strong { color: #1a2b5f; }
.ex-subjective-input {
  width: 100%;
  box-sizing: border-box;
  resize: vertical;
  border: 1.5px solid #e8ecf2;
  border-radius: 12px;
  padding: 14px 16px;
  font-size: 15px;
  line-height: 1.8;
  color: #33375a;
  font-family: inherit;
  background: #fafbfd;
  outline: none;
  transition: border-color 0.2s, background 0.2s;
}
.ex-subjective-input:focus { border-color: #c41e3a; background: #ffffff; }
.ex-subjective-count { text-align: right; font-size: 13px; color: #8899aa; }
/* 底部操作 */
.ex-actions {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 20px;
  max-width: 1380px;
  margin: 28px auto 0;
  padding: 20px 32px;
  background: #ffffff;
  border-radius: 16px;
  box-shadow: 0 2px 20px rgba(26,43,95,0.04);
  border: 1px solid rgba(26,43,95,0.04);
}
.btn-ex-outline {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 12px 24px;
  border: 1.5px solid rgba(26,43,95,0.15);
  border-radius: 10px;
  background: transparent;
  color: #1a2b5f;
  font-size: 14px;
  font-weight: 600;
  cursor: pointer;
  transition: all 0.3s;
}
.btn-ex-outline:hover:not(:disabled) { background: rgba(26,43,95,0.04); border-color: rgba(26,43,95,0.3); }
.btn-ex-outline:disabled { opacity: 0.35; cursor: not-allowed; }
.btn-ex-primary {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 12px 28px;
  border: none;
  border-radius: 10px;
  background: linear-gradient(135deg, #0a1628 0%, #1a2a4a 100%);
  color: #ffffff;
  font-size: 14px;
  font-weight: 600;
  cursor: pointer;
  transition: all 0.3s;
}
.btn-ex-primary:hover { box-shadow: 0 4px 16px rgba(10,22,40,0.3); transform: translateY(-1px); }
.btn-ex-submit {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 12px 28px;
  border: none;
  border-radius: 10px;
  background: linear-gradient(135deg, #c41e3a 0%, #e8384f 100%);
  color: #ffffff;
  font-size: 14px;
  font-weight: 700;
  cursor: pointer;
  transition: all 0.3s;
}
.btn-ex-submit:hover { box-shadow: 0 4px 16px rgba(200,22,30,0.4); transform: translateY(-1px); }
.ex-dot-nav {
  display: flex;
  gap: 6px;
  flex: 1;
  justify-content: center;
}
.dot {
  width: 10px;
  height: 10px;
  border-radius: 50%;
  background: #e0e4ec;
  cursor: pointer;
  transition: all 0.3s;
}
.dot-done { background: #8899aa; }
.dot-active { background: #c41e3a; width: 28px; border-radius: 5px; }

/* ========== 弹窗通用 ========== */
.ex-sheet-overlay {
  position: fixed;
  top: 0; left: 0; right: 0; bottom: 0;
  background: rgba(0,0,0,0.5);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 1000;
  animation: fadeIn 0.2s ease;
}
@keyframes fadeIn { from { opacity: 0; } to { opacity: 1; } }

/* ========== 答题卡面板 ========== */
.ex-sheet-panel {
  background: #ffffff;
  border-radius: 16px;
  padding: 28px 32px;
  width: 520px;
  max-width: 90vw;
  max-height: 80vh;
  overflow-y: auto;
  box-shadow: 0 8px 40px rgba(0,0,0,0.2);
  animation: slideUp 0.25s ease;
}
@keyframes slideUp { from { transform: translateY(20px); opacity: 0; } to { transform: translateY(0); opacity: 1; } }
.ex-sheet-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 20px;
  padding-bottom: 16px;
  border-bottom: 1px solid #f0f1f5;
}
.ex-sheet-header h3 { font-size: 18px; color: #1a2b5f; margin: 0; }
.ex-sheet-close {
  background: none; border: none;
  font-size: 24px; color: #8899aa;
  cursor: pointer; padding: 0 4px;
  line-height: 1;
}
.ex-sheet-close:hover { color: #c41e3a; }
.sheet-head { align-items: flex-start; }
.sheet-headline { display: flex; align-items: baseline; gap: 10px; flex-wrap: wrap; }
.sheet-progress { font-size: 12px; color: #8899aa; }
/* 统计改独立一行并允许换行，避免 390px 下标题/标签被挤成竖排 */
.sheet-stats-row { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 14px; }
.sheet-stat {
  font-size: 12px;
  color: #8899aa;
  background: #f8f9fc;
  padding: 5px 10px;
  border-radius: 8px;
  white-space: nowrap;
}
.sheet-stat b { color: #1a2b5f; margin-left: 2px; }
.sheet-stat.is-answered b { color: #1a2b5f; }
.sheet-legend {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px;
  margin-bottom: 16px;
  padding: 10px 12px;
  background: #f8f9fc;
  border-radius: 10px;
}
.legend-item { display: inline-flex; align-items: center; gap: 5px; font-size: 12px; color: #555876; }
.legend-dot { width: 8px; height: 8px; border-radius: 50%; display: inline-block; }
.legend-dot.is-right { background: #2e9d57; }
.legend-dot.is-wrong { background: #d64545; }
.legend-dot.is-answered { background: #2563eb; }
.legend-dot.is-blank { background: #d5dae4; }
.sheet-filter {
  margin-left: auto;
  padding: 5px 12px;
  font-size: 12px;
  color: #c41e3a;
  background: #ffffff;
  border: 1px solid rgba(196,30,58,0.35);
  border-radius: 999px;
  cursor: pointer;
  transition: all 0.2s;
}
.sheet-filter.is-active { background: #c41e3a; color: #ffffff; border-color: #c41e3a; }
.sheet-filter:focus-visible { outline: 2px solid #c41e3a; outline-offset: 2px; }
.sheet-empty { margin: 8px 0 0; padding: 24px 0; text-align: center; font-size: 13px; color: #8899aa; }
/* 答题卡网格 */
.ex-sheet-grid {
  display: grid;
  grid-template-columns: repeat(5, 1fr);
  gap: 10px;
}
.ex-sheet-cell {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: 10px 4px;
  border-radius: 10px;
  background: #f8f9fc;
  border: 2px solid transparent;
  cursor: pointer;
  transition: all 0.2s;
  position: relative;
  min-height: 52px;
}
.ex-sheet-cell:hover { border-color: #c41e3a; background: #fef5f6; }
.cell-current { border-color: #c41e3a; background: rgba(200,22,30,0.06); box-shadow: 0 0 0 2px rgba(200,22,30,0.15); }
.cell-answered { background: #eef2ff; border-color: #c7d2fe; }
.cell-answered.cell-current { border-color: #c41e3a; background: rgba(200,22,30,0.06); }
.cell-right { background: #e8f5e9; border-color: #a5d6a7; }
.cell-wrong { background: #fdeaea; border-color: #f3b4b4; }
.cell-current.cell-right { border-color: #2e9d57; }
.cell-current.cell-wrong { border-color: #d64545; }
.cell-fav::after {
  content: '★';
  position: absolute;
  top: 1px;
  right: 4px;
  font-size: 8px;
  color: #f5a623;
}
.cell-marked::before {
  content: '';
  position: absolute;
  top: 3px;
  left: 4px;
  width: 6px;
  height: 6px;
  background: #e8384f;
  border-radius: 50%;
}
.cell-num {
  font-size: 14px;
  font-weight: 700;
  color: #1a2b5f;
}
.cell-mark { font-size: 13px; font-weight: 700; line-height: 1; margin-top: 3px; }
.cell-right .cell-mark { color: #2e9d57; }
.cell-wrong .cell-mark { color: #d64545; }
.cell-dot { color: #b8c2d0; font-size: 14px; line-height: 1; margin-top: 3px; }
.cell-answered .cell-dot { width: 5px; height: 5px; border-radius: 50%; background: #5b7bd5; font-size: 0; margin-top: 6px; }
.cell-dot.is-empty { background: none; }

/* ========== 笔记面板 ========== */
.ex-note-panel {
  background: #ffffff;
  border-radius: 16px;
  padding: 28px 32px;
  width: 500px;
  max-width: 90vw;
  box-shadow: 0 8px 40px rgba(0,0,0,0.2);
  animation: slideUp 0.25s ease;
}
.ex-note-textarea {
  width: 100%;
  border: 1.5px solid #e8ecf2;
  border-radius: 10px;
  padding: 14px 16px;
  font-size: 14px;
  line-height: 1.7;
  color: #33375a;
  resize: vertical;
  font-family: inherit;
  outline: none;
  transition: border-color 0.2s;
  box-sizing: border-box;
}
.ex-note-textarea:focus { border-color: #4a90d9; }
.ex-note-actions {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
  margin-top: 16px;
}

/* ========== 标记面板 ========== */
.ex-marker-panel {
  background: #ffffff;
  border-radius: 16px;
  padding: 28px 32px;
  width: 440px;
  max-width: 90vw;
  box-shadow: 0 8px 40px rgba(0,0,0,0.2);
  animation: slideUp 0.25s ease;
}
.ex-marker-grid {
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin-bottom: 12px;
}
.ex-marker-option {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 12px 16px;
  border: 1.5px solid #e8ecf2;
  border-radius: 10px;
  background: #fafbfd;
  cursor: pointer;
  transition: all 0.2s;
  font-size: 14px;
  color: #555876;
}
.ex-marker-option:hover { border-color: rgba(200,22,30,0.3); background: #fef5f6; }
.marker-active {
  border-color: #c41e3a;
  background: linear-gradient(135deg, rgba(200,22,30,0.06) 0%, rgba(200,22,30,0.02) 100%);
  color: #c41e3a;
  font-weight: 600;
}
.marker-icon { font-size: 18px; }
.marker-label { font-size: 14px; }
.marker-remove {
  display: block;
  margin: 12px auto 0;
  padding: 6px 20px !important;
}

/* ===== 做题 / 背题模式（2026-10-29） ===== */
.ex-mode-switch {
  display: inline-flex;
  padding: 3px;
  border-radius: 8px;
  background: rgba(255, 255, 255, 0.1);
  border: 1px solid rgba(255, 255, 255, 0.14);
}
.ex-mode-btn {
  border: 0;
  background: transparent;
  color: #b9c6d8;
  padding: 6px 14px;
  font-size: 13px;
  border-radius: 6px;
  cursor: pointer;
  transition: all 0.2s;
}
.ex-mode-btn.active { background: #c41e3a; color: #fff; font-weight: 600; }
.ex-mode-btn:focus-visible { outline: 2px solid #fff; outline-offset: 2px; }
.ex-live-stats { margin-left: 12px; color: #64748b; font-size: 13px; }
.ex-result-bar {
  max-width: 1380px;
  margin: 0 auto 16px;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px 28px;
  padding: 14px 20px;
  background: #fff;
  border: 1px solid #e6ebf2;
  border-left: 4px solid #c41e3a;
  border-radius: 10px;
  box-shadow: 0 2px 10px rgba(15, 35, 70, 0.06);
}
.ex-result-item { display: flex; align-items: baseline; gap: 6px; font-size: 14px; color: #64748b; }
.ex-result-item b { color: #1a2b5f; font-size: 18px; }
.ex-result-item b.ok { color: #059669; }
.ex-result-item b.fail { color: #dc2626; }
.ex-result-actions { margin-left: auto; display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.ex-result-actions .btn-ex-outline,
.ex-result-actions .btn-ex-primary { margin-left: 0; }
/* 答案与解析面板：直接跟随当前题 */
.ex-answer-panel {
  margin-top: 18px;
  padding: 16px 18px;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 10px;
}
.ex-answer-head { display: flex; align-items: center; flex-wrap: wrap; gap: 10px; margin-bottom: 12px; }
.ex-answer-badge {
  padding: 2px 10px;
  border-radius: 999px;
  background: #e8f0fb;
  color: #1a3c6d;
  font-size: 12px;
  font-weight: 600;
}
.ex-answer-line { font-size: 15px; color: #475569; }
.ex-answer-line strong { color: #059669; font-size: 17px; }
.ex-reference { margin-bottom: 12px; }
.ex-analysis-title { font-size: 14px; font-weight: 700; color: #1a3c6d; margin-bottom: 8px; }
.ex-analysis-body { font-size: 15px; line-height: 1.85; color: #334155; word-break: break-word; }
.ex-analysis-body img,
.ex-analysis-body table { max-width: 100%; height: auto; }
.ex-analysis-body :deep(img) { max-width: 100%; height: auto; margin: 8px 0; border-radius: 6px; }
.ex-analysis-empty { font-size: 14px; color: #94a3b8; }
.opt-correct { border-color: #10b981 !important; background: #ecfdf5 !important; }
.opt-correct .opt-key { background: #10b981 !important; color: #fff !important; }
.opt-wrong { border-color: #ef4444 !important; background: #fef2f2 !important; }
.opt-wrong .opt-key { background: #ef4444 !important; color: #fff !important; }
@media (max-width: 720px) {
  .ex-mode-switch { order: -1; }
  .ex-live-stats { width: 100%; margin-left: 0; text-align: center; }
  .ex-result-bar { margin: 0 12px 12px; gap: 8px 16px; }
  .ex-result-item b { font-size: 16px; }
  .ex-result-actions { width: 100%; margin-left: 0; }
  .ex-result-actions .btn-ex-outline,
  .ex-result-actions .btn-ex-primary { flex: 1 1 0; justify-content: center; white-space: nowrap; }
}

/* ===== 手机端答题页（2026-11-14）：头部原为单行 justify-between，
   窄屏下每个按钮被压成竖排文字，故整体换行重排 ===== */
@media (max-width: 700px) {
  .exercise-page { padding-bottom: 24px; }
  .ex-header {
    flex-wrap: wrap;
    row-gap: 8px;
    padding: 10px 12px;
  }
  /* 返回按钮只留箭头，避免 4 个汉字占满一行 */
  .ex-back-btn { padding: 7px 10px; font-size: 12px; }
  .ex-back-btn span { display: none; }
  .ex-title { gap: 8px; min-width: 0; }
  .ex-subject-tag { font-size: 12px; padding: 3px 8px; }
  .ex-subcat-name {
    font-size: 13px;
    max-width: 180px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  /* 第二行整宽：模式切换 / 答题卡 / 计时器平分，不再被压扁 */
  .ex-header-right {
    width: 100%;
    gap: 8px;
    flex-wrap: nowrap;
    justify-content: space-between;
  }
  .ex-mode-switch { order: 0; flex: 0 0 auto; }
  .ex-mode-btn { padding: 6px 10px; font-size: 12px; }
  .ex-answer-sheet-btn { padding: 7px 10px; font-size: 12px; flex: 0 0 auto; }
  .ex-answer-sheet-btn span { display: none; }
  .ex-timer { font-size: 15px; margin-left: auto; }

  .ex-progress-bar { margin: 10px 12px 6px; }
  .ex-progress-label { margin: 0 12px 10px; font-size: 13px; }
  .ex-result-bar { margin: 0 12px 12px; padding: 12px 14px; }
  .ex-question-card {
    margin: 0 12px;
    padding: 16px 14px;
    border-radius: 12px;
  }
  .ex-q-header { gap: 8px; margin-bottom: 12px; padding-bottom: 10px; }
  .ex-q-num { font-size: 14px; }
  .ex-q-type-badge { font-size: 13px; padding: 3px 9px; }
  .ex-q-difficulty { font-size: 13px; letter-spacing: 1px; }
  .ex-q-content { font-size: 15px; line-height: 1.85; }
  .ex-options { gap: 10px; }
  .ex-option { padding: 12px; gap: 10px; font-size: 14px; }
  .ex-answer-panel { padding: 14px; }
  .ex-analysis-body { font-size: 14px; }

  /* 底部操作栏：三个按钮原本固定 padding 不换行，390px 下「交卷」被挤出屏幕 */
  .ex-actions {
    flex-wrap: wrap;
    gap: 10px;
    margin: 16px 12px 0;
    padding: 12px;
    border-radius: 12px;
  }
  .ex-actions .btn-ex-outline,
  .ex-actions .btn-ex-primary,
  .ex-actions .btn-ex-submit {
    flex: 1 1 0;
    justify-content: center;
    padding: 11px 12px;
    font-size: 13px;
    white-space: nowrap;
  }
  /* 圆点导航在手机上不可点准，改用头部「答题卡」按钮 */
  .ex-dot-nav { display: none; }

  /* 答题卡：手机端占满宽度，统计/图例各自成行，标题不再竖排 */
  .ex-sheet-panel {
    width: calc(100vw - 24px);
    max-width: none;
    max-height: 86vh;
    padding: 18px 14px;
    border-radius: 14px;
  }
  .ex-sheet-header.sheet-head { margin-bottom: 12px; padding-bottom: 10px; }
  .ex-sheet-header h3 { font-size: 17px; }
  .sheet-progress { font-size: 11px; }
  .sheet-stats-row { gap: 6px; margin-bottom: 12px; }
  .sheet-stat { padding: 4px 8px; font-size: 11px; }
  .sheet-legend { gap: 8px 10px; padding: 8px 10px; margin-bottom: 12px; }
  .legend-item { font-size: 11px; }
  .sheet-filter { margin-left: 0; }
  .ex-sheet-grid { gap: 8px; }
  .ex-sheet-cell { min-height: 46px; padding: 8px 2px; border-radius: 8px; }
}
</style>
