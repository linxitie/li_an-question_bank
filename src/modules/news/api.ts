/**
 * 每日新闻（news）域 API 封装（P2-33）。
 *
 * 所有请求复用 @/services/api/client 的唯一 axios 实例。
 * 后端新闻端点挂在 `/api/news`（api_surface.json 冻结口径），
 * 与客户端默认 baseURL `/api/v1` 不同，故请求层显式置空 baseURL。
 *
 * 阅读上报：详情端点 `GET /api/news/{id}` 本身即「阅读」动作，
 * 服务端按 (user_id, news_id) 去重后发布一次 E7 `news.read`；
 * 列表端点不发布任何事件。
 */
import { apiClient } from '@/services/api/client';

/** 本域统一客户端引用 */
export const newsClient = apiClient;

/** 新闻图片 */
export interface NewsImage {
  url?: string;
  order?: number;
}

/** 列表 / 详情共用的新闻条目 */
export interface NewsItem {
  id: number;
  title: string;
  url: string;
  source: string;
  category: string | null;
  business_category?: string;
  region?: string;
  region_level?: string;
  read_count?: number;
  publish_date: string | null;
  summary: string | null;
  content: string;
  images: NewsImage[];
  is_favorited: boolean;
  /** 后端权威已读标记（不来自 localStorage） */
  is_read: boolean;
  match_fields?: string[];
  ai_summary?: string;
  ai_exam_points?: string[];
  ai_entities?: Array<{ type: string; name: string }>;
  ai_risk_flags?: string[];
  ai_status?: string;
}

/** 列表查询参数（page / pageSize 由 store 做客户端分页，不发给后端） */
export interface NewsListQuery {
  page?: number;
  pageSize?: number;
  source?: string;
  category?: string;
  /** 标题/摘要/正文关键词，映射到后端 q 参数 */
  keyword?: string;
  /** 后端单次返回上限 1..50 */
  limit?: number;
}

export interface NewsListResult {
  items: NewsItem[];
  total: number;
}

export interface NewsSearchQuery {
  keyword?: string;
  business_category?: string;
  region?: string;
  region_level?: string;
  source?: string;
  unread?: boolean;
  page?: number;
  pageSize?: number;
}

export interface NewsSearchResult extends NewsListResult {
  page: number;
  page_size: number;
  has_more: boolean;
  filters: {
    keyword: string;
    business_category: string;
    region: string;
    region_level: string;
    unread: boolean;
  };
}

interface NewsRequestConfig {
  url: string;
  method: 'GET' | 'POST';
  params?: Record<string, unknown>;
}

async function request<T>(config: NewsRequestConfig): Promise<T> {
  const response = await newsClient.request<T>({ ...config, baseURL: '' });
  return response.data;
}

/** 查询新闻列表（只读，不上报阅读） */
export function fetchNewsList(
  query: NewsListQuery = {}
): Promise<NewsListResult> {
  return request<NewsListResult>({
    url: '/api/news',
    method: 'GET',
    params: {
      limit: query.limit ?? 20,
      source: query.source || undefined,
      category: query.category || undefined,
      q: query.keyword || undefined
    }
  });
}

/** 查询今日新闻（只读，不上报阅读） */
export function fetchNewsSearch(
  query: NewsSearchQuery = {}
): Promise<NewsSearchResult> {
  return request<NewsSearchResult>({
    url: '/api/news/search',
    method: 'GET',
    params: {
      keyword: query.keyword || undefined,
      business_category: query.business_category || undefined,
      region: query.region || undefined,
      region_level: query.region_level || undefined,
      source: query.source || undefined,
      unread: query.unread ? true : undefined,
      page: query.page ?? 1,
      page_size: query.pageSize ?? 20
    }
  });
}

/** 查询今日新闻（只读，不上报阅读） */
export function fetchTodayNews(
  limit = 20
): Promise<NewsListResult & { date?: string }> {
  return request<NewsListResult & { date?: string }>({
    url: '/api/news/today',
    method: 'GET',
    params: { limit }
  });
}

/**
 * 查询新闻详情。
 * 副作用：登录用户首次打开即由后端记录已读并发布一次 `news.read`；
 * 同篇再次请求不会再发事件。
 */
export function fetchNewsDetail(id: string | number): Promise<NewsItem> {
  return request<NewsItem>({
    url: `/api/news/${id}`,
    method: 'GET'
  });
}

/** 刷新新闻列表（等同重新拉取，供页面「刷新」入口复用） */
export function refreshNews(
  query: NewsListQuery = {}
): Promise<NewsListResult> {
  return fetchNewsList(query);
}

/** 时间线条目（只含已发布新闻的展示字段） */
export interface NewsTimelineItem {
  news_id: number;
  title: string;
  source: string;
  category: string | null;
  url: string;
  ai_summary: string;
  is_favorited?: boolean;
}

export interface NewsTimelineGroup {
  date: string;
  items: NewsTimelineItem[];
}

export interface NewsTimelineResult {
  total: number;
  items: NewsTimelineGroup[];
}

/** 按发布日期分组的时间线；与列表共用 /api/news，避免两端口径不一致 */
export async function fetchNewsTimeline(
  limit = 50
): Promise<NewsTimelineResult> {
  const result = await fetchNewsList({ limit: Math.min(limit, 50) });
  const groupMap = new Map<string, NewsTimelineItem[]>();
  for (const item of result.items) {
    const date = (item.publish_date || '未标注日期').slice(0, 10);
    const mapped: NewsTimelineItem = {
      news_id: item.id,
      title: item.title,
      source: item.source,
      category: item.category,
      url: item.url,
      ai_summary: item.ai_summary || item.summary || '',
      is_favorited: item.is_favorited
    };
    const bucket = groupMap.get(date);
    if (bucket) bucket.push(mapped);
    else groupMap.set(date, [mapped]);
  }
  return {
    total: result.total,
    items: Array.from(groupMap, ([date, items]) => ({ date, items }))
  };
}

export interface NewsDigestCategory {
  category: string;
  category_code: string | null;
  count: number;
}

export interface NewsDigestResult {
  date: string;
  total: number;
  page: number;
  page_size: number;
  has_more: boolean;
  categories: NewsDigestCategory[];
  items: NewsTimelineItem[];
}

/** 指定日期、分页的新闻日报；day 省略时后端取最近发布日 */
export function fetchNewsDigest(
  day = '',
  page = 1,
  limit = 20
): Promise<NewsDigestResult> {
  return request<NewsDigestResult>({
    url: '/api/news/digest',
    method: 'GET',
    params: { day: day || undefined, page, limit }
  });
}

export interface NewsFavoriteResult {
  favorited: boolean;
  message: string;
}

/** 收藏/取消收藏新闻 */
export function toggleNewsFavorite(id: number): Promise<NewsFavoriteResult> {
  return request<NewsFavoriteResult>({
    url: `/api/news/${id}/favorite`,
    method: 'POST'
  });
}
