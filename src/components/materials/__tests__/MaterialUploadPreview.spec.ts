// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest';
import { flushPromises, mount } from '@vue/test-utils';
import MaterialUploadPreview from '../MaterialUploadPreview.vue';

/**
 * P1-d/P1-e 上传前临时预览弹窗（2026-11-24）。
 *
 * 关键契约：
 *  · 只在 `open` 且有 `file` 时才打请求（关着不能偷偷上传）；
 *  · docx 渲染服务端 HTML，页数不编（临时预览不算页数）；
 *  · pdf 逐页取图走 `fetchAuthedDataUrl`（CSP 只允许 data:）；
 *  · 后端给 notice 时展示提示而不是报错。
 */
vi.mock('@/modules/library/api', async (orig) => {
  const actual = await orig<typeof import('@/modules/library/api')>();
  return {
    ...actual,
    previewMaterialFileTmp: vi.fn(),
    fetchAuthedDataUrl: vi.fn(async () => 'data:image/png;base64,AAAA')
  };
});

function mkFile(name = '2024 国考.docx'): File {
  return new File([new Uint8Array(2048)], name, { type: 'application/octet-stream' });
}

const docxPayload = {
  token: 'a'.repeat(32),
  file_name: '2024 国考.docx',
  ext: 'docx',
  size: 2048,
  kind: 'docx',
  pages: null,
  pages_source: null,
  expires_in: 3600,
  html: '<h2>第一章 行政执法程序</h2><p>正文</p>',
  word_count: 120,
  chapters: []
};

const pdfPayload = {
  token: 'b'.repeat(32),
  file_name: '2024 国考.pdf',
  ext: 'pdf',
  size: 1354909,
  kind: 'pdf',
  pages: 29,
  pages_source: 'pdf',
  page_url: '/api/materials/admin/preview/tmp/x/pdf/page/1',
  page_url_tpl: '/api/materials/admin/preview/tmp/x/pdf/page/{page_no}',
  expires_in: 3600
};

describe('MaterialUploadPreview', () => {
  it('关闭状态下不发请求、不渲染面板', async () => {
    const api = await import('@/modules/library/api');
    mount(MaterialUploadPreview, { props: { open: false, file: mkFile() }, attachTo: document.body });
    await flushPromises();
    expect(vi.mocked(api.previewMaterialFileTmp)).not.toHaveBeenCalled();
    expect(document.body.querySelector('.mup-panel')).toBeNull();
  });

  it('docx：渲染服务端 HTML + 字数，且不出现页数', async () => {
    const api = await import('@/modules/library/api');
    vi.mocked(api.previewMaterialFileTmp).mockResolvedValueOnce(docxPayload as never);
    mount(MaterialUploadPreview, { props: { open: true, file: mkFile() }, attachTo: document.body });
    await flushPromises();
    const html = document.body.querySelector('.mup-html');
    expect(html?.innerHTML).toContain('第一章 行政执法程序');
    const info = document.body.querySelector('.mup-info')?.textContent || '';
    expect(info).toContain('120 字');
    expect(document.body.textContent).not.toContain('共 0 页');
  });

  it('pdf：按模板取第 1 页，页数只写数字（不带括号后缀）', async () => {
    const api = await import('@/modules/library/api');
    vi.mocked(api.previewMaterialFileTmp).mockResolvedValueOnce(pdfPayload as never);
    mount(MaterialUploadPreview, { props: { open: true, file: mkFile('2024 国考.pdf') }, attachTo: document.body });
    await flushPromises();
    expect(vi.mocked(api.fetchAuthedDataUrl)).toHaveBeenCalledWith(
      expect.stringContaining('/api/materials/admin/preview/tmp/')
    );
    const info = document.body.querySelector('.mup-info')?.textContent || '';
    expect(info).toContain('29 页');
    expect(info).not.toContain('（');
    const img = document.body.querySelector('.mup-pageimg');
    expect(img?.getAttribute('src')).toBe('data:image/png;base64,AAAA');
  });

  it('解析不了时展示后端 notice，不把它当错误', async () => {
    const api = await import('@/modules/library/api');
    vi.mocked(api.previewMaterialFileTmp).mockResolvedValueOnce({
      ...pdfPayload,
      pages: null,
      notice: '该 PDF 无法读取页数（可能已损坏或加密），上传前无法预览'
    } as never);
    mount(MaterialUploadPreview, { props: { open: true, file: mkFile('坏.pdf') }, attachTo: document.body });
    await flushPromises();
    expect(document.body.querySelector('.mup-notice')?.textContent).toContain('无法读取页数');
    expect(document.body.querySelector('.mup-error')).toBeNull();
  });

  it('请求失败时给错误提示（例如超过 10MB）', async () => {
    const api = await import('@/modules/library/api');
    vi.mocked(api.previewMaterialFileTmp).mockRejectedValueOnce(new Error('文件超过 10MB，暂不提供上传前预览'));
    mount(MaterialUploadPreview, { props: { open: true, file: mkFile('大.pdf') }, attachTo: document.body });
    await flushPromises();
    expect(document.body.querySelector('.mup-error')?.textContent).toContain('10MB');
  });
});
