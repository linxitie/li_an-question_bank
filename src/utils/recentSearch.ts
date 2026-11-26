/**
 * 「最近搜索」的本地存取（2026-11-25，D21）
 *
 * 为什么单独抽：手机端已有实现，现在电脑端（D21 追加）与管理端（D20 统一）都要用，
 * 三处各写一遍 key 就一定会漂移，所以统一到一个模块 + 一个 key。
 * 隐私模式下 localStorage 可能抛异常，全部 try/catch 兜住。
 */

const KEY = 'li_an:materials:recent-search';
const MAX = 5;

export function loadRecentSearches(): string[] {
  try {
    const raw = localStorage.getItem(KEY);
    if (!raw) return [];
    const arr = JSON.parse(raw);
    return Array.isArray(arr) ? arr.filter((x) => typeof x === 'string').slice(0, MAX) : [];
  } catch {
    return [];
  }
}

export function pushRecentSearch(word: string): string[] {
  const w = String(word ?? '').trim();
  if (!w) return loadRecentSearches();
  const next = [w, ...loadRecentSearches().filter((x) => x !== w)].slice(0, MAX);
  try {
    localStorage.setItem(KEY, JSON.stringify(next));
  } catch {
    /* ignore */
  }
  return next;
}

export function clearRecentSearches(): void {
  try {
    localStorage.removeItem(KEY);
  } catch {
    /* ignore */
  }
}

export { KEY as RECENT_SEARCH_KEY, MAX as RECENT_SEARCH_MAX };
