/** 新闻搜索关键词高亮：先转义 HTML，再添加 <mark>，避免 XSS。 */

function escapeHtml(value: string): string {
  return value
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

export function highlightKeyword(text: string | null | undefined, keyword: string): string {
  const value = escapeHtml(text || '');
  const term = keyword.trim();
  if (!term) return value;
  return value.replace(
    new RegExp(`(${escapeRegExp(escapeHtml(term))})`, 'gi'),
    '<mark>$1</mark>'
  );
}
