<!-- 关于砺安题库模块 -->
<template>
  <div class="about-page">
    <NavBar></NavBar>
    <main class="about-main">
      <div class="hero-section">
        <div class="hero-overlay">
          <h1 class="hero-title">砺安题库</h1>
          <p class="hero-subtitle">专注公安联考 · 助力警官梦</p>
          <div
            class="hero-stats"
            :title="state.stats.asOf ? '数据截至 ' + state.stats.asOf : '数据加载中'">
            <div class="hero-stat">
              <span class="hs-number"> {{ state.stats.questions }}</span>
              <span class="hs-label"> 题库题目</span>
            </div>
            <div class="hero-stat">
              <span class="hs-number"> {{ state.stats.knowledge }}</span>
              <span class="hs-label"> 覆盖知识点</span>
            </div>
            <div class="hero-stat">
              <span class="hs-number"> {{ state.stats.news }}</span>
              <span class="hs-label"> 时政资讯</span>
            </div>
          </div>
        </div>
      </div>
      <section class="feature-section">
        <h2 class="section-title">
          <XIcon :icon="StarFilled" :size="22" color="#c41e3a"></XIcon>
          <span> 核心功能</span>
        </h2>
        <div class="feature-grid">
          <div
            v-for="(feat, index) in features"
            :key="feat.title"
            class="feature-card"
            :class="{ 'is-clickable': !!feat.to }"
            :role="feat.to ? 'link' : undefined"
            :tabindex="feat.to ? 0 : undefined"
            @click="openFeature(feat)"
            @keydown.enter="openFeature(feat)"
            @keydown.space.prevent="openFeature(feat)">
            <div
              class="feat-icon div_2714jveuxoi"
              :style="{ background: feat.bg }">
              <span> {{ feat.emoji }}</span>
            </div>
            <h3>
              {{ feat.title }}
            </h3>
            <p>
              {{ feat.desc }}
            </p>
          </div>
        </div>
      </section>
      <section class="advantage-section">
        <h2 class="section-title">
          <XIcon :icon="TrophyBase" :size="22" color="#c41e3a"></XIcon>
          <span> 为什么选择砺安题库</span>
        </h2>
        <p class="section-subtitle">从内容生产到学习过程，每一步都有据可查</p>
        <div class="adv-grid">
          <div
            v-for="(adv, index) in advantages"
            :key="adv.title"
            class="adv-card">
            <div class="adv-num">
              {{ adv.num }}
            </div>
            <div class="adv-content">
              <h4>
                {{ adv.title }}
              </h4>
              <p>
                {{ adv.desc }}
              </p>
            </div>
          </div>
        </div>
      </section>
      <section class="team-section">
        <h2 class="section-title">
          <XIcon :icon="UserFilled" :size="22" color="#c41e3a"></XIcon>
          <span> 关于我们</span>
        </h2>
        <div class="team-content">
          <p>
            砺安题库由资深公安教育专家和一线民警联合打造，致力于为广大警校生和社招考生提供专业、精准、高效的公安联考备考服务。我们深谙公安考试命题规律，持续更新题库内容，确保每一道题目都贴近真实考情。
          </p>
          <p>
            我们的使命：用科技赋能公安教育，让每一位怀揣警官梦想的考生都能得到最优质的备考资源。
          </p>
        </div>
      </section>
      <footer class="about-footer">
        <div class="about-footer-links">
          <a href="#/legal/user-agreement" target="_blank" rel="noopener noreferrer">用户协议</a>
          <a href="#/legal/privacy" target="_blank" rel="noopener noreferrer">隐私政策</a>
          <a href="#/legal/notice" target="_blank" rel="noopener noreferrer">法律声明</a>
          <a href="#/legal/contact" target="_blank" rel="noopener noreferrer">联系我们</a>
        </div>
        <p>
          © 2026 砺安题库 · 专注公安联考备考
        </p>
      </footer>
    </main>
  </div>
</template>
<script lang="ts">
  // @ts-nocheck
  import { defineComponent, reactive } from 'vue';
  import { ElMessage } from 'element-plus';
  import { XIcon } from '@vtj/ui';
  import { StarFilled, TrophyBase, UserFilled } from '@vtj/icons';
  import NavBar from './navbar.vue';
  import { useProvider } from '@vtj/renderer';
  export default defineComponent({
    name: 'About',
    components: { NavBar, XIcon },
    setup(props) {
      const provider = useProvider({ id: 'about', version: '1796395604744' });
      const state = reactive({
        stats: { questions: '--', knowledge: '--', news: '--', asOf: '' }
      });
      return { state, props, provider, StarFilled, TrophyBase, UserFilled };
    },
    mounted() {
      this.loadStats();
    },
    methods: {
      openFeature(feat) {
        if (!feat || !feat.to) return;
        const auth = window.__VTJ_AUTH__;
        const role = auth && typeof auth.getUserRole === 'function' ? auth.getUserRole() : 'student';
        if (feat.roles && feat.roles.indexOf(role) === -1) { ElMessage.info('该功能面向学生端'); return; }
        if (this.$router) this.$router.push(feat.to); },
      async loadStats() {
        try {
          const res = await fetch('/api/site/stats', { cache: 'no-store' });
          if (!res.ok) throw new Error('HTTP ' + res.status);
          const data = await res.json();
          const counts = data && data.counts ? data.counts : {};
          this.state.stats.questions = String(counts.questions ?? '--');
          this.state.stats.knowledge = String(counts.knowledge_points ?? '--');
          this.state.stats.news = String(counts.news ?? '--');
          this.state.stats.asOf = data && data.as_of ? String(data.as_of) : '';
        } catch (e) { console.warn('关于页真实统计加载失败', e); }
      }
    },
    computed: {
      features() {
        return [
          {
            title: '联考小智',
            desc: 'AI 备考助手，答疑、心理调适、复习建议，支持连续对话与记忆管理。',
            emoji: '🧠',
            bg: '#eff6ff',
            to: '/ai-assistant'
          },
          {
            title: '智能组卷',
            desc: '按科目、知识点、难度和题量生成专属试卷，结果可编辑后使用。',
            emoji: '🤖',
            bg: '#f5f3ff',
            to: '/smart-exam',
            roles: ['student']
          },
          {
            title: '历年真题与模考',
            desc: '模拟卷、真题卷按年份与类型归档，计时作答、自动判分。',
            emoji: '📋',
            bg: '#fef2f2',
            to: '/student/papers'
          },
          {
            title: '快速练习',
            desc: '按行测、申论、公专考点即时刷题，练完即看解析。',
            emoji: '⚡',
            bg: '#fffbeb',
            to: '/practice-center'
          },
          {
            title: '错题分析',
            desc: '自动归集错题，按知识点统计薄弱项，推送同类强化练习。',
            emoji: '📊',
            bg: '#f0fdf4',
            to: '/wrong-questions',
            roles: ['student']
          },
          {
            title: '学习计划',
            desc: '结合考试日期与每日可用时长生成计划，任务完成自动打卡。',
            emoji: '📅',
            bg: '#eff6ff',
            to: '/study-plan'
          },
          {
            title: '备考资料',
            desc: '行测、申论、公专讲义与真题解析，支持在线阅读与进度记录。',
            emoji: '📚',
            bg: '#ede9fe',
            to: '/materials/xingce'
          },
          {
            title: '学习记录',
            desc: '打卡、专注时长与学习热力图，按日/周回看成长轨迹。',
            emoji: '🔥',
            bg: '#fdf2f8',
            to: '/home'
          },
          {
            title: '知识图谱',
            desc: '以图谱呈现知识点关联与掌握度，快速定位薄弱链路。',
            emoji: '🕸️',
            bg: '#ecfeff',
            to: '/student/knowledge/graph'
          },
          {
            title: '成绩分析',
            desc: '模考与试卷成绩趋势、正确率和知识点得分一页看清。',
            emoji: '📈',
            bg: '#f0fdf4',
            to: '/student/exam-report'
          },
          {
            title: '招考雷达',
            desc: '汇集公安联考公告与岗位信息，按地区、学历、专业匹配提醒。',
            emoji: '📡',
            bg: '#eef2ff',
            to: '/recruitment/radar'
          },
          {
            title: '时政热点',
            desc: '每日时政新闻与考点解读，支持收藏和阅读记录。',
            emoji: '📰',
            bg: '#fff7ed',
            to: '/news'
          },
          {
            title: '每日金句',
            desc: '申论素材与金句日更，可收藏、可回顾。',
            emoji: '✨',
            bg: '#fefce8',
            to: '/quotes'
          },
          {
            title: '学习社区',
            desc: '发帖、评论、收藏与举报，和同届考生交流备考经验。',
            emoji: '💬',
            bg: '#f0f9ff',
            to: '/forum'
          },
          {
            title: '成长激励',
            desc: '打卡、成就与金币激励，学习行为即时反馈。',
            emoji: '🏅',
            bg: '#fdf4ff',
            to: '/achievements'
          }
        ];
      },
      advantages() {
        return [
          {
            num: '01',
            title: '权威题库',
            desc: '资深公安教育专家团队精心编纂，紧贴考试大纲。'
          },
          {
            num: '02',
            title: '实时更新',
            desc: '考题资源动态更新，第一时间反映最新命题趋势。'
          },
          {
            num: '03',
            title: '精准解析',
            desc: '每道题目附带详细解析，知其然更知其所以然。'
          },
          {
            num: '04',
            title: '个性化推荐',
            desc: 'AI算法分析薄弱环节，智能推送针对性训练。'
          },
          {
            num: '05',
            title: '专家资料',
            desc: '由公安教育专家与一线民警组成教研团队，资料经命题研究、交叉校对与版本留痕后发布。'
          },
          {
            num: '06',
            title: '实时追踪学习情况',
            desc: '练习、模考、资料阅读与专注时长统一记录，生成周报与薄弱点提醒。'
          }
        ];
      }
    }
  })
</script>
<style lang="css" scoped>
  .about-page {
    min-height: 100vh;
    background: linear-gradient(180deg, #f8f9fc 0%, #f1f3f8 100%);
    font-family: 'Noto Sans SC', 'PingFang SC', 'Microsoft YaHei', sans-serif;
  }
  .about-main {
    max-width: 1200px;
    margin: 0 auto;
    padding: 24px 32px 40px;
  }
  /* Hero */
  .hero-section {
    background: linear-gradient(135deg, #1a2b5f 0%, #1e3470 50%, #1a2b5f 100%);
    border-radius: 24px;
    padding: 60px 40px;
    margin-bottom: 40px;
    position: relative;
    overflow: hidden;
    text-align: center;
  }
  .hero-section::before {
    content: '';
    position: absolute;
    top: -50%;
    left: -50%;
    width: 200%;
    height: 200%;
    background: radial-gradient(
      circle,
      rgba(196, 30, 58, 0.1) 0%,
      transparent 50%
    );
  }
  .hero-overlay {
    position: relative;
    z-index: 1;
  }
  .hero-title {
    font-size: 52px;
    font-weight: 900;
    color: #ffffff;
    margin: 0;
    letter-spacing: 6px;
    text-shadow: 0 4px 20px rgba(0, 0, 0, 0.3);
  }
  .hero-subtitle {
    font-size: 18px;
    color: rgba(255, 255, 255, 0.8);
    margin: 12px 0 32px;
    letter-spacing: 2px;
  }
  .hero-stats {
    display: flex;
    justify-content: center;
    gap: 60px;
  }
  .hero-stat {
    text-align: center;
  }
  .hs-number {
    display: block;
    font-size: 36px;
    font-weight: 900;
    color: #ffd700;
    font-family: 'DIN Alternate', 'SF Pro Display', sans-serif;
    font-variant-numeric: tabular-nums;
  }
  .hs-label {
    font-size: 13px;
    color: rgba(255, 255, 255, 0.7);
    margin-top: 4px;
  }
  /* Features */
  .section-title {
    display: flex;
    align-items: center;
    gap: 8px;
    font-size: 20px;
    font-weight: 800;
    color: #1a2b5f;
    margin: 0 0 24px;
  }
  .advantage-section .section-title {
    margin-bottom: 8px;
  }
  .section-subtitle {
    font-size: 14px;
    color: #5a6488;
    margin: 0 0 20px;
  }
  .feature-grid {
    display: grid;
    grid-template-columns: repeat(3, 1fr);
    gap: 20px;
    margin-bottom: 40px;
  }
  .feature-card {
    background: #ffffff;
    border-radius: 16px;
    padding: 28px;
    box-shadow: 0 2px 12px rgba(26, 43, 95, 0.05);
    transition: all 0.3s;
  }
  .feature-card.is-clickable {
    cursor: pointer;
  }
  .feature-card:hover {
    transform: translateY(-3px);
    box-shadow: 0 6px 24px rgba(26, 43, 95, 0.1);
  }
  .feature-card:focus-visible {
    outline: 2px solid #c41e3a;
    outline-offset: 2px;
  }
  .feat-icon {
    width: 52px;
    height: 52px;
    border-radius: 14px;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 24px;
    margin-bottom: 16px;
  }
  .feature-card h3 {
    font-size: 17px;
    font-weight: 700;
    color: #1a2b5f;
    margin: 0 0 8px;
  }
  .feature-card p {
    font-size: 13px;
    color: #5a6488;
    line-height: 1.6;
    margin: 0;
  }
  /* Advantages */
  .adv-grid {
    display: grid;
    grid-template-columns: repeat(2, 1fr);
    gap: 16px;
    margin-bottom: 40px;
  }
  .adv-card {
    background: #ffffff;
    border-radius: 16px;
    padding: 24px;
    display: flex;
    gap: 20px;
    box-shadow: 0 2px 10px rgba(26, 43, 95, 0.04);
  }
  .adv-num {
    font-size: 32px;
    font-weight: 900;
    color: #c41e3a;
    line-height: 1;
    min-width: 50px;
  }
  .adv-content h4 {
    font-size: 16px;
    font-weight: 700;
    color: #1a2b5f;
    margin: 0 0 6px;
  }
  .adv-content p {
    font-size: 13px;
    color: #5a6488;
    margin: 0;
    line-height: 1.5;
  }
  /* Team */
  .team-section {
    margin-bottom: 40px;
  }
  .team-content {
    background: #ffffff;
    border-radius: 16px;
    padding: 28px;
    box-shadow: 0 2px 12px rgba(26, 43, 95, 0.04);
  }
  .team-content p {
    font-size: 14px;
    color: #333;
    line-height: 1.8;
    margin: 0 0 12px;
  }
  .team-content p:last-child {
    margin-bottom: 0;
  }
  /* Footer */
  .about-footer {
    text-align: center;
    padding: 20px 0 0;
    border-top: 1px solid #e8eaf0;
  }
  .about-footer-links {
    display: flex;
    align-items: center;
    justify-content: center;
    flex-wrap: wrap;
    gap: 12px;
    margin-bottom: 10px;
  }
  .about-footer-links a {
    font-size: 12px;
    color: #8a8faa;
    text-decoration: none;
    transition: color 0.2s;
  }
  .about-footer-links a:hover {
    color: #c41e3a;
  }
  .about-footer p {
    font-size: 12px;
    color: #8a8faa;
    margin: 0;
  }
  /* Responsive */
  @media (max-width: 1024px) {
    .about-main {
      padding: 20px 24px 32px;
    }
    .hero-section {
      padding: 48px 32px;
    }
    .hero-stats {
      gap: 40px;
    }
    .feature-grid {
      grid-template-columns: repeat(2, 1fr);
    }
  }
  @media (max-width: 768px) {
    .about-main {
      padding: 16px;
    }
    .hero-section {
      padding: 40px 20px;
      border-radius: 20px;
    }
    .hero-title {
      font-size: 38px;
      letter-spacing: 3px;
    }
    .hero-subtitle {
      font-size: 15px;
      margin-bottom: 24px;
    }
    .feature-grid {
      grid-template-columns: 1fr;
      gap: 16px;
    }
    .adv-grid {
      grid-template-columns: 1fr;
      gap: 12px;
    }
    .feature-card {
      padding: 22px;
    }
    .section-title {
      font-size: 18px;
    }
    .about-footer-links {
      gap: 8px 12px;
    }
  }
  @media (max-width: 480px) {
    .hero-title {
      font-size: 32px;
    }
    .hero-stats {
      gap: 16px;
    }
    .hs-number {
      font-size: 26px;
    }
    .hs-label {
      font-size: 12px;
    }
  }
</style>
