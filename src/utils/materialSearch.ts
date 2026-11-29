/**
 * 资料检索的共享纯函数（2026-11-25，方案 B）
 *
 * 为什么单独抽：电脑端与手机端都要「按空格拆词 + 高亮命中词」，
 * 两处各写一套必然会漂移（例如一处忘记转义就会出现 XSS）。
 * 这里只做纯字符串处理，不碰 DOM，可单测、可复用。
 */

/** 检索词上限：与后端 `keyword` 的 `max_length=50` 对齐 */
export const KEYWORD_MAX = 50;

/** 空白分词（全角空格也算），去空、去重、最多 5 个词，总长截到 50 */
export function splitKeywords(raw: string): string[] {
  const text = String(raw ?? '').slice(0, KEYWORD_MAX).trim();
  if (!text) return [];
  const seen = new Set<string>();
  const out: string[] = [];
  for (const w of text.split(/[\s\u3000]+/)) {
    if (!w) continue;
    const key = w.toLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    out.push(w);
    if (out.length >= 5) break;
  }
  return out;
}

function escapeHtml(text: string): string {
  return text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

/**
 * 把命中的词用 `<mark>` 包起来，返回**已转义**的 HTML。
 * 调用方必须用 `v-html`：内部已转义，不存在注入面（与 `sanitizeHtml` 的用途不同）。
 */
export function highlightHtml(text: string, words: readonly string[]): string {
  const src = String(text ?? '');
  if (!src) return '';
  const list = words.filter((w) => w).slice(0, 5);
  if (!list.length) return escapeHtml(src);

  // 先找出所有命中区间（长词优先，避免"公安"被"公"切碎）
  const sorted = [...list].sort((a, b) => b.length - a.length);
  const lower = src.toLowerCase();
  type Span = { start: number; end: number };
  const spans: Span[] = [];
  for (const w of sorted) {
    const needle = w.toLowerCase();
    let from = 0;
    while (from <= lower.length - needle.length) {
      const i = lower.indexOf(needle, from);
      if (i < 0) break;
      const end = i + needle.length;
      // 与已有区间重叠就跳过，保证不产生嵌套 <mark>
      if (!spans.some((s) => i < s.end && end > s.start)) spans.push({ start: i, end });
      from = i + needle.length;
    }
  }
  if (!spans.length) return escapeHtml(src);
  spans.sort((a, b) => a.start - b.start);

  let html = '';
  let cursor = 0;
  for (const s of spans) {
    if (s.start < cursor) continue;
    html += escapeHtml(src.slice(cursor, s.start));
    html += `<mark class="ms-hit">${escapeHtml(src.slice(s.start, s.end))}</mark>`;
    cursor = s.end;
  }
  html += escapeHtml(src.slice(cursor));
  return html;
}

/** 列表里的一句话摘要：把正文压成一行，方便手机端结果卡展示 */
export function snippet(text: string, max = 60): string {
  const flat = String(text ?? '').replace(/\s+/g, ' ').trim();
  return flat.length > max ? `${flat.slice(0, max)}…` : flat;
}

/**
 * 去掉 HTML 标签，只留文本（2026-11-25，题库检索用）。
 *
 * 题干的 `question_content` 里混着 `<p>` 与 `<img>`（富文本），直接 v-html 会把标签
 * 当内容显示出来（实测截图里真的出现了 `<p>本题考查…`）。这里先压成纯文本，
 * 再由 `highlightHtml` 统一转义 + 高亮，渲染路径只有一条。
 */
export function stripHtml(html: string): string {
  return String(html ?? '')
    .replace(/<img[^>]*>/gi, '［图］')
    .replace(/<br\s*\/?>/gi, ' ')
    .replace(/<\/p>/gi, ' ')
    .replace(/<[^>]+>/g, '')
    .replace(/&nbsp;/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();
}
