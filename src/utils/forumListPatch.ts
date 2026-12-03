/**
 * 论坛帖子列表显示补丁（2026-12-02）：
 * - 三端列表不再展示标题（主列表 + 今日热门 + 我的帖子）；
 * - 管理端正文摘要 HTML 转纯文本，字号 2 倍；
 * - 不再显示「无正文/无标题」占位：空内容且无附件的行直接移除。
 * 通过运行时 DOM 补丁实现，避免改 .vtj 模板（R3）。
 */
let started = false;
let timer = 0;

function plainText(raw: string): string {
  const doc = new DOMParser().parseFromString(String(raw || ''), 'text/html');
  return (doc.body.textContent || '').replace(/\s+/g, ' ').trim();
}

function removeIfEmpty(row: HTMLElement): void {
  const text = (row.textContent || '').replace(/\s+/g, '');
  if (!text.includes('无正文') && !text.includes('无标题')) return;
  const hasMedia = Boolean(row.querySelector('.row-media,.attachments,.attachment img,.pc-file'));
  if (!hasMedia) row.remove();
}

function apply(): void {
  document.querySelectorAll('.post-title,.tf-title,.hot-title,.my-post-title,.right-title,.cell-post .t,.ttl')
    .forEach((el) => el.remove());

  // 兜底：所有页面的标题/空态不再显示「（无标题）」「（无正文）」。
  document.querySelectorAll('h1,h2,h3,h4,strong,b,a,span,div').forEach((el) => {
    if (el.children.length) return;
    const text = (el.textContent || '').trim();
    if (/^[（(]?无标题[）)]?$/.test(text) || /^[（(]?无正文[）)]?$/.test(text)) el.remove();
  });

  document.querySelectorAll('.cell-post .e').forEach((el) => {
    const row = el as HTMLElement;
    row.textContent = plainText(row.textContent || '').slice(0, 90);
    // 2026-12-02 用户要求：在当前 24px 基础上再缩一半，回到 12px。
    row.style.fontSize = '12px';
    row.style.lineHeight = '1.6';
    row.style.color = '#3d4b60';
  });

  document.querySelectorAll('.post-item,.hot-item,.my-post-item,.tf-card,.right-item').forEach((el) => {
    removeIfEmpty(el as HTMLElement);
  });
  document.querySelectorAll('tr.post-row').forEach((el) => {
    const cell = el.querySelector('.cell-post');
    if (cell) removeIfEmpty(cell as HTMLElement);
  });
}

function schedule(): void {
  window.clearTimeout(timer);
  timer = window.setTimeout(apply, 80);
}

let autoTimer = 0;

export function applyForumListPatch(): void {
  apply();
  if (!autoTimer) autoTimer = window.setInterval(apply, 800);
  if (started) return;
  started = true;
  const observer = new MutationObserver(schedule);
  observer.observe(document.body, { childList: true, subtree: true });
}
// 模块被 App 引入即启动一次兜底观察；Vue 异步渲染列表后仍能收敛。
if (typeof window !== 'undefined') {
  window.setTimeout(() => applyForumListPatch(), 0);
}
