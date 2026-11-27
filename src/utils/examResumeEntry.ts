/**
 * 考试页「暂退续考」注入（T62，2026-11-26）
 *
 * 为什么用 DOM 注入：`paper_answer.vue` 是 `.vtj` 低代码页，按 R3 禁止 AI 改 `<template>`。
 * 挂在这里做三件事（都只动运行时 DOM，不碰模板）：
 *   1. 顶栏显示「已用时 X 分」——来自 `GET /api/exams/{paper_id}/session` 的 elapsed_seconds，前端每秒走表；
 *   2. 顶栏加「暂时退出」——保存当前作答（`PUT /api/exams/{record_id}/progress`）后回上一页/资料页；
 *   3. 若是"续考"（session.status=ongoing 且已答 > 0），顶部提示"继续上次作答，已用时 X 分"。
 *
 * 容错：注入失败/接口失败一律静默降级，绝不能让答题页白屏。
 */

const SESSION_API = (paperId: number) => `/api/exams/${paperId}/session`;
const SAVE_API = (recordId: number) => `/api/exams/${recordId}/progress`;

let timerId: number | null = null;
let elapsedSeconds = 0;
let paperId: number | null = null;
let recordId: number | null = null;
let lastHref = '';

function authHeader(): Record<string, string> {
  try {
    const raw = localStorage.getItem('__VTJ_AUTH_STATE__');
    const st = raw ? JSON.parse(raw) : null;
    const token = st?.token || '';
    return token ? { Authorization: `Bearer ${token}` } : {};
  } catch {
    return {};
  }
}

function currentPaperId(): number | null {
  const m = /[?&]paper_id=(\d+)/.exec(window.location.hash || '');
  return m ? Number(m[1]) : null;
}

function onAnswerPage(): boolean {
  return (window.location.hash || '').includes('paper-answer');
}

/** 采集页面上已作答的记录（尽量宽松：读不到就返回空，后端会按空覆盖——所以只在能读到时才保存） */
function collectAnswers(): Array<{ question_id: number; answer: string }> {
  const out: Array<{ question_id: number; answer: string }> = [];
  try {
    const cards = Array.from(document.querySelectorAll('[data-question-id]')) as HTMLElement[];
    for (const el of cards) {
      const qid = Number(el.getAttribute('data-question-id'));
      const checked = el.querySelector('input[type=radio]:checked, input[type=checkbox]:checked') as HTMLInputElement | null;
      const text = el.querySelector('textarea, input[type=text]') as HTMLInputElement | null;
      const answer = checked?.value || text?.value || '';
      if (qid && answer) out.push({ question_id: qid, answer });
    }
  } catch {
    /* 忽略 */
  }
  return out;
}

/**
 * 取一个可挂载的容器：优先页面 header；**找不到就自己建右下角浮动条**。
 * 为什么必须退化：`.vtj` 低代码页的顶栏 class 不稳定（实测 3 个候选都匹配不到），
 * 依赖它就等于"注入时灵时不灵"。
 */
function getBar(): HTMLElement | null {
  const header = document.querySelector('header, .pa-header, .exam-header') as HTMLElement | null;
  if (header) return header;
  let bar = document.getElementById('ex-resume-bar');
  if (bar) return bar;
  bar = document.createElement('div');
  bar.id = 'ex-resume-bar';
  bar.style.cssText =
    'position:fixed;right:18px;bottom:22px;z-index:900;display:flex;align-items:center;gap:8px;' +
    'padding:8px 10px;border-radius:12px;background:#fff;border:1px solid #d5deec;' +
    'box-shadow:0 8px 24px rgba(15,23,42,.16);';
  document.body.appendChild(bar);
  return bar;
}

function ensureChip(): HTMLElement | null {
  let chip = document.getElementById('ex-resume-chip');
  if (chip) return chip;
  const bar = getBar();
  if (!bar) return null;
  chip = document.createElement('span');
  chip.id = 'ex-resume-chip';
  chip.style.cssText =
    'margin:0 10px;padding:3px 10px;border-radius:999px;background:#eef2f9;border:1px solid #d5deec;' +
    'color:#1a2b5f;font-size:12px;font-weight:600;line-height:1.6;';
  bar.appendChild(chip);
  return chip;
}

function ensureExitButton(): HTMLButtonElement | null {
  let btn = document.getElementById('ex-exit-btn') as HTMLButtonElement | null;
  if (btn) return btn;
  const bar = getBar();
  if (!bar) return null;
  btn = document.createElement('button');
  btn.id = 'ex-exit-btn';
  btn.type = 'button';
  btn.textContent = '暂时退出';
  btn.title = '保存作答并退出，下次进来可以继续';
  btn.style.cssText =
    'margin-right:10px;height:28px;padding:0 12px;border-radius:8px;border:1px solid #d5deec;' +
    'background:#fff;color:#1a2b5f;font-size:12.5px;font-weight:600;cursor:pointer;';
  btn.addEventListener('click', onExit);
  bar.appendChild(btn);
  return btn;
}

function ensureBanner(text: string): void {
  let el = document.getElementById('ex-resume-banner');
  if (!el) {
    el = document.createElement('div');
    el.id = 'ex-resume-banner';
    el.style.cssText =
      'position:sticky;top:0;z-index:9999;padding:8px 14px;background:#fff7e8;border-bottom:1px solid #f3d3ab;' +
      'color:#b45309;font-size:12.5px;font-weight:600;';
    el.style.position = 'fixed';
    el.style.top = '52px';  // 让开答题页自带顶栏，避免遮挡
    el.style.zIndex = '9999';
    el.style.left = '0';
    el.style.right = '0';
    document.body.appendChild(el);
  }
  if (el) el.textContent = text;
}

function fmtDuration(sec: number): string {
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  return h > 0 ? `${h} 小时 ${m} 分` : `${m} 分`;
}

function tick(): void {
  elapsedSeconds += 1;
  const chip = document.getElementById('ex-resume-chip');
  if (chip) chip.textContent = `已用时 ${fmtDuration(elapsedSeconds)}`;
}

async function onExit(): Promise<void> {
  const btn = document.getElementById('ex-exit-btn') as HTMLButtonElement | null;
  if (btn) {
    btn.disabled = true;
    btn.textContent = '保存中…';
  }
  try {
    const answers = collectAnswers();
    if (recordId && answers.length) {
      await fetch(SAVE_API(recordId), {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json', ...authHeader() },
        body: JSON.stringify(answers)
      });
    }
  } catch {
    /* 保存失败也允许退出（作答还在服务端上次的进度里） */
  } finally {
    if (timerId) window.clearInterval(timerId);
    timerId = null;
    const back = document.referrer && document.referrer.includes('#/') ? null : '/#/materials/gongzhuan';
    if (window.history.length > 1) window.history.back();
    else window.location.hash = back || '/#/materials/gongzhuan';
  }
}


/**
 * D74：低代码答题页打开时**不会**调 `POST /exams/{paper_id}/start`（实测只拉 /questions），
 * 于是没有作答记录 —— 「暂时退出」保存进度没 record_id、再进入也读不回。
 * 这里补一步：可进入但还没开始时，主动开考（接口自带"复用未完成记录"，重复调用安全）。
 */
async function autoStartIfNeeded(data: any): Promise<void> {
  if (!paperId) return;
  if (data?.status !== 'not_started' || !data?.can_enter) return;
  try {
    await fetch(`/api/exams/${paperId}/start`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...authHeader() },
      body: '{}'
    });
  } catch {
    /* 开考失败就让页面按原逻辑走，不阻断作答 */
  }
}

async function loadSession(): Promise<void> {
  if (!paperId) return;
  let data: any = null;
  try {
    const res = await fetch(SESSION_API(paperId), { headers: authHeader() });
    if (!res.ok) return;
    data = await res.json();
  } catch {
    return;
  }
  // D74：没记录就先开考，再重取 session（拿到 record_id 才能保存进度/续考）
  if (data?.status === 'not_started' && data?.can_enter) {
    await autoStartIfNeeded(data);
    try {
      const again = await fetch(SESSION_API(paperId), { headers: authHeader() });
      if (again.ok) data = await again.json();
    } catch {
      /* 忽略：退回第一次的数据 */
    }
  }

  const rec = data?.record;
  recordId = rec?.record_id ?? null;
  elapsedSeconds = Number(rec?.elapsed_seconds || 0);

  const chip = ensureChip();
  if (chip) chip.textContent = `已用时 ${fmtDuration(elapsedSeconds)}`;
  ensureExitButton();

  // 续考提示：只要是"进行中"就提示。不拿 answered_count 当条件——服务端 `exam_record.answered_count`
  // 在保存进度后不会立即回填（实测 answered=0），用它会导致"明明在续考却不提示"。
  if (data?.status === 'ongoing') {
    const done = Number(rec?.answered_count || 0);
    const total = Number(rec?.question_total || data?.question_count || 0);
    const tail = done > 0 ? `已完成 ${done}/${total} 题，` : '';
    ensureBanner(`继续上次作答（${tail}已用时 ${fmtDuration(elapsedSeconds)}）`);
  }

  if (timerId) window.clearInterval(timerId);
  timerId = window.setInterval(tick, 1000);
}

function scan(): void {
  if (!onAnswerPage()) {
    if (timerId) {
      window.clearInterval(timerId);
      timerId = null;
    }
    return;
  }
  const pid = currentPaperId();
  if (!pid) return;
  if (pid === paperId && document.getElementById('ex-resume-chip')) return;
  paperId = pid;
  void loadSession();
}

export function installExamResumeEntry(): void {
  const run = () => scan();
  const boot = () => {
    window.addEventListener('hashchange', () => {
      if (window.location.hash !== lastHref) {
        lastHref = window.location.hash;
        window.setTimeout(run, 800);
      }
    });
    lastHref = window.location.hash;
    window.setTimeout(run, 1200);
    // 答题页首次渲染可能晚于路由：兜底再看两次
    window.setTimeout(run, 2600);
    window.setTimeout(run, 4200);
  };
  if (document.readyState === 'complete' || document.readyState === 'interactive') boot();
  else window.addEventListener('DOMContentLoaded', boot);
}
