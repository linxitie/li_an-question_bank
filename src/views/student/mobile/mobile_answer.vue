<template>
  <div class="page">
    <header class="topbar">
      <button class="back-btn" @click="goBack" aria-label="返回">←</button>
      <div class="progress-text">{{ currentIndex + 1 }} / {{ questions.length }}</div>
      <!-- 整卷考试倒计时（剩余秒数来自后端 `/resume`，前端只每秒递减；到 0 自动交卷） -->
      <div
        v-if="isPaperMode && remainingSeconds !== null"
        class="timer"
        :class="{ warn: remainingSeconds <= 300 }"
      >{{ timerText }}</div>
      <button
        class="sheet-btn"
        :class="{ active: sheetOpen }"
        @click="sheetOpen = !sheetOpen"
        aria-label="答题卡"
      >答题卡</button>
    </header>

    <!-- 做题进度条：直观展示整体完成度 -->
    <div class="progress-bar" role="progressbar" :aria-valuenow="progressPercent" aria-valuemin="0" aria-valuemax="100">
      <div class="progress-bar-inner" :style="{ width: progressPercent + '%' }"></div>
    </div>

    <!-- 交卷后就地汇总（原独立结果页已删除） -->
    <div v-if="examSubmitted && examSummary" class="exam-summary">
      <div class="exam-summary-main">
        <b class="exam-score">{{ examSummary.score }}</b>
        <span class="exam-score-max">/ {{ examSummary.max }} 分</span>
        <span class="exam-rate">正确率 {{ examSummary.rate }}%</span>
      </div>
      <div class="exam-summary-sub">正确 {{ examSummary.correct }} · 错误 {{ examSummary.wrong }} · 用时 {{ examSummary.timeText }}</div>
      <div class="exam-summary-actions">
        <button class="sum-btn ghost" @click="continuePractice">继续练习</button>
        <button class="sum-btn" @click="retakePaper">再来一组</button>
        <button class="sum-btn ghost" @click="backToBank">返回题库</button>
      </div>
    </div>

    <!-- 答题卡面板 -->
    <div v-if="sheetOpen" class="sheet-mask" @click="sheetOpen = false">
      <div class="sheet-panel" @click.stop>
        <div class="sheet-title">答题卡<span class="sheet-close" @click="sheetOpen = false">✕</span></div>
        <div class="sheet-grid">
          <button
            v-for="(q, i) in questions"
            :key="i"
            class="sheet-cell"
            :class="{
              current: i === currentIndex,
              done: isAnsweredAt(i),
              'cell-right': examSubmitted && detailOf(q) && detailOf(q).is_correct,
              'cell-wrong': examSubmitted && detailOf(q) && !detailOf(q).is_correct
            }"
            @click="jumpTo(i)"
          >
            <span class="sheet-num">{{ i + 1 }}</span>
            <span v-if="examSubmitted && detailOf(q) && detailOf(q).is_correct" class="sheet-mark">✓</span>
            <span v-else-if="examSubmitted && detailOf(q) && !detailOf(q).is_correct" class="sheet-mark">✕</span>
            <span v-else-if="!examSubmitted && isAnsweredAt(i)" class="sheet-dot"></span>
            <span v-else class="sheet-dot is-empty"></span>
          </button>
        </div>
        <div class="sheet-legend">
          <span v-if="examSubmitted">✓ 正确 · ✕ 错误 · · 未答 · 红框当前题</span>
          <span v-else>· 已答 · 未答 · 红框当前题</span>
        </div>
      </div>
    </div>

    <div v-if="fetchError" class="empty">{{ fetchError }}</div>
    <div v-else-if="!questions.length && !loading" class="empty">暂无题目</div>
    <div v-if="loading" class="empty">加载中...</div>

    <main v-else class="body">
      <!-- 模式切换：做题模式延后显示答案，记背模式立即显示。
           整卷考试（paper_id 模式）不显示：考试中不能泄露模式概念 -->
      <div v-if="!isPaperMode" class="mode-switch">
        <button
          class="mode-btn"
          :class="{ active: mode === 'practice' }"
          @click="mode = 'practice'"
        >做题模式</button>
        <button
          class="mode-btn"
          :class="{ active: mode === 'memorize' }"
          @click="mode = 'memorize'"
        >记背模式</button>
      </div>
      <!-- 复合题共享材料（可折叠） -->
      <div v-if="groupInfo && groupInfo.shared_content" class="group-material-card">
        <div class="group-material-header" @click="groupCollapsed = !groupCollapsed">
          <span class="group-material-title">📖 {{ groupInfo.title || '题组材料' }}</span>
          <span class="group-material-toggle">{{ groupCollapsed ? '展开 ▾' : '收起 ▴' }}</span>
        </div>
        <div v-if="!groupCollapsed" class="group-material-content" v-html="renderQuestionContent(groupInfo.shared_content)"></div>
      </div>
      <!-- 题目 -->
      <div class="q-card">
        <div class="q-type">{{ typeLine }}</div>
        <div class="q-content" v-html="renderQuestionContent(current.question_content, { stripInlineOption: true })"></div>
        <div v-if="current.requirements" class="q-requirements" style="margin:6px 0;padding:6px 10px;background:#f7f8fa;border-radius:6px;color:#666;font-size:13px;line-height:1.6;">
          <strong style="color:#333;">题目要求：</strong><span v-html="renderQuestionContent(current.requirements)"></span>
        </div>
      </div>

      <!-- 选项（主观题不渲染选项） -->
      <div v-if="!current.is_subjective" class="options">
        <div
          v-for="(opt, idx) in current.options"
          :key="idx"
          :class="['option', optionClass(idx)]"
          @click="toggleOption(idx)"
        >
          <span class="opt-letter">{{ letters[idx] }}</span>
          <span class="opt-text" v-html="renderQuestionContent(opt)"></span>
        </div>
      </div>

      <!-- P1-6: 主观题作答区（题目要求已在上方 q-requirements 展示，此处不重复） -->
      <div v-else class="subjective-card">
        <div v-if="current.score !== null && current.score !== undefined && current.score !== ''" class="subjective-score">
          分值：{{ current.score }} 分
        </div>
        <textarea
          v-model="subjectiveAnswer"
          class="subjective-input"
          rows="10"
          placeholder="请在此作答..."
        ></textarea>
        <div class="subjective-count">已写 {{ subjectiveWordCount }} 字</div>
      </div>

      <!-- 交卷后：服务端判分结果就地展示 -->
      <div v-if="examSubmitted && detailOf(current)" class="result" :class="{ correct: detailOf(current).is_correct }">
        <div class="result-title">{{ detailOf(current).is_correct ? '✅ 回答正确' : '❌ 回答错误' }}</div>
        <div class="result-answer">
          你的答案：{{ detailOf(current).student_answer || '未作答' }}
          <span v-if="!detailOf(current).is_correct">　正确答案：{{ detailOf(current).correct_answer || '—' }}</span>
        </div>
        <div class="result-analysis" v-html="renderQuestionContent(detailOf(current).answer_analysis || '暂无解析')"></div>
      </div>

      <!-- 判分结果：仅在记背模式或全部答完后显示；主观题不自动判分 -->
      <div v-if="!examSubmitted && showResult && !current.is_subjective" class="result" :class="{ correct: isCorrect }">
        <div class="result-title">{{ isCorrect ? '✅ 回答正确' : '❌ 回答错误' }}</div>
        <div v-if="!isCorrect" class="result-answer">正确答案：{{ current.answer }}</div>
        <div class="result-analysis" v-html="renderQuestionContent(current.answer_analysis || '暂无解析')"></div>
      </div>
      <div v-if="!examSubmitted && showResult && current.is_subjective" class="result result-subjective">
        <div class="result-title">📝 主观题已作答，等待人工评分</div>
      </div>
      <!-- 全部答完后的统一成绩汇总（练习模式本地判分；整卷考试由服务端评分，交卷后跳结果页） -->
      <div v-if="allFinished && !isPaperMode" class="summary">
        <div class="summary-title">🎉 全部完成</div>
        <div class="summary-body">共 {{ questions.length }} 题（客观题 {{ objectiveCount }} 题），正确 {{ correctCount }} 题，正确率 {{ summaryRate }}%</div>
      </div>
    </main>

    <!-- 连续作答 + 末尾统一交卷：取消逐题「提交答案」 -->
    <footer class="action-bar" v-if="questions.length">
      <template v-if="examSubmitted">
        <button class="prev-btn" @click="prevQuestion" :disabled="currentIndex === 0">上一题</button>
        <button class="next-btn" @click="nextQuestion" :disabled="currentIndex >= questions.length - 1">下一题</button>
        <button class="submit-btn" @click="backToBank">返回题库</button>
      </template>
      <template v-else>
        <button
          class="prev-btn"
          :class="{ 'has-record': prevAnswered }"
          @click="prevQuestion"
          :disabled="currentIndex === 0"
        ><span v-if="prevAnswered" class="prev-dot"></span>上一题</button>
        <button class="next-btn" @click="nextQuestion" :disabled="currentIndex >= questions.length - 1">下一题</button>
        <button
          class="submit-btn"
          @click="submitAll"
          :disabled="isPaperMode ? submitting : !allFinished"
        >{{ isPaperMode ? (submitting ? '交卷中…' : '交卷') : '交卷' }}</button>
      </template>
    </footer>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted, watch } from 'vue';
import { useRouter, useRoute } from 'vue-router';
import { renderQuestionContent } from '@/utils/questionRender';

const router = useRouter();
const route = useRoute();

// ===== 整卷考试模式（2026-11-09，用户立项）=====
// 同一份组件承担两种入口，靠 `paper_id` 参数分流：
//   · 练习：`/mobile/answer?knowledge_point_ids=…`（原有逻辑，本地判分、答后看解析）
//   · 整卷考试：`/mobile/answer?paper_id=5`（开考 → 作答 → 交卷 → 服务端评分 → 结果页）
// 为什么不新建页面：路由条数是门禁基线（L6/L7 105 条），新增路由要改基线；
// 且题干渲染、选项交互、答题卡、主观题输入都能直接复用。
const paperId = computed(() => Number(route.query.paper_id || 0) || 0);
const isPaperMode = computed(() => paperId.value > 0);
const paperInfo = ref<any>(null);   // { paper_name, duration, total_score, question_count }
const recordId = ref(0);            // 开考返回的 exam_record.record_id
const submitting = ref(false);
const examSubmitted = ref(false);
const examSummary = ref<any>(null);
const resultMap = ref<Record<number, any>>({});
// 剩余秒数：来自 `GET /records/{id}/resume`（后端按 start_time + duration 算），null=不限时
const remainingSeconds = ref<number | null>(null);
let timerId: number | null = null;
let saveTimerId: number | null = null;

const timerText = computed(() => {
  const s = remainingSeconds.value;
  if (s === null) return '';
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = s % 60;
  const mm = h > 0 ? String(m).padStart(2, '0') : String(m);
  return `${h > 0 ? h + ':' : ''}${mm}:${String(sec).padStart(2, '0')}`;
});

const stopTimer = () => {
  if (timerId !== null) {
    window.clearInterval(timerId);
    timerId = null;
  }
};

const startTimer = () => {
  stopTimer();
  if (remainingSeconds.value === null) return;
  timerId = window.setInterval(() => {
    if (remainingSeconds.value === null) return;
    remainingSeconds.value = Math.max(0, remainingSeconds.value - 1);
    if (remainingSeconds.value === 0) {
      stopTimer();
      // 时间到：不再询问，直接交卷（拖下去只会被后端判迟交）
      void submitPaperExam({ auto: true });
    }
  }, 1000);
};

const questions = ref<{ options?: string[]; [key: string]: any }[]>([]);
const currentIndex = ref(0);
const loading = ref(false);
// 出题失败原因（用于把 422 等后端校验错误显式呈现，避免静默空白）
const fetchError = ref('');
const letters = ['A', 'B', 'C', 'D', 'E', 'F', 'G', 'H'];
// P1-2: 复合题共享材料（逐题模式下，当前题的题组材料）
const groupInfo = ref<any>(null);
const groupCollapsed = ref(false);

// ===== 答题模式与进度 =====
// 做题模式：答完全部题目后才统一显示答案与解析，避免逐题泄露答案
// 记背模式：每题提交后立即显示答案与解析，用于快速记忆复习
const mode = ref<'practice' | 'memorize'>('practice');
// 答题卡是否展开
const sheetOpen = ref(false);
// 逐题作答记录，索引即题号，用于答题卡标记与「是否全部完成」判定。
// 元素由 boolean 升级为对象：既要记「是否作答」，也要记「选了什么」和
// 「是否正确」。此前只存 boolean，导致切题回来无法回填选择痕迹。
type AnswerRec = { selected: number[]; correct: boolean; reported: boolean; seconds: number };
const answersRecord = ref<Array<AnswerRec | null>>([]);
// P1-6: 主观题作答文本与上报幂等标记（索引即题号）
const subjectiveAnswers = ref<Record<number, string>>({});
const subjectiveReported = ref<Record<number, boolean>>({});

// 某一题是否已作答：客观题看 answersRecord，主观题看是否有非空文本
const isAnsweredAt = (i: number) =>
  !!answersRecord.value[i] || !!String(subjectiveAnswers.value[i] || '').trim();

// 当前题的选择态 / 作答态 / 对错全部由 answersRecord 派生。
// 这样切题时无需手动重置，也就不会再出现「状态与记录不一致」。
const selectedOptions = computed<number[]>(
  () => answersRecord.value[currentIndex.value]?.selected ?? []
);
const answered = computed(() => isAnsweredAt(currentIndex.value));
const isCorrect = computed(() => !!answersRecord.value[currentIndex.value]?.correct);

// P1-6: 主观题作答文本（切题自动保留）
const subjectiveAnswer = computed<string>({
  get: () => subjectiveAnswers.value[currentIndex.value] || '',
  set: (val: string) => {
    subjectiveAnswers.value[currentIndex.value] = val;
  }
});
// 字数统计：非空白字符数
const subjectiveWordCount = computed(() => (subjectiveAnswer.value || '').replace(/\s/g, '').length);

// 整体完成进度百分比
const progressPercent = computed(() => {
  if (!questions.value.length) return 0;
  const done = questions.value.filter((_, i) => isAnsweredAt(i)).length;
  return Math.round((done / questions.value.length) * 100);
});

// 是否所有题目都已作答
const allFinished = computed(() => {
  if (!questions.value.length) return false;
  return questions.value.every((_, i) => isAnsweredAt(i));
});

// 当前题是否为末题。末题作答后立即展示答案与解析，
// 无需用户再点「交卷」—— 此前必须全部答完才显示，导致最后一题
// 明明已作答却看不到对错，用户以为没生效。
const isLastQuestion = computed(
  () => questions.value.length > 0 && currentIndex.value === questions.value.length - 1
);

// 上一题是否已作答：用于「上一题」按钮的状态高亮，
// 让用户切回上一题前就能看出那一题做过。
const prevAnswered = computed(() => {
  const i = currentIndex.value - 1;
  return i >= 0 && isAnsweredAt(i);
});

// 答案与解析是否应当显示：记背模式立即显示；做题模式在末题或全部答完时显示。
// 整卷考试（paper_id 模式）**一律不显示**：考试中泄露答案等于作弊通道。
const showResult = computed(
  () =>
    !isPaperMode.value &&
    answered.value &&
    (mode.value === 'memorize' || allFinished.value || isLastQuestion.value)
);

// 最终答对题数：直接由逐题记录派生（主观题不自动判分，只计客观题）
const correctCount = computed(
  () => answersRecord.value.filter((r) => !!r && r.correct).length
);
// 客观题总数：正确率分母，避免把主观题算进自动判分
const objectiveCount = computed(
  () => questions.value.filter((q: any) => !q.is_subjective).length
);
// 最终正确率（仅客观题）
const summaryRate = computed(() => {
  if (!objectiveCount.value) return 0;
  return Math.round((correctCount.value / objectiveCount.value) * 100);
});

// 从答题卡跳转到指定题号。
// 关键修复：此前这里把 selectedOptions 清空并置 answered=false，
// 等于把用户已作答的题当成未作答 —— 即「已答题回看无选择痕迹」的根因。
// 现在 selectedOptions/answered 由 answersRecord 派生，切题无需任何重置。
const jumpTo = (idx: number) => {
  if (idx < 0 || idx >= questions.value.length) return;
  currentIndex.value = idx;
  sheetOpen.value = false;
};

const current = computed<{ options?: string[]; [key: string]: any }>(() => questions.value[currentIndex.value] || {});

// 题型行：`type_label` 与 `question_type_detail` 两段拼接，**去重**后再拼。
// 为什么：整卷考试接口只给一个 type_name（如「单选题」），两段都填会显示成
// 「单选题 · 单选题」；去重后保持练习模式的原样（两段不同则仍用「·」分隔）。
const typeLine = computed(() => {
  const a = String(current.value.type_label || '').trim();
  const b = String(current.value.question_type_detail || '').trim();
  if (a && b && a !== b) return `${a} · ${b}`;
  return a || b || '单选题';
});

// P1-2: 切题时加载当前题的题组材料
watch(current, (q: any) => {
  groupInfo.value = null;
  groupCollapsed.value = false;
  if (q && q.group_id) {
    const auth = (window as any).__VTJ_AUTH__;
    auth.apiFetch('/api/questions/group/' + q.group_id)
      .then(function(r: any) { return r.json(); })
      .then(function(d: any) {
        if (!d) return;
        if (d.group) groupInfo.value = d.group;
        // 复合题小题的「题目要求」：题组聚合的 members[] 是权威来源。
        // 出题接口逐题返回 requirements，但历史题组存在成员行未回写的记录；
        // 这里只在本地为空时补齐，绝不覆盖已有值。只改数据、不动布局，
        // 手机 / 平板的一屏适配与底部 Tab 不受影响。
        const members = d.members || [];
        members.forEach(function(m: any) {
          if (m.question_id == null) return;
          const reqText = normalizeRequirements(m.requirements);
          if (!reqText) return;
          for (let i = 0; i < questions.value.length; i++) {
            const t = questions.value[i];
            if (!t.group_id || String(t.group_id) !== String(q.group_id)) continue;
            if (String(t.question_id) === String(m.question_id) && !normalizeRequirements(t.requirements)) {
              t.requirements = reqText;
            }
          }
        });
      })
      .catch(function() { /* 静默：材料加载失败不影响答题 */ });
  }
});

// 提前离开时兜底上报，避免用户没点交卷就退出导致练习记录全部丢失
const goBack = async () => {
  await flushPending();
  if (window.history.length > 1) router.back();
  else router.push('/mobile/home');
};

const isMulti = computed(() => (current.value.question_type_detail || '') === '多选题');

const optionClass = (idx: number) => {
  const isPicked = selectedOptions.value.includes(idx);
  // 未到显示时机（做题模式且尚未全部答完）时只显示选中态，避免逐题泄露对错
  if (!showResult.value) {
    return { selected: isPicked };
  }
  const letter = letters[idx];
  const isRight = (current.value.answer || '').includes(letter);
  return {
    selected: isPicked,
    correct: isRight,
    wrong: isPicked && !isRight
  };
};

// 答案归一化：兼容 "A" / "ABC" / "A,C" 等多种后端写法
const normalizeAnswer = (v: any) =>
  String(v || '').replace(/[^A-H]/g, '').toUpperCase().split('').sort().join('');

const gradeSelection = (selected: number[]) =>
  selected.map((i) => letters[i]).sort().join('');

// 连续作答：选中即记录，无需再点「提交答案」。
// 记背模式在这一刻即可显示答案解析 —— showResult 是派生值，无需额外状态。
const toggleOption = (idx: number) => {
  if (examSubmitted.value) return;
  const prev = answersRecord.value[currentIndex.value]?.selected ?? [];
  let next: number[];
  if (isMulti.value) {
    next = prev.includes(idx) ? prev.filter((i) => i !== idx) : [...prev, idx];
  } else {
    next = [idx];
  }
  answersRecord.value[currentIndex.value] = {
    selected: next,
    correct: gradeSelection(next) === normalizeAnswer(current.value.answer),
    reported: false,
    // 每次切换选项都会重建本条记录，必须把已累计的停留时长带过去，
    // 否则用户在多选题上来回勾选就会把耗时清零。
    seconds: answersRecord.value[currentIndex.value]?.seconds ?? 0
  };
};

// ===== 逐题停留时长 =====
// 用户反馈「学习时长不对」的根因：此前手机端上报体里根本没有 time_spent，
// 后端 `payload.get('time_spent', 0)` 一律兜底为 0，于是手机端产生的
// 练习记录时长恒为 0（电脑端 exercise.vue 有上报，所以只有手机端不对）。
//
// 这里按「进入题目的时刻 → 离开题目的时刻」累计，逐题落到 answersRecord[i].seconds，
// 切题时统一结算。用 watch(currentIndex) 作为唯一钩子，可同时覆盖
// nextQuestion / prevQuestion / jumpTo 三条切题路径，不会漏记。
const qEnterAt = ref<number>(Date.now());

/** 把当前题已停留的秒数结算进 answersRecord，然后重置计时起点 */
function accumulateTime() {
  const i = currentIndex.value;
  const spent = Math.round((Date.now() - qEnterAt.value) / 1000);
  const rec = answersRecord.value[i];
  // 该题尚未作答（记录还没建）时不写入 —— 等作答时再从 0 起算，
  // 避免「看过但没答」的题也计入时长。
  if (rec) rec.seconds = (rec.seconds || 0) + Math.max(0, spent);
  qEnterAt.value = Date.now();
}

// 切题即结算上一题。immediate 不加：首屏进入时还没有停留时长可言。
watch(currentIndex, () => accumulateTime());

/**
 * 选项归一化为纯文本数组。
 *
 * 背景：后端 option_utils.normalize_options 返回的是 [{key,value}] 对象数组，
 * 直接把对象丢给 renderQuestionContent 会被字符串清洗吞为空，
 * 表现为「选项内容与图片被吞没」。
 * 同时兼容 JSON 字符串与纯字符串数组两种历史格式。
 *
 * 注意：选项字母已由模板 letters[idx] 独立渲染，
 * 因此这里只取文本值，不再拼接 "A. " 前缀，避免出现「A A. xxx」。
 */
const normalizeOptionsForDisplay = (raw: any): string[] => {
  let opts: any = raw;
  if (typeof opts === 'string') {
    const t = opts.trim();
    if (!t) return [];
    try {
      opts = JSON.parse(t);
    } catch {
      opts = [t];
    }
  }
  if (!Array.isArray(opts)) return [];
return opts.map((o: any) => {
    if (o == null) return '';
    let s: string;
    if (typeof o === 'string') {
      s = o;
    } else if (typeof o === 'object') {
      s = String(o.value ?? o.text ?? o.label ?? '');
    } else {
      s = String(o);
    }
    // 后端 value 往往自带「A.」前缀，而模板已用 letters[idx] 单独渲染字母，
    // 不剥离会显示成「A A. xxx」的重复前缀。
    // 只剥离明确的「字母 + 分隔符」开头，保守处理避免误伤正文。
    return s.replace(/^\s*[A-Ha-h]\s*[.、．)）:：]\s*/, '').trim();
  });
};

// ===== 「题目要求」归一（手机 / 平板共用）=====
// 后端 requirements 为 Text 列，可能是单字符串，也可能是 JSON 数组
// （申论常有多条采分点依据，导入管线两形态都写过库）。
// 模板的渲染位 v-html="renderQuestionContent(current.requirements)" 只消费
// 字符串：数组直接传进去会被 String() 成 "a,b,c" 的粘合文本且换行全丢。
// 这里把两形态统一成以 \n 拼接的单一字符串，内容语义不改写。
const normalizeRequirements = (raw: any): string => {
  if (!raw) return '';
  if (typeof raw === 'string') return raw.trim();
  if (Array.isArray(raw)) {
    return raw
      .map((r) => String(r == null ? '' : r).trim())
      .filter((s) => !!s)
      .join('\n');
  }
  return String(raw);
};

const fetchQuestions = async () => {
  // 整卷考试走另一条链路（开考 → 取题），不碰练习模式的本地判分
  if (isPaperMode.value) return fetchPaperExam();
  loading.value = true;
  try {
    const auth = (window as any).__VTJ_AUTH__;
    const knowledgePointIds = route.query.knowledge_point_ids as string | undefined;
    // 混合练习：子科目层入口传 bySubCategory=true，后端会把该 ID 当作子科目 ID
    // 并自动展开为该子科目下全部考点（quick_practice.py:234-239）。
    // 缺失该参数会导致后端按考点 ID 查询，查不到任何题目。
    const bySubCategory = route.query.bySubCategory === 'true';
    // 0 号「未分类」必须带 subjectId，否则后端无法在三科之间收窄范围
    const subjectId = route.query.subjectId as string | undefined;
    let list: any[] = [];
    if (knowledgePointIds) {
      // 练习页三科目下钻进入：按知识点取题
      // 后端 quick_practice.get_practice_questions 的必填参数名为 knowledge_point_ids，
      // 参数名不符会触发 422 并导致题目恒为空，故此处必须与后端契约严格一致。
      const qs = new URLSearchParams();
      qs.set('knowledge_point_ids', knowledgePointIds);
      qs.set('limit', '20');
      if (bySubCategory) qs.set('bySubCategory', 'true');
      if (bySubCategory && subjectId) qs.set('subjectId', subjectId);
      const res = await auth.apiFetch(`/api/quick-practice/questions?${qs.toString()}`);
      const data = await res.json();
      if (res.status === 422) {
        // 可见化失败原因，避免静默空白
        console.warn('[mobile_answer] quick-practice 出题失败 422:', data);
        fetchError.value = data?.detail || '练习题目加载失败，请返回重试';
      } else if (res.ok && data.error) {
        // 后端对空/非法 ID 返回 200 + error 文案，同样需要显式呈现
        console.warn('[mobile_answer] quick-practice 返回 error:', data.error);
        fetchError.value = data.message || data.error;
      } else {
        fetchError.value = '';
      }
      list = data.items || [];
    } else {
      // 兜底：随机取题
      const res = await auth.apiFetch('/api/questions/random?count=10');
      const data = await res.json();
      list = data.questions || [];
    }
    if (list.length) {
      // 统一归一化选项，保证模板拿到的是纯文本数组
      questions.value = list.map((q: any) => ({
        ...q,
        options: normalizeOptionsForDisplay(q.options),
        // 「题目要求」归一为单一字符串（string/array 两形态收口）
        requirements: normalizeRequirements(q.requirements)
      }));
      // P1-6: 换一批题时清空主观题作答与上报标记，避免跨套题的脏数据
      subjectiveAnswers.value = {};
      subjectiveReported.value = {};
    }
  } catch (e) {
    console.error('获取题目失败:', e);
  } finally {
    loading.value = false;
  }
};

// ===== 末尾统一上报 =====
// 用 reported 标记做幂等：交卷与提前退出都可能触发，重复调用不会
// 重复计入练习记录，也不会重复收录错题。
const flushPending = async () => {
  const auth = (window as any).__VTJ_AUTH__;
  if (!auth) return;
  // 先结算当前题的停留时长。切题钩子只在切题时触发，而交卷/退出时
  // 往往还停在某一题上（尤其是最后一题），不补这一次结算就会丢掉它。
  accumulateTime();
  const tasks: Array<Promise<any>> = [];
  questions.value.forEach((q: any, i: number) => {
    const rec = answersRecord.value[i];
    if (!rec || rec.reported || !rec.selected.length) return;
    rec.reported = true;
    tasks.push(
      auth.apiFetch('/api/practice/record', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          question_id: q.question_id,
          subject_id: q.subject_id,
          is_correct: rec.correct,
          user_answer: gradeSelection(rec.selected),
          // 学习时长（秒）。此前手机端漏报该字段，后端一律兜底为 0，
          // 导致手机端记录的时长恒为 0、「学习时长」统计失真。
          time_spent: rec.seconds || 0,
          source: '随机练习'
        })
      })
    );
  });
  // P1-6: 主观题按文本上报，is_correct 传 null（不自动判分，待人工评分）
  questions.value.forEach((q: any, i: number) => {
    if (!q.is_subjective) return;
    const text = String(subjectiveAnswers.value[i] || '').trim();
    if (!text || subjectiveReported.value[i]) return;
    subjectiveReported.value[i] = true;
    const rec = answersRecord.value[i];
    tasks.push(
      auth.apiFetch('/api/practice/record', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          question_id: q.question_id,
          subject_id: q.subject_id,
          is_correct: null,
          user_answer: text,
          time_spent: rec?.seconds || 0,
          source: '随机练习'
        })
      })
    );
  });
  if (!tasks.length) return;
  // 单题上报失败不应中断整卷结算
  const results = await Promise.allSettled(tasks);
  const failed = results.filter((r) => r.status === 'rejected').length;
  if (failed) console.error('有', failed, '题的练习记录上报失败');
};

const submitAll = async () => {
  if (isPaperMode.value) return submitPaperExam();
  if (!allFinished.value) {
    // 未全部作答：定位到第一道未作答的题，避免用户误以为已交卷
    const idx = questions.value.findIndex((_, i) => !isAnsweredAt(i));
    if (idx >= 0) currentIndex.value = idx;
    return;
  }
  await flushPending();
  goBack();
};

const prevQuestion = () => {
  if (currentIndex.value > 0) currentIndex.value--;
};

const nextQuestion = () => {
  if (currentIndex.value < questions.value.length - 1) currentIndex.value++;
};

// ===== 整卷考试：开考 + 断点续答 + 倒计时 =====
// 三条现成链路直接复用，不新增接口：
//   POST /api/exams/{paper_id}/start            → 过考试闸，**幂等复用**未完成记录
//   GET  /api/exams/records/{record_id}/resume  → 题目 + 已保存答案 + remaining_seconds
//   GET  /api/exams/{paper_id}/questions        → resume 不可用时的兜底取题
const fetchPaperExam = async () => {
  loading.value = true;
  fetchError.value = '';
  try {
    const auth = (window as any).__VTJ_AUTH__;
    const startRes = await auth.apiFetch(`/api/exams/${paperId.value}/start`, { method: 'POST' });
    const startJson = await startRes.json().catch(() => ({}));
    if (!startRes.ok) {
      // 后端的 400 文案就是给学生看的人话（"考试已关闭…" / "还没到开始时间…"）
      fetchError.value = startJson?.detail || startJson?.message || '这场考试暂时不能开始';
      return;
    }
    const startData = startJson?.data ?? startJson;
    recordId.value = Number(startData?.record_id || 0);

    // 断点续答优先：start 会复用未完成记录，resume 会带回"上次选了什么 + 还剩多少秒"。
    // 跨设备也成立（答案存在 exam_answer_detail，不靠 localStorage）。
    let source: any = null;
    if (recordId.value) {
      const rRes = await auth.apiFetch(`/api/exams/records/${recordId.value}/resume`);
      if (rRes.ok) source = await rRes.json().catch(() => null);
      // 409 = 记录已完成（点"再考一次"时会新建记录，正常不会走到这里）
    }
    if (!source || !(source.questions || []).length) {
      const qRes = await auth.apiFetch(`/api/exams/${paperId.value}/questions`);
      const qJson = await qRes.json().catch(() => ({}));
      if (!qRes.ok) {
        fetchError.value = qJson?.detail || '题目加载失败，请返回重试';
        return;
      }
      source = qJson;
    }

    paperInfo.value = source;
    const list = (source?.questions || []) as any[];
    questions.value = list.map((q: any) => ({
      question_id: q.question_id,
      question_content: q.question_content,
      // 考试接口的 options 是 [{key,value}]，模板要纯文本数组（字母单独渲染）
      options: normalizeOptionsForDisplay(q.options),
      is_subjective: !!q.is_subjective,
      type_label: q.type_name || '',
      // 多选题必须让 `isMulti` 认出来（它看的就是这一段），否则多选只能单选
      question_type_detail: q.type_name === '多选题' ? '多选题' : '',
      score: q.question_score,
      group_id: q.group_id || 0,
      requirements: '',
      // 考试中后端不下发答案；这里显式留空，避免任何"本地判分"的误显示
      answer: undefined,
      answer_analysis: '',
      shared_content: q.shared_content || ''
    }));

    // 回填已保存答案：saved_answer 形如 "A" / "A,C"（字母 → 选项下标）
    const saved: Record<string, string> =
      source?.saved_answers || {};
    answersRecord.value = questions.value.map((q: any) => {
      const raw = String(saved[String(q.question_id)] || '').trim();
      if (!raw) return null;
      const selected = raw
        .split(',')
        .map((s) => letters.indexOf(s.trim().toUpperCase()))
        .filter((i) => i >= 0);
      if (!selected.length) return null;
      return { selected, correct: false, reported: false, seconds: 0 };
    });
    // 主观题的已保存答案也要回填（resume 的 saved_answers 同一份）
    const subjective: Record<number, string> = {};
    questions.value.forEach((q: any, i: number) => {
      if (!q.is_subjective) return;
      const raw = String(saved[String(q.question_id)] || '').trim();
      if (raw) subjective[i] = raw;
    });
    subjectiveAnswers.value = subjective;

    // 从第一道未作答开始（续答时不用自己翻页找）
    const firstTodo = questions.value.findIndex((_, i) => !isAnsweredAt(i));
    currentIndex.value = firstTodo >= 0 ? firstTodo : 0;

    // 倒计时：resume 给了 remaining_seconds 就用它；没有（不限时）则不显示
    const remain = Number(source?.remaining_seconds);
    remainingSeconds.value = Number.isFinite(remain) ? remain : null;
    startTimer();
  } catch (e) {
    console.error('开考失败:', e);
    fetchError.value = '网络异常，请返回重试';
  } finally {
    loading.value = false;
  }
};

// ===== 整卷考试：进度自动保存（断点续答的服务端一侧） =====
// 只存已作答的题；`save_progress` 按 (record_id, question_id) UPSERT，重复保存幂等。
const saveProgress = async () => {
  if (!isPaperMode.value || !recordId.value || submitting.value) return;
  const auth = (window as any).__VTJ_AUTH__;
  const items = questions.value
    .map((q: any, i: number) => {
      const selected = answersRecord.value[i]?.selected || [];
      const answer = q.is_subjective
        ? String(subjectiveAnswers.value[i] || '').trim()
        : selected.map((idx: number) => letters[idx]).sort().join(',');
      return { question_id: q.question_id, answer, time_spent: 0 };
    })
    .filter((x: any) => x.answer);
  if (!items.length) return;
  try {
    await auth.apiFetch(`/api/exams/${recordId.value}/progress`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(items)
    });
  } catch (e) {
    // 存进度失败不该打断答题：用户仍在本地记录，交卷时以本次作答为准
    console.warn('[mobile_answer] 保存进度失败:', e);
  }
};

// 防抖：选项频繁切换时不要每题都打一次接口
const scheduleSave = () => {
  if (!isPaperMode.value) return;
  if (saveTimerId !== null) window.clearTimeout(saveTimerId);
  saveTimerId = window.setTimeout(() => {
    saveTimerId = null;
    void saveProgress();
  }, 1200);
};

watch(
  [answersRecord, subjectiveAnswers],
  () => {
    if (isPaperMode.value) scheduleSave();
  },
  { deep: true }
);

const detailOf = (q: any) => {
  const id = Number(q && q.question_id);
  return id ? resultMap.value[id] : null;
};

// ===== 整卷考试：交卷 =====
// 客观题**每题都提交**（未作答传空串）：PC 答题卡就是这个行为，
// 这样 `exam_answer_detail` 条数 = 卷题数，结果页「正确/错误 0 / N 题」的分母才对。
const loadExamResultInline = async () => {
  try {
    const auth = (window as any).__VTJ_AUTH__;
    const res = await auth.apiFetch(`/api/exams/records/${recordId.value}`);
    const body = await res.json().catch(() => ({}));
    const list = Array.isArray(body.details) ? body.details : [];
    const map: Record<number, any> = {};
    list.forEach((d: any) => { if (d && d.question_id != null) map[Number(d.question_id)] = d; });
    resultMap.value = map;
    const correct = list.filter((d: any) => Boolean(d.is_correct)).length;
    const wrong = list.length - correct;
    const total = Number(body.question_total) || list.length || questions.value.length;
    const seconds = Number(body.duration_used) || 0;
    const mm = Math.floor(seconds / 60);
    const ss = seconds % 60;
    examSummary.value = {
      score: Number(body.total_score) || 0,
      max: Number(body.max_score) || 0,
      correct,
      wrong,
      rate: total ? Math.round((correct * 100) / total) : 0,
      timeText: mm + '分' + String(ss).padStart(2, '0') + '秒'
    };
    examSubmitted.value = true;
  } catch (e) {
    console.error('交卷后加载结果失败:', e);
    window.alert('交卷已成功，但成绩加载失败，请返回题库后从练习记录查看');
  }
};

const continuePractice = () => router.push('/mobile/practice');
const retakePaper = () => router.push('/mobile/student-papers');
const backToBank = () => router.push('/mobile/practice');

const submitPaperExam = async (opts: { auto?: boolean } = {}) => {
  if (submitting.value) return;
  if (!opts.auto) {
    const answeredCount = questions.value.filter((_, i) => isAnsweredAt(i)).length;
    const rest = questions.value.length - answeredCount;
    const tip = rest > 0
      ? `还有 ${rest} 题未作答（空题按错计），确定交卷？`
      : '确定交卷？交卷后不能再改。';
    if (!window.confirm(tip)) return;
  }

  submitting.value = true;
  try {
    const auth = (window as any).__VTJ_AUTH__;
    const answers: Record<string, string> = {};
    questions.value.forEach((q: any, i: number) => {
      if (q.is_subjective) {
        const text = String(subjectiveAnswers.value[i] || '').trim();
        if (text) answers[String(q.question_id)] = text;
        return;
      }
      const selected = answersRecord.value[i]?.selected || [];
      // 客观题**每题都提交**（未作答传空串）：PC 答题卡就是这个行为，
      // 这样 `exam_answer_detail` 条数 = 卷题数，结果页「正确/错误 0 / N 题」的分母才对；
      // 只传已答题会让分母变成"答了几题"（实测显示成 0 / 1）。
      answers[String(q.question_id)] = selected.length
        // 多选题按字母升序拼 A,C（后端按集合比较，顺序不敏感）
        ? selected.map((idx: number) => letters[idx]).sort().join(',')
        : '';
    });

    const res = await auth.apiFetch(`/api/exams/${recordId.value}/submit`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(answers)
    });
    const json = await res.json().catch(() => ({}));
    if (!res.ok) {
      window.alert(json?.detail || json?.message || '交卷失败，请重试');
      return;
    }
    // 交卷成功 → 结果页。D6（2026-11-15）：手机端走**自己的**结果页，
    // 以前这里跳 `/paper-result`（PC 版式，手机上元素挤）；数据与口径复用同一接口
    // 与 `buildExamSummary`，所以两端分数/正确率不会打架。
    stopTimer();
    await loadExamResultInline();
  } catch (e) {
    console.error('交卷失败:', e);
    window.alert('网络异常，交卷未成功，请重试');
  } finally {
    submitting.value = false;
  }
};

onMounted(fetchQuestions);
// 离开页面必须停表，否则用户退出后 setInterval 仍在跑（还会在 0 时触发一次交卷）
onUnmounted(() => {
  stopTimer();
  if (saveTimerId !== null) {
    window.clearTimeout(saveTimerId);
    saveTimerId = null;
  }
});
</script>

<style scoped>
.page {
  min-height: 100vh;
  background: #F5F7FA;
  font-family: 'PingFang SC', 'Microsoft YaHei', 'Noto Sans SC', sans-serif;
  display: flex;
  flex-direction: column;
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
.progress-text {
  font-size: 15px;
  font-weight: 600;
  color: #1a2b5f;
}
/* 整卷考试倒计时：默认深蓝，最后 5 分钟转红并轻微呼吸，提醒"要交卷了" */
.timer {
  font-size: 14px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  color: #1a2b5f;
  background: #eef3fb;
  border-radius: 999px;
  padding: 2px 10px;
  margin: 0 8px;
}
.timer.warn {
  color: #b42318;
  background: #fee4e2;
  animation: timerPulse 1.2s ease-in-out infinite;
}
@keyframes timerPulse {
  0%, 100% { opacity: 1; }
  50% { opacity: 0.6; }
}
.spacer {
  width: 32px;
}
/* 右上角答题卡入口 */
.sheet-btn {
  background: #1a2b5f;
  color: #fff;
  border: none;
  border-radius: 14px;
  font-size: 13px;
  padding: 5px 12px;
  cursor: pointer;
}
.sheet-btn.active {
  background: #c41e3a;
}
/* 做题进度条 */
.progress-bar {
  height: 4px;
  background: #e8ecf1;
}
.progress-bar-inner {
  height: 100%;
  background: linear-gradient(90deg, #1a2b5f, #2d6cdf);
  transition: width 0.25s ease;
}
/* 答题卡面板 */
.sheet-mask {
  position: fixed;
  inset: 0;
  background: rgba(0, 0, 0, 0.45);
  z-index: 100;
  display: flex;
  align-items: flex-end;
}
.sheet-panel {
  width: 100%;
  background: #fff;
  border-radius: 16px 16px 0 0;
  padding: 16px 16px calc(24px + env(safe-area-inset-bottom));
  max-height: 70vh;
  overflow-y: auto;
}
.sheet-title {
  font-size: 16px;
  font-weight: 600;
  color: #1a2b5f;
  margin-bottom: 12px;
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.sheet-close {
  font-size: 18px;
  color: #8899aa;
  cursor: pointer;
}
.sheet-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(40px, 1fr));
  gap: 8px;
}
.sheet-cell {
  height: 46px;
  border: 1px solid #d8dfe8;
  border-radius: 8px;
  background: #fff;
  color: #1a2b5f;
  font-size: 14px;
  cursor: pointer;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 2px;
  padding: 0;
}
.sheet-num { line-height: 1.1; }
.sheet-mark { font-size: 11px; line-height: 1; font-weight: 700; }
.sheet-dot { width: 4px; height: 4px; border-radius: 50%; background: #2563eb; }
.sheet-dot.is-empty { background: #cbd5e1; }
.sheet-cell.done {
  background: #eef4ff;
  border-color: #c7dcff;
  color: #1d4ed8;
}
.sheet-cell.current {
  outline: 2px solid #1a2b5f;
  font-weight: 700;
}
.sheet-legend {
  margin-top: 12px;
  font-size: 12px;
  color: #8899aa;
}
/* 模式切换 */
.mode-switch {
  display: flex;
  gap: 8px;
  margin-bottom: 10px;
}
.mode-btn {
  flex: 1;
  padding: 8px 0;
  border: 1px solid #d8dfe8;
  border-radius: 8px;
  background: #fff;
  color: #5a6b7f;
  font-size: 14px;
  cursor: pointer;
}
.mode-btn.active {
  background: #1a2b5f;
  border-color: #1a2b5f;
  color: #fff;
  font-weight: 600;
}
/* 成绩汇总 */
.summary {
  margin-top: 16px;
  background: #f0f6ff;
  border: 1px solid #c7dbf5;
  border-radius: 12px;
  padding: 14px;
  text-align: center;
}
.summary-title {
  font-size: 16px;
  font-weight: 700;
  color: #1a2b5f;
  margin-bottom: 6px;
}
.summary-body {
  font-size: 14px;
  color: #44586f;
}
.body {
  flex: 1;
  padding: 12px;
  overflow-y: auto;
}
.q-card {
  background: #fff;
  border-radius: 12px;
  padding: 16px;
  margin-bottom: 12px;
  box-shadow: 0 2px 8px rgba(26, 54, 95, 0.04);
}
/* P1-2: 复合题共享材料卡 */
.group-material-card {
  background: #f8fafc;
  border: 1px solid #e8ecf1;
  border-radius: 12px;
  margin-bottom: 12px;
  overflow: hidden;
}
.group-material-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 10px 14px;
  background: #f1f5f9;
  cursor: pointer;
  user-select: none;
}
.group-material-title {
  font-size: 14px;
  font-weight: 700;
  color: #1a2b5f;
}
.group-material-toggle {
  font-size: 12px;
  color: #64748b;
}
.group-material-content {
  padding: 12px 14px;
  font-size: 14px;
  line-height: 1.7;
  color: #334155;
  white-space: pre-wrap;
  word-break: break-word;
}
.group-material-content :deep(img) {
  max-width: 100%;
  border-radius: 8px;
  margin: 8px 0;
}
.q-type {
  font-size: 12px;
  color: #c41e3a;
  margin-bottom: 8px;
}
.q-content {
  font-size: 15px;
  color: #1a2a3a;
  line-height: 1.7;
}
.q-content :deep(img) {
  max-width: 100%;
  border-radius: 8px;
  margin: 8px 0;
}
.options {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.option {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  background: #fff;
  border: 1.5px solid #e8ecf1;
  border-radius: 10px;
  padding: 14px;
  cursor: pointer;
  transition: all 0.2s;
}
.option.selected {
  border-color: #1A365D;
  background: #f0f6ff;
}
.option.correct {
  border-color: #10b981;
  background: #f6ffed;
}
.option.wrong {
  border-color: #c41e3a;
  background: #fff2f0;
}
.opt-letter {
  flex-shrink: 0;
  width: 24px;
  height: 24px;
  border-radius: 50%;
  background: #f0f3f7;
  color: #5a6488;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 13px;
  font-weight: 600;
}
.option.selected .opt-letter {
  background: #1A365D;
  color: #fff;
}
.option.correct .opt-letter {
  background: #10b981;
  color: #fff;
}
.option.wrong .opt-letter {
  background: #c41e3a;
  color: #fff;
}
.opt-text {
  font-size: 15px;
  color: #1a2a3a;
  line-height: 1.6;
  flex: 1;
  /* flex 子项默认 min-width:auto，会阻止收缩到内容宽度以下，
     导致选项内的宽图撑破容器、被裁切而看不见。此处必须显式置 0。 */
  min-width: 0;
}
/* 选项内图片约束：与 .q-content :deep(img) 保持一致，
   否则图片按原始尺寸渲染会横向溢出选项框，表现为「图片被吞没」。 */
.opt-text :deep(img) {
  max-width: 100%;
  height: auto;
  display: block;
  border-radius: 6px;
  margin: 6px 0;
}
/* P1-6: 主观题作答区（手机 / 平板共用） */
.subjective-card {
  display: flex;
  flex-direction: column;
  gap: 8px;
  background: #fff;
  border: 1px solid #e8ecf1;
  border-radius: 12px;
  padding: 14px;
}
.subjective-score {
  font-size: 13px;
  font-weight: 700;
  color: #c41e3a;
}
.subjective-input {
  width: 100%;
  box-sizing: border-box;
  resize: vertical;
  border: 1.5px solid #e8ecf1;
  border-radius: 10px;
  padding: 12px;
  font-size: 15px;
  line-height: 1.8;
  color: #1a2a3a;
  font-family: inherit;
  background: #fafbfd;
  outline: none;
  transition: border-color 0.2s, background 0.2s;
}
.subjective-input:focus {
  border-color: #1a2b5f;
  background: #fff;
}
.subjective-count {
  text-align: right;
  font-size: 12px;
  color: #8899aa;
}
.result {
  margin-top: 16px;
  background: #fff;
  border-radius: 12px;
  padding: 16px;
  box-shadow: 0 2px 8px rgba(26, 54, 95, 0.04);
}
/* P1-6: 主观题不自动判分，结果区用中性底色的提示卡（须在 .result 之后覆盖底色） */
.result.result-subjective {
  border: 1px solid #c7dbf5;
  background: #f0f6ff;
}
.result.correct {
  border: 1px solid #b7eb8f;
}
.result-title {
  font-size: 16px;
  font-weight: 700;
  margin-bottom: 8px;
  color: #1a2b5f;
}
.result-answer {
  font-size: 14px;
  color: #c41e3a;
  margin-bottom: 8px;
}
.result-analysis {
  font-size: 14px;
  color: #5a6488;
  line-height: 1.7;
}
.result-analysis :deep(p) {
  margin-bottom: 8px;
}
.empty {
  text-align: center;
  color: #8899aa;
  padding: 40px 0;
}
.action-bar {
  padding: 12px;
  background: #fff;
  border-top: 1px solid #e8ecf1;
  display: flex;
  gap: 8px;
}
.submit-btn,
.next-btn,
.prev-btn {
  flex: 1;
  min-height: 48px;
  border: none;
  border-radius: 10px;
  font-size: 16px;
  font-weight: 600;
  cursor: pointer;
  color: #fff;
}
.submit-btn {
  background: linear-gradient(135deg, #C91F37, #e8384f);
}
.next-btn {
  background: linear-gradient(135deg, #1A365D, #2a5298);
}
.prev-btn {
  background: #8899aa;
}
/* 上一题已作答：加深底色 + 浅蓝圆点，让用户切题前就知道那一题做过 */
.prev-btn.has-record {
  background: #5a7fb5;
}
.prev-dot {
  display: inline-block;
  width: 7px;
  height: 7px;
  margin-right: 5px;
  border-radius: 50%;
  background: #cfe3ff;
  vertical-align: middle;
}
.submit-btn:disabled,
.next-btn:disabled,
.prev-btn:disabled {
  opacity: 0.5;
}

/* ===== 交卷后就地汇总 ===== */
.exam-summary {
  margin: 10px 12px 0;
  padding: 12px;
  background: #fff;
  border: 1px solid #e3eaf5;
  border-radius: 12px;
}
.exam-summary-main { display: flex; align-items: baseline; gap: 6px; }
.exam-score { font-size: 26px; color: #c8161e; line-height: 1; }
.exam-score-max { font-size: 12px; color: #7a889c; }
.exam-rate { margin-left: auto; font-size: 11px; color: #41526b; }
.exam-summary-sub { margin-top: 6px; font-size: 11px; color: #7a889c; }
.exam-summary-actions { display: flex; gap: 8px; margin-top: 10px; }
.sum-btn {
  flex: 1; height: 32px; border: none; border-radius: 9px;
  background: #1a365d; color: #fff; font-size: 12px; font-weight: 600;
}
.sum-btn.ghost { background: #fff; color: #1a365d; border: 1px solid #cfd9e8; }
.sheet-cell.cell-right { background: #e8f5e9; border-color: #a5d6a7; color: #15803d; }
.sheet-cell.cell-wrong { background: #fdeaea; border-color: #f3b4b4; color: #c8161e; }
</style>
