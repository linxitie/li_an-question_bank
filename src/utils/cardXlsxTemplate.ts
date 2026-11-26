/**
 * xlsx 卡片导入的「空表头模板」（2026-11-25，用户需求②）
 *
 * 为什么放前端生成：模板就是一个只有表头的空表，没必要为它加后端接口；
 * `xlsx` 已是既有依赖（0.18.5），这里**动态 import**，只落在本弹窗的异步块里，
 * 不打进主包（`xlsx` 压缩后 ~400KB，管理端首屏不该背）。
 *
 * 表头必须与 `guessXlsxMapping` 的关键词表（`src/utils/cardXlsx.ts:33-39`）同源，
 * 用户下完直接填空，选文件后能自动认出正面 / 背面 / 分类 / 考点 / 封面；
 * 否则用户会得到"模板都认不出"的体验——所以两个文件改一处必须同步另一处。
 */

/** 模板表头（顺序即列序，第 5 列「封面」可留空） */
export const CARD_TEMPLATE_HEADERS = ['正面', '背面', '分类', '考点', '封面'] as const;

/** 下载时用的文件名 */
export const CARD_TEMPLATE_FILENAME = '卡片导入模板.xlsx';

const XLSX_MIME = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet';

/** 列宽（字符宽），让表头不至于挤成一坨 */
const COL_WIDTHS = [24, 48, 12, 16, 10];

/**
 * 生成模板文件的字节（拆出来便于单测：不碰 DOM）。
 * 只写表头、不写示例行——按用户要求"只有表头的表格"。
 */
export async function buildCardTemplateBytes(): Promise<ArrayBuffer> {
  const XLSX = await import('xlsx');
  const sheet = XLSX.utils.aoa_to_sheet([[...CARD_TEMPLATE_HEADERS]]);
  sheet['!cols'] = COL_WIDTHS.map((wch) => ({ wch }));
  const book = XLSX.utils.book_new();
  XLSX.utils.book_append_sheet(book, sheet, '卡片');
  return XLSX.write(book, { bookType: 'xlsx', type: 'array' }) as ArrayBuffer;
}

/** 触发浏览器下载（`a[download]`，不涉及 CSP 的 img/script 指令） */
export async function downloadCardTemplate(filename: string = CARD_TEMPLATE_FILENAME): Promise<string> {
  const bytes = await buildCardTemplateBytes();
  const blob = new Blob([bytes], { type: XLSX_MIME });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  a.rel = 'noopener';
  document.body.appendChild(a);
  a.click();
  a.remove();
  // 立刻 revoke 在部分浏览器会取消下载，延后一拍回收
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
  return filename;
}
