// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest';
import { flushPromises, mount } from '@vue/test-utils';
import MaterialDocViewer from '../MaterialDocViewer.vue';
import type { MaterialFileItem, MaterialPaperMeta } from '@/modules/library/api';

/**
 * P1-a 原件查看器（2026-11-24）的渲染契约。
 *
 * 三条底线各有一条用例守着：
 *  · docx 走服务端 HTML（不在前端解析、不 inline）；
 *  · pdf 走服务端逐页 PNG（`<img src>` 只拿 ObjectURL，绝不出现 iframe/embed）；
 *  · 页数只显示后端给的真实值 + 来源标注，取不到显示「未记录」（不估算）。
 *
 * 网络一律 mock：组件自己发请求，测试只验"调没调、渲染对不对"。
 */
vi.mock('@/modules/library/api', async (orig) => {
  const actual = await orig<typeof import('@/modules/library/api')>();
  return {
    ...actual,
    fetchMaterialDocxHtml: vi.fn(async () => ({
      html: '<h2>第一章 公安执法依据</h2><p>执法依据正文</p>',
      word_count: 14119,
      chapters: [],
      pages: null,
      pages_source: null
    })),
    fetchAuthedDataUrl: vi.fn(async () => 'data:image/png;base64,AAAA')
  };
});

function file(over: Partial<MaterialFileItem> = {}): MaterialFileItem {
  return {
    file_id: 7,
    file_name: '2017年多省联考《公安专业科目》考试.docx',
    file_ext: 'docx',
    mime_type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    size: 728000,
    size_label: '711 KB',
    sha256_short: 'abc123def456',
    role: 'primary',
    role_label: '主文件',
    source: 'import',
    download_url: '/api/materials/files/7/download',
    uploaded_at: '2026-11-24 10:00',
    preview_kind: 'docx',
    ...over
  };
}

const pdfFile = (over: Partial<MaterialFileItem> = {}) =>
  file({
    file_id: 4,
    file_name: '2024年国考《公安专业科目》真题.pdf',
    file_ext: 'pdf',
    preview_kind: 'pdf',
    download_url: '/api/materials/files/4/download',
    ...over
  });

const paper = (over: Partial<MaterialPaperMeta> = {}): MaterialPaperMeta => ({
  paper_code: 'GZ-2024-GK-T',
  year: 2024,
  region_name: '国考',
  region_code: 'GK',
  book_kind_label: '题本',
  volume: null,
  meta_label: '2024 · 国考 · 题本',
  exam_paper_id: 2,
  question_count: 100,
  total_score: 100,
  duration: 120,
  paper_type: 'PUBLISHED',
  answerable: true,
  type_breakdown: [
    { type_label: '单选题', count: 70, score: 70 },
    { type_label: '多选题', count: 30, score: 30 }
  ],
  ...over
});

describe('MaterialDocViewer 讲义（docx）', () => {
  it('拉取服务端 HTML 并按纸面渲染；信息卡给字数 / 页数（LibreOffice 排版）/ 章节', async () => {
    const w = mount(MaterialDocViewer, {
      props: {
        files: [file()],
        doc: { word_count_label: '1.41 万字', pages: 15, pages_source: 'libreoffice', chapter_count: 1 }
      }
    });
    await flushPromises();

    expect(w.find('.mdv-html').html()).toContain('执法依据正文');
    // 底线③：不出现 iframe/embed/object（docx 不 inline）
    expect(w.html()).not.toMatch(/<(iframe|embed|object)/i);

    const info = w.find('.mdv-info').text();
    expect(info).toContain('1.41 万字');
    expect(info).toContain('15 页');
    // 2026-11-24 用户要求去掉括号后缀：来源改挂 title 悬浮提示
    expect(info).not.toContain('LibreOffice 排版');
    expect(w.find('.mdv-info__item[title]').attributes('title')).toContain('LibreOffice');
    expect(info).toContain('1 章');
  });

  it('页数取不到时显示「未记录」，不编数字（Q7）', async () => {
    const w = mount(MaterialDocViewer, {
      props: { files: [file()], doc: { word_count_label: '', pages: null, pages_source: null, chapter_count: 0 } }
    });
    await flushPromises();
    expect(w.find('.mdv-info').text()).toContain('未记录');
    expect(w.find('.mdv-info').text()).not.toMatch(/\d+ 页/);
  });

  it('服务端解析失败时给错误提示而不是空白', async () => {
    const api = await import('@/modules/library/api');
    vi.mocked(api.fetchMaterialDocxHtml).mockRejectedValueOnce(new Error('该 docx 无法解析为可读正文，请下载原件'));
    const w = mount(MaterialDocViewer, { props: { files: [file()] } });
    await flushPromises();
    expect(w.find('.mdv-error').text()).toContain('无法解析');
  });
});

describe('MaterialDocViewer 试卷（pdf）', () => {
  it('按页取服务端 PNG，页码可翻页，且不出现浏览器 PDF 阅读器', async () => {
    const api = await import('@/modules/library/api');
    const w = mount(MaterialDocViewer, {
      props: {
        files: [pdfFile()],
        doc: { pages: 29, pages_source: 'pdf' },
        paper: paper()
      }
    });
    await flushPromises();

    expect(vi.mocked(api.fetchAuthedDataUrl)).toHaveBeenCalledWith('/api/materials/files/4/pdf/page/1');
    expect(w.find('.mdv-pageimg').attributes('src')).toBe('data:image/png;base64,AAAA');
    expect(w.html()).not.toMatch(/<(iframe|embed|object)/i);
    expect(w.find('.mdv-pg__now').text()).toContain('共 29 页');

    // 信息卡：题量 / 总分 / 题型分布 / 页数（来源只在 title 里，不再挂括号后缀）
    const info = w.find('.mdv-info').text();
    expect(info).toContain('100 题');
    expect(info).toContain('100 分');
    expect(info).toContain('单选题 70 题');
    expect(info).not.toContain('PDF 真实页数');
    expect(w.find('.mdv-info__item[title]').attributes('title')).toContain('PDF');

    // 翻到下一页 → 页码 +1，重新取图
    const btns = w.findAll('.mdv-pg');
    await btns[1].trigger('click');
    await flushPromises();
    expect(vi.mocked(api.fetchAuthedDataUrl)).toHaveBeenLastCalledWith('/api/materials/files/4/pdf/page/2');
    expect(w.find('.mdv-pg__now').text()).toContain('第 2 页');
  });

  it('第 1 页时「上一页」不可点；末页时「下一页」不可点', async () => {
    const w = mount(MaterialDocViewer, {
      props: { files: [pdfFile()], doc: { pages: 2, pages_source: 'pdf' } }
    });
    await flushPromises();
    const btns = w.findAll('.mdv-pg');
    expect(btns[0].attributes('disabled')).toBeDefined();
    await btns[1].trigger('click');
    await flushPromises();
    expect(btns[1].attributes('disabled')).toBeDefined();
  });
});

describe('MaterialDocViewer 边缘情形', () => {
  it('不支持预览的格式给明确提示', async () => {
    const w = mount(MaterialDocViewer, {
      props: { files: [file({ file_ext: 'zip', preview_kind: 'other', file_name: '附件.zip' })] }
    });
    await flushPromises();
    expect(w.text()).toContain('不支持系统内预览');
  });

  it('没有原件时给空态', async () => {
    const w = mount(MaterialDocViewer, { props: { files: [] } });
    await flushPromises();
    expect(w.text()).toContain('没有可预览的原件');
  });

  it('多原件时出现切换条，点击切换会重新加载', async () => {
    const api = await import('@/modules/library/api');
    const w = mount(MaterialDocViewer, {
      props: { files: [file(), file({ file_id: 8, file_name: '第二份.docx' })] }
    });
    await flushPromises();
    const tabs = w.findAll('.mdv-tab');
    expect(tabs.length).toBe(2);
    vi.mocked(api.fetchMaterialDocxHtml).mockClear();
    await tabs[1].trigger('click');
    await flushPromises();
    expect(vi.mocked(api.fetchMaterialDocxHtml)).toHaveBeenCalledWith(8);
  });
});

/**
 * P1-M2（2026-11-24）放大/缩小：手机上要能把 A4 页图放大看。
 *
 * 口径：
 *  · 默认 100% = 适应宽度；＋/− 走固定档位（0.8/1/1.25/1.5/1.75/2/2.5/3），到顶到底禁用；
 *  · pdf/图片放大 = 改图宽百分比（父框内滚动）；docx 放大 = 只放大字号；
 *  · 双击页图在 1x ↔ 2x 之间切换；点百分比回到 100%。
 */
describe('放大 / 缩小', () => {
  it('pdf：100% 起步，点两次「＋」到 150% 且图宽变 150%', async () => {
    const w = mount(MaterialDocViewer, {
      props: { files: [pdfFile()], doc: { pages: 29, pages_source: 'pdf' } }
    });
    await flushPromises();
    expect(w.find('.mdv-zoom__val').text()).toBe('100%');

    const plus = w.findAll('.mdv-zoom__btn')[1];
    await plus.trigger('click');
    await plus.trigger('click');
    expect(w.find('.mdv-zoom__val').text()).toBe('150%');
    expect(w.find('.mdv-pageimg').attributes('style') || '').toContain('width: 150%');
    // 放大后页框可滚动
    expect(w.find('.mdv-pagebox').classes()).toContain('is-zoomed');
  });

  it('点百分比回到适应宽度；±按钮在两端禁用', async () => {
    const w = mount(MaterialDocViewer, {
      props: { files: [pdfFile()], doc: { pages: 3, pages_source: 'pdf' } }
    });
    await flushPromises();
    const minus = w.findAll('.mdv-zoom__btn')[0];
    // 100% → 80% → 已到最小，再点仍然是 80%
    await minus.trigger('click');
    expect(w.find('.mdv-zoom__val').text()).toBe('80%');
    await minus.trigger('click');
    expect(w.find('.mdv-zoom__val').text()).toBe('80%');
    expect(minus.attributes('disabled')).toBeDefined();

    await w.find('.mdv-zoom__val').trigger('click');
    expect(w.find('.mdv-zoom__val').text()).toBe('100%');
    expect(w.find('.mdv-pagebox').classes()).not.toContain('is-zoomed');
  });

  it('双击页图在 100% 与 200% 之间切换', async () => {
    const w = mount(MaterialDocViewer, {
      props: { files: [pdfFile()], doc: { pages: 5, pages_source: 'pdf' } }
    });
    await flushPromises();
    await w.find('.mdv-pagebox').trigger('dblclick');
    expect(w.find('.mdv-zoom__val').text()).toBe('200%');
    await w.find('.mdv-pagebox').trigger('dblclick');
    expect(w.find('.mdv-zoom__val').text()).toBe('100%');
  });

  it('docx：放大只改字号，不动纸面宽度', async () => {
    const w = mount(MaterialDocViewer, {
      props: { files: [file()], doc: { word_count_label: '1.41 万字', pages: 15, pages_source: 'libreoffice' } }
    });
    await flushPromises();
    const plus = w.findAll('.mdv-zoom__btn')[1];
    await plus.trigger('click');
    await plus.trigger('click'); // 150%
    const style = w.find('.mdv-html').attributes('style') || '';
    expect(style).toContain('font-size: 20.3px'); // 13.5 × 1.5
    expect(w.find('.mdv-paper').attributes('style') || '').not.toContain('width');
  });

  it('切换原件时缩放回到 100%', async () => {
    const w = mount(MaterialDocViewer, {
      props: { files: [pdfFile(), pdfFile({ file_id: 9, file_name: '第二份.pdf' })], doc: { pages: 9, pages_source: 'pdf' } }
    });
    await flushPromises();
    await w.findAll('.mdv-zoom__btn')[1].trigger('click'); // 125%
    expect(w.find('.mdv-zoom__val').text()).toBe('125%');
    await w.findAll('.mdv-tab')[1].trigger('click');
    await flushPromises();
    expect(w.find('.mdv-zoom__val').text()).toBe('100%');
  });
});
