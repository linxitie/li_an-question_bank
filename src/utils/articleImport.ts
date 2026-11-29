/**
 * 「文章」解析入库链路（2026-11-25，D10）
 *
 * 为什么单独抽出来：原来这条链路只存在于 `ArticleBatchUpload.vue`（那个入口已按用户要求下线）。
 * 但「批量导入」的直传通道只留原件、不抽正文；文章要能出正文就必须走
 * `上传 → 轮询 parse_status（扫描件含 OCR）→ 确认入库` 三步。
 * 抽成纯函数后，「导入资料」在 type=article 时直接复用，不必再挂第二个弹窗。
 *
 * 失败口径（与原实现保持一致）：
 *   · 上传 409「重复」→ `duplicate`（不算失败，列表可见已有资料）
 *   · 解析 `failed` / 超时 → `failed`，原因原样带回
 *   · 确认入库 `created=false` → `duplicate`
 */
import {
  confirmMaterialImport,
  fetchMaterialImportStatus,
  importMaterialFile,
  type LibrarySubject
} from '@/modules/library/api';
import { errorMessage } from '@/utils/apiError';
import { ocrResultNote, type OcrProgress } from '@/utils/ocrProgress';

export type ArticleImportKind = 'ok' | 'duplicate' | 'failed';

export interface ArticleImportOutcome {
  kind: ArticleImportKind;
  /** 新建成功的资料 id */
  materialId: number | null;
  /** 失败/跳过原因 */
  error?: string;
  /** 成功时的补充说明（如「扫描件已 OCR · 12 页」） */
  note?: string;
}

export interface ArticleImportHooks {
  /** 进入解析等待（含轮询进度，每 2.5s 一次） */
  onParsing?: (info: { elapsed?: number; progress: OcrProgress | null }) => void;
  /** 解析完成、开始确认入库 */
  onConfirming?: () => void;
  /** 上传请求已返回 import_id（此时可以认为"传完了"） */
  onUploaded?: (importId: number) => void;
}

/** 轮询间隔与上限：与后端 1800s 上限对齐（24 页扫描件实测 3.4–6.6 分钟） */
export const ARTICLE_POLL_INTERVAL_MS = 2500;
export const ARTICLE_POLL_MAX = 720;

const sleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));

/** 文件名去掉扩展名 → 标题（与旧链路一致，截断 200 字） */
export function articleTitleFromFile(name: string): string {
  return name.replace(/\.[^.]+$/, '').slice(0, 200) || name;
}

/** 上传 + 等解析 + 确认入库，返回结构化结果（不抛异常，便于逐行渲染） */
export async function importArticleWithParse(
  file: File,
  opts: { subject: LibrarySubject; publish?: boolean; title?: string; category?: string },
  hooks: ArticleImportHooks = {}
): Promise<ArticleImportOutcome> {
  let importId = 0;
  try {
    const up = await importMaterialFile(file);
    importId = up.import_id;
    hooks.onUploaded?.(importId);
    if (up.parse_status === 'failed') {
      return { kind: 'failed', materialId: null, error: up.error_message || '解析失败' };
    }
  } catch (e) {
    const msg = errorMessage(e, '上传失败');
    // 后端对「同名 + 同大小 + 同 sha256」的历史导入返回 409，文案里带"重复"字样
    if (msg.includes('重复') || msg.includes('已经')) {
      return { kind: 'duplicate', materialId: null, error: msg };
    }
    return { kind: 'failed', materialId: null, error: msg };
  }

  // ---- 等解析 ----
  let note = '';
  for (let i = 0; i < ARTICLE_POLL_MAX; i += 1) {
    let res;
    try {
      res = await fetchMaterialImportStatus(importId);
    } catch (e) {
      return { kind: 'failed', materialId: null, error: errorMessage(e, '查询解析进度失败') };
    }
    if (res.parse_status === 'success') {
      note = ocrResultNote(res.progress as OcrProgress | undefined) || '';
      break;
    }
    if (res.parse_status !== 'processing') {
      return {
        kind: 'failed',
        materialId: null,
        error: res.error_message || `解析失败（${res.parse_status}）`
      };
    }
    hooks.onParsing?.({ elapsed: res.elapsed_seconds, progress: (res.progress as OcrProgress) || null });
    await sleep(ARTICLE_POLL_INTERVAL_MS);
    if (i === ARTICLE_POLL_MAX - 1) {
      return {
        kind: 'failed',
        materialId: null,
        error: '解析超时（>30 分钟），请稍后在导入记录里重试或拆分文件'
      };
    }
  }

  // ---- 确认入库 ----
  hooks.onConfirming?.();
  try {
    const res = await confirmMaterialImport(importId, {
      subject: opts.subject,
      type: 'article',
      title: opts.title || articleTitleFromFile(file.name),
      category: opts.category || undefined,
      publish: opts.publish
    });
    if (!res.created) {
      return { kind: 'duplicate', materialId: null, error: '内容重复，未新建' };
    }
    return { kind: 'ok', materialId: res.material_ids?.[0] ?? null, note };
  } catch (e) {
    return { kind: 'failed', materialId: null, error: errorMessage(e, '入库失败') };
  }
}
