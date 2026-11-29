<template>
  <div class="student-papers">
    <div class="top-nav">
      <span class="nav-logo" @click="$router.push('/')">砺安题库</span>
      <div class="nav-links">
        <span class="nav-tab" @click="$router.push('/')">题库</span>
        <span class="nav-tab active">历年试卷</span>
        <span class="nav-tab" @click="$router.push('/home')">首页</span>
      </div>
      <span class="nav-user">{{ username }}</span>
    </div>

    <div class="page-content">
      <div class="page-header">
        <h2>📋 历年试卷</h2>
        <p class="subtitle">浏览教师发布的历年真题和模拟试卷，选择试卷开始答题</p>
      </div>

      <!-- 筛选工具栏 -->
      <div class="toolbar">
        <select class="filter-select" v-model="filterSubject" @change="loadPapers">
          <option value="">全部科目</option>
          <option value="1">行测</option>
          <option value="2">申论</option>
          <option value="3">公专</option>
        </select>
        <select class="filter-select" v-model="filterExamType" @change="loadPapers">
          <option value="">全部类型</option>
          <option value="SIMULATION">模拟考试</option>
          <option value="PRACTICE">练习</option>
          <option value="FORMAL">正式考试</option>
        </select>
        <select class="filter-select" v-model="filterYear" @change="loadPapers">
          <option value="">全部年份</option>
          <option value="2026">2026</option>
          <option value="2025">2025</option>
          <option value="2024">2024</option>
          <option value="2023">2023</option>
          <option value="2022">2022</option>
          <option value="2021">2021</option>
          <option value="2020">2020</option>
        </select>
        <select class="filter-select" v-model="filterStatus" @change="loadPapers">
          <option value="">全部状态</option>
          <option value="completed">已完成</option>
          <option value="in_progress">进行中</option>
          <option value="not_started">未开始</option>
        </select>
        <input class="search-input" v-model="searchKeyword" placeholder="搜索试卷名称..." @keyup.enter="loadPapers" />
        <button class="btn-search" @click="loadPapers">🔍 搜索</button>
        <div class="toolbar-spacer"></div>
        <button class="btn-back" @click="$router.push('/')">← 返回题库</button>
      </div>

      <!-- 试卷卡片网格 -->
      <div class="papers-grid" v-if="papers.length > 0">
        <div class="paper-card" v-for="p in papers" :key="p.paper_id">
          <div class="card-header">
            <span :class="['type-tag', examTypeClass(p.exam_type)]">{{ examTypeLabel(p.exam_type) }}</span>
            <span class="card-subject">{{ p.subject_name || subjectName(p.subject_id) }}</span>
            <span :class="['status-tag', getPaperStatus(p).cls]">{{ getPaperStatus(p).label }}</span>
          </div>
          <h3 class="card-title">{{ p.paper_name }}</h3>
          <div class="card-stats">
            <span>📝 {{ p.question_count || '?' }} 题</span>
            <span>⏱️ {{ p.duration || '?' }} 分钟</span>
            <span>📊 {{ p.total_score || '?' }} 分</span>
          </div>
          <div v-if="userProgress[p.paper_id] && userProgress[p.paper_id].completed" class="card-score">
            🏆 得分: {{ userProgress[p.paper_id].score }} / {{ userProgress[p.paper_id].maxScore || p.total_score || 100 }}
          </div>
          <div class="card-footer">
            <span class="card-difficulty">{{ '★'.repeat(p.difficulty || 1) }}</span>
            <div class="card-actions">
              <button class="btn-preview" @click.stop="previewPaper(p)">预览</button>
              <button class="btn-start" @click.stop="startExam(p)">开始考试 →</button>
            </div>
          </div>
        </div>
      </div>

      <!-- 空状态 -->
      <div class="empty-state" v-else-if="loaded">
        <p>📭 暂无已发布的试卷</p>
        <p class="empty-hint">教师发布试卷后将在此显示</p>
      </div>

      <!-- 加载状态 -->
      <div class="empty-state" v-else>
        <p>⏳ 正在加载试卷...</p>
      </div>
    </div>

    <!-- 预览弹窗 -->
    <div class="modal-overlay" v-if="showPreviewModal" @click.self="closePreview">
      <div class="modal-content preview-modal">
        <div class="modal-header">
          <h3>{{ currentPreviewPaper.paper_name || '试卷预览' }}</h3>
          <button class="modal-close" @click="closePreview">&times;</button>
        </div>
        <div class="modal-body">
          <div v-if="previewLoading" class="preview-loading">⏳ 正在加载预览...</div>
          <div v-else-if="previewQuestions.length === 0" class="preview-empty">暂无题目</div>
          <div v-else class="preview-questions">
            <div v-for="(q, idx) in previewQuestions" :key="q.question_id" class="preview-question">
              <div class="q-header">
                <span class="q-num">{{ idx + 1 }}.</span>
                <span class="q-type">{{ q.question_type || '未知题型' }}</span>
                <span class="q-score">{{ q.score }}分</span>
              </div>
              <div v-if="q.group && q.group.content" class="q-material">
                <div class="q-material-head">题组材料</div>
                <div class="q-material-body" v-html="renderQuestionContent(q.group.content)"></div>
              </div>
              <div class="q-content" v-html="renderQuestionContent(q.question_content || q.clean_content, { stripInlineOption: true })"></div>
              <div v-if="q.options && q.options.length" class="q-options">
                <div v-for="(opt, oi) in q.options" :key="opt.key || oi" class="q-option">
                  <span class="opt-key">{{ opt.key || String.fromCharCode(65 + oi) }}.</span>
                  <span class="opt-value" v-html="renderQuestionContent(opt.value || opt.text || opt)"></span>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script lang="ts">
// @ts-nocheck
import { defineComponent, ref, onMounted, onUnmounted } from 'vue';
import { useRouter } from 'vue-router';
import { ElMessage } from 'element-plus';
import { useProvider } from '@vtj/renderer';
import { renderQuestionContent } from '@/utils/questionRender';
import { pickLatestProgress } from '@/utils/examSummary';
import { usePapersStore } from '@/modules/papers/store';

export default defineComponent({
  name: 'StudentPapers',
  setup() {
    const provider = useProvider({ id: 'student_papers', version: '1785407000000' });
    const router = useRouter();
    const papersStore = usePapersStore();
    let unbindRefresh: (() => void) | null = null;
    const username = ref('');
    const papers: any = ref([]);
    const filterSubject = ref('');
    const filterExamType = ref('');
    const filterYear = ref('');
    const filterStatus = ref('');
    const searchKeyword = ref('');
    const loaded = ref(false);
    const userProgress: any = ref({});  // {paper_id: {status, score}}

    // 预览弹窗状态
    const showPreviewModal = ref(false);
    const previewLoading = ref(false);
    const currentPreviewPaper: any = ref({});
    const previewQuestions: any = ref([]);

    // raw 页模板由设计器维护：这里用脚本接管“题库/返回题库”两个入口，
    // 修复原先 push('/') 跳到学生端首页、而非题库页的问题。
    //
    // 2026-11-27（用户要求 1）：
    //   ① 增加「← 返回备考资料」按钮 —— 从备考资料点进历年真题后没有回路，只能靠浏览器后退；
    //   ② 把「返回备考资料 / 返回题库」两个按钮从工具栏**右上角挪到页面左上角**。
    // 为什么用脚本注入而不是改模板：本页是 .vtj 页面，R3 禁止 AI 改其 <template>；
    // 「脚本接管入口」正是本页既有做法（见下面 backGuard）。样式写在外面的全局 CSS
    // `src/styles/student-papers-nav.css`（注入节点拿不到 scoped 的 data-v 属性）。
    let backGuard: any = null;

    /** 在页面头部左上角装两个返回按钮（幂等，重复调用不会叠加）。 */
    function installHeaderActions() {
      const header = document.querySelector('.student-papers .page-header');
      if (!header || header.querySelector('.header-actions')) return;
      const box = document.createElement('div');
      box.className = 'header-actions';

      const toMaterials = document.createElement('button');
      toMaterials.type = 'button';
      toMaterials.className = 'btn-back btn-back--materials';
      toMaterials.dataset.goto = 'materials';
      toMaterials.textContent = '← 返回备考资料';
      toMaterials.addEventListener('click', (e) => {
        e.preventDefault();
        e.stopPropagation();
        router.push('/materials/xingce');
      });
      box.appendChild(toMaterials);

      // 把模板里原有的「← 返回题库」一起挪进来（它的点击仍由 backGuard 接管）
      const oldBack = document.querySelector('.student-papers .toolbar .btn-back');
      if (oldBack) box.appendChild(oldBack);

      header.insertBefore(box, header.firstChild);
    }

    onMounted(async () => {
      backGuard = function (e: any) {
        const el = e.target && e.target.closest && e.target.closest('.nav-logo, .btn-back, .nav-tab');
        if (!el) return;
        // 新加的「返回备考资料」自己处理路由，别被这个守卫拦截成题库页
        if (el.dataset && el.dataset.goto === 'materials') return;
        const text = String(el.textContent || '').trim();
        if (!el.classList.contains('nav-logo') && !el.classList.contains('btn-back') && text !== '题库') return;
        e.preventDefault();
        e.stopImmediatePropagation();
        router.push('/page/question_bank');
      };
      document.addEventListener('click', backGuard, true);
      installHeaderActions();
      const auth = (window as any).__VTJ_AUTH__;
      if (auth) username.value = auth.getUsername() || '';
      await loadPapers();
      unbindRefresh = papersStore.bindRefresh();
      await loadUserProgress();
    });

    onUnmounted(() => {
      if (unbindRefresh) unbindRefresh();
      if (backGuard) document.removeEventListener('click', backGuard, true);
    });

    async function loadPapers() {
      loaded.value = false;
      await papersStore.load({
        pageSize: 50,
        subjectId: filterSubject.value ? Number(filterSubject.value) : undefined,
        examType: filterExamType.value || undefined,
        keyword: searchKeyword.value.trim() || undefined,
      });
      papers.value = papersStore.items;
      loaded.value = true;
    }

    async function loadUserProgress() {
      const auth = (window as any).__VTJ_AUTH__;
      try {
        const res = await auth.apiFetch('/api/exams/records?page_size=100');
        const data = await res.json();
        const records = data.data || data || [];
        // 2026-11-11 修（用户复测：「答对 2 题考完，卡片还是 0 / 97」）：
        // 原写法 `if (!progress[pid] || r.is_completed)` 让每一条已完成记录都覆盖前者，
        // 而接口按 create_time DESC 返回 —— 最后落进去的是**最老**那条（#1，0 分）。
        // 现在统一走 `pickLatestProgress`：已完成优先、同级取 record_id 最大（见 utils/examSummary.ts）。
        userProgress.value = pickLatestProgress(records);
      } catch (e) {
        console.error('加载进度失败:', e);
      }
    }

    function subjectName(id: number) {
      const map: Record<number, string> = { 1: '行测', 2: '申论', 3: '公专' };
      return map[id] || '-';
    }

    function examTypeLabel(t: string) {
      const map: Record<string, string> = { SIMULATION: '模拟', PRACTICE: '练习', FORMAL: '正式' };
      return map[t] || t || '模拟';
    }

    function examTypeClass(t: string) {
      const map: Record<string, string> = { SIMULATION: 'tag-sim', PRACTICE: 'tag-practice', FORMAL: 'tag-formal' };
      return map[t] || 'tag-sim';
    }

    function getPaperStatus(p: any) {
      // 2026-11-09（用户点单「PC 试卷列表也显示未开放」）：
      // 后端 `/api/papers/list` 不再隐藏"暂不可考"的卷，改为下发 `answerable` 与
      // `exam_hint`。状态优先级：不可考 > 已完成 > 进行中 > 未开始 —— 因为"现在考不了"
      // 是学生最需要先知道的信息（哪怕他考过一次）。
      if (p && p.answerable === false) return { label: '未开放', cls: 'status-off' };
      const pId = p.paper_id;
      const prog = userProgress.value[pId];
      if (!prog) return { label: '可考', cls: 'status-new' };
      if (prog.completed) return { label: '已完成 ✓', cls: 'status-done' };
      return { label: '进行中', cls: 'status-progress' };
    }

    async function startExam(p: any) {
      // 2026-11-09：不可考时**先在前端拦住并说清原因**，不要让学生点了才发现进不去
      // （后端闸门仍会兜底，这里只是把原因提前亮出来）。
      if (p && p.answerable === false) {
        ElMessage.warning(p.exam_hint || '这场考试暂时不能开始');
        return;
      }
      const auth = (window as any).__VTJ_AUTH__;
      if (!auth || !auth.isLoggedIn || !auth.isLoggedIn()) {
        ElMessage.warning('请先登录后再参加考试');
        router.push('/login');
        return;
      }
      try {
        // 使用统一的新接口 /api/exams/start，paper_id 作为查询参数
        const res = await auth.apiFetch('/api/exams/start?paper_id=' + p.paper_id + '&exam_type=SELF_TEST', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
        });
        const data = await res.json();
        if (data.exam_id) {
          ElMessage.success('考试开始！');
          router.push('/paper-answer?record_id=' + data.exam_id + '&paper_id=' + p.paper_id);
        } else {
          ElMessage.error(data.detail || data.message || '开始考试失败');
        }
      } catch (e: any) {
        ElMessage.error('开始考试失败：' + (e.message || '未知错误'));
      }
    }

    async function previewPaper(p: any) {
      const auth = (window as any).__VTJ_AUTH__;
      showPreviewModal.value = true;
      previewLoading.value = true;
      currentPreviewPaper.value = p;
      previewQuestions.value = [];
      try {
        // 调用预览接口（不含答案）
        const res = await auth.apiFetch('/api/exams/preview/' + p.paper_id);
        const data = await res.json();
        // 后端直接返回数据对象（不含 success 包装），或返回带 success 的包装
        if (data.questions || data.success) {
          currentPreviewPaper.value = data;
          previewQuestions.value = data.questions || [];
        } else {
          ElMessage.error(data.message || data.detail || '预览失败');
        }
      } catch (e: any) {
        ElMessage.error('预览失败：' + (e.message || '未知错误'));
      } finally {
        previewLoading.value = false;
      }
    }

    function closePreview() {
      showPreviewModal.value = false;
      currentPreviewPaper.value = {};
      previewQuestions.value = [];
    }

    return {
      provider, username, papers,
      filterSubject, filterExamType, filterYear, filterStatus, searchKeyword,
      loaded, userProgress,
      loadPapers, loadUserProgress, subjectName, examTypeLabel, examTypeClass,
      getPaperStatus, startExam, previewPaper,
      showPreviewModal, previewLoading, currentPreviewPaper, previewQuestions, closePreview,
      renderQuestionContent,
    };
  }
});

</script>

<style scoped>
.student-papers { min-height: 100vh; background: #F5F7FA; font-size: 15px; }
.top-nav { display: flex; align-items: center; padding: 0 24px; height: 56px; background: #1A3C6D; color: #fff; }
.nav-logo { font-size: 16px; font-weight: 600; margin-right: 32px; cursor: pointer; }
.nav-links { display: flex; gap: 4px; flex: 1; }
.nav-tab { padding: 8px 16px; border-radius: 6px; cursor: pointer; color: rgba(255,255,255,0.7); }
.nav-tab:hover, .nav-tab.active { color: #fff; background: rgba(255,255,255,0.15); font-weight: 600; }
.nav-user { font-size: 14px; }
.page-content { max-width: 1100px; margin: 0 auto; padding: 24px; }
.page-header { margin-bottom: 24px; }
.page-header h2 { color: #1A3C6D; margin: 0 0 6px; font-size: 24px; }
.subtitle { color: #909399; margin: 0; font-size: 14px; }

/* 筛选工具栏 */
.toolbar { display: flex; gap: 10px; margin-bottom: 24px; align-items: center; flex-wrap: wrap; }
.toolbar-spacer { flex: 1; }
.filter-select { padding: 8px 14px; border: 1px solid #d9d9d9; border-radius: 6px; font-size: 15px; background: #fff; cursor: pointer; outline: none; }
.filter-select:focus { border-color: #409EFF; }
.search-input { padding: 8px 14px; border: 1px solid #d9d9d9; border-radius: 6px; font-size: 15px; background: #fff; outline: none; min-width: 180px; }
.search-input:focus { border-color: #409EFF; }
.btn-search { padding: 8px 16px; background: #1A3C6D; color: #fff; border: none; border-radius: 6px; cursor: pointer; font-size: 14px; }
.btn-search:hover { background: #2a4f80; }
.btn-back { padding: 8px 18px; background: #f0f0f0; color: #666; border: none; border-radius: 6px; cursor: pointer; font-size: 14px; }

/* 试卷卡片 */
.papers-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(340px, 1fr)); gap: 20px; }
.paper-card { background: #fff; border-radius: 12px; padding: 24px; box-shadow: 0 2px 8px rgba(0,0,0,0.06); transition: transform 0.15s, box-shadow 0.15s; display: flex; flex-direction: column; }
.paper-card:hover { transform: translateY(-2px); box-shadow: 0 4px 16px rgba(0,0,0,0.1); }
.card-header { display: flex; align-items: center; gap: 8px; margin-bottom: 12px; flex-wrap: wrap; }
.type-tag { padding: 2px 10px; border-radius: 10px; font-size: 12px; font-weight: 500; color: #fff; }
.tag-sim { background: #409EFF; }
.tag-practice { background: #67C23A; }
.tag-formal { background: #E6A23C; }
.card-subject { font-size: 13px; color: #909399; }

/* 状态标签 */
.status-tag { padding: 2px 10px; border-radius: 10px; font-size: 12px; font-weight: 500; margin-left: auto; }
.status-new { background: #f0f2f5; color: #909399; }
.status-progress { background: #fff7e6; color: #e6a23c; }
.status-done { background: #f0f9eb; color: #67c23a; }
/* 未开放：琥珀底 + 边框，和"进行中"区分开（后者是暖黄字、无边框） */
.status-off { background: #fff7e6; color: #b45309; border: 1px solid #fde68a; }

.card-title { color: #1A3C6D; margin: 0 0 12px; font-size: 17px; line-height: 1.4; }
.card-stats { display: flex; gap: 16px; margin-bottom: 8px; font-size: 14px; color: #606266; }
.card-score { font-size: 13px; color: #67c23a; font-weight: 600; margin-bottom: 12px; padding: 6px 10px; background: #f0f9eb; border-radius: 6px; }
.card-footer { display: flex; justify-content: space-between; align-items: center; margin-top: auto; }
.card-difficulty { color: #E6A23C; letter-spacing: 2px; }
.card-actions { display: flex; gap: 8px; }
.btn-preview { padding: 8px 16px; background: #fff; color: #1A3C6D; border: 1px solid #1A3C6D; border-radius: 6px; cursor: pointer; font-size: 14px; }
.btn-preview:hover { background: #f0f4ff; }
.btn-start { padding: 8px 20px; background: #1A3C6D; color: #fff; border: none; border-radius: 6px; cursor: pointer; font-size: 14px; font-weight: 500; }
.btn-start:hover { background: #2a4f80; }

.empty-state { text-align: center; padding: 80px 0; color: #909399; font-size: 16px; }
.empty-hint { font-size: 14px; color: #c0c4cc; margin-top: 8px; }

/* 预览弹窗 */
.modal-overlay { position: fixed; top: 0; left: 0; right: 0; bottom: 0; background: rgba(0,0,0,0.5); display: flex; align-items: center; justify-content: center; z-index: 1000; }
.preview-modal { background: #fff; border-radius: 12px; width: 90%; max-width: 1100px; max-height: 90vh; display: flex; flex-direction: column; }
.modal-header { display: flex; justify-content: space-between; align-items: center; padding: 16px 24px; border-bottom: 1px solid #e8e8e8; }
.modal-header h3 { margin: 0; color: #1A3C6D; font-size: 18px; }
.modal-close { background: none; border: none; font-size: 24px; cursor: pointer; color: #909399; padding: 0 8px; }
.modal-close:hover { color: #333; }
.modal-body { padding: 24px; overflow-y: auto; flex: 1; }
.preview-loading, .preview-empty { text-align: center; padding: 40px; color: #909399; }
.preview-questions { display: flex; flex-direction: column; gap: 20px; }
.preview-question { border: 1px solid #e8e8e8; border-radius: 8px; padding: 16px; }
.q-material { margin-bottom: 12px; border: 1px solid #e3eaf5; border-radius: 8px; background: #f7f9fd; overflow: hidden; }
.q-material-head { padding: 7px 12px; font-size: 12px; font-weight: 600; color: #1a2b5f; background: #eef3fb; border-bottom: 1px solid #e3eaf5; }
.q-material-body { max-height: 320px; overflow-y: auto; padding: 10px 12px; font-size: 13px; line-height: 1.75; color: #3c4460; white-space: pre-wrap; }
.q-material-body :deep(img) { max-width: 100%; height: auto; }
.q-option .opt-value :deep(img) { max-width: 100%; height: auto; }
.q-header { display: flex; align-items: center; gap: 8px; margin-bottom: 8px; }
.q-num { font-weight: 700; color: #1A3C6D; }
.q-type { font-size: 12px; padding: 2px 8px; background: #e8f0fe; color: #1A3C6D; border-radius: 4px; }
.q-score { font-size: 12px; color: #909399; margin-left: auto; }
.q-content { font-size: 15px; line-height: 1.6; color: #333; margin-bottom: 8px; }
.q-options { display: flex; flex-direction: column; gap: 4px; }
.q-option { padding: 6px 10px; background: #f8f9fa; border-radius: 4px; font-size: 14px; }
.opt-key { font-weight: 600; color: #1A3C6D; margin-right: 8px; }
.opt-value { color: #606266; }
</style>
