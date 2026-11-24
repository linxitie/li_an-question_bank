// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest';
import { flushPromises, mount } from '@vue/test-utils';
import MaterialPreviewDrawer from '../MaterialPreviewDrawer.vue';
import type { MaterialPreview } from '@/modules/library/api';
// B1：点「下载」会走鉴权 fetch，这里整体替掉，只验组件调不调
// P1-a/P1-c（2026-11-24）：抽屉里嵌了原件查看器，那两条网络也要替掉
vi.mock('@/modules/library/api', async (orig) => {
  const actual = await orig<typeof import('@/modules/library/api')>();
  return {
    ...actual,
    downloadMaterialFile: vi.fn(async () => undefined),
    fetchMaterialDocxHtml: vi.fn(async () => ({
      html: '<h2>第一章 公安执法依据</h2><p>讲义正文</p>',
      word_count: 14119,
      chapters: [],
      pages: null,
      pages_source: null
    })),
    fetchAuthedDataUrl: vi.fn(async () => 'data:image/png;base64,AAAA')
  };
});

/**
 * A3 预览抽屉的渲染契约。
 *
 * 组件用 `<Teleport to="body">` 挂载，所以断言一律查 `document.body`（而不是 wrapper.find）。
 * 只测"类型分支对不对 / 关闭事件发没发"，像素交给 `/admin/dev/style` 走查。
 */
function base(over: Partial<MaterialPreview> = {}): MaterialPreview {
  return {
    id: 115,
    type: 'card',
    type_label: '知识卡片',
    title: '继续盘问的适用对象？',
    summary: null,
    subject: 'gongzhuan',
    subject_label: '公专',
    category: '基础知识',
    status: 0,
    badge: null,
    difficulty: 1,
    read_time: 2,
    duration: 0,
    view_count: 12,
    study_count: 0,
    publisher: { id: 2, name: 'cbrycc', role: 'admin', role_label: '管理员' },
    created_at: '2026-11-05T21:12:37+08:00',
    uploaded_at: null,
    content_html: null,
    card: { front: '继续盘问的适用对象？', back: '四类人员', images: [] },
    video: null,
    chapters: [],
    files: [],
    paper: null,
    ...over
  };
}

const body = () => document.body;

function mountDrawer(props: Record<string, unknown>) {
  return mount(MaterialPreviewDrawer, { props: { open: true, ...props }, attachTo: document.body });
}

describe('MaterialPreviewDrawer', () => {
  it('关闭时什么都不渲染', () => {
    mount(MaterialPreviewDrawer, { props: { open: false }, attachTo: document.body });
    expect(body().querySelector('.mpd-panel')).toBeNull();
  });

  it('头部：标题 / 类型徽标 / 科目 / 分类 / 上下架状态', () => {
    const w = mountDrawer({ preview: base() });
    const text = body().textContent || '';
    expect(body().querySelector('.mpd-title')?.textContent).toBe('继续盘问的适用对象？');
    expect(text).toContain('知识卡片');
    expect(text).toContain('公专');
    expect(text).toContain('基础知识');
    expect(text).toContain('未上架'); // status=0
    w.unmount();
  });

  it('元信息：发布者带角色、时间格式化成 yyyy-MM-dd HH:mm', () => {
    const w = mountDrawer({ preview: base() });
    const text = body().textContent || '';
    expect(text).toContain('cbrycc（管理员）');
    expect(text).toContain('2026-11-05 21:12');
    expect(text).not.toContain('T21:12:37'); // 没有裸 ISO
    w.unmount();
  });

  it('卡片：正面 / 背面 / 配图', () => {
    const w = mountDrawer({
      preview: base({ card: { front: '正面内容', back: '背面内容', images: ['/u/a.png', '/u/b.png'] } })
    });
    const faces = Array.from(body().querySelectorAll('.mpd-face')).map((el) => el.textContent);
    expect(faces).toEqual(['正面内容', '背面内容']);
    expect(body().querySelectorAll('.mpd-imgs img').length).toBe(2);
    w.unmount();
  });

  it('文章：渲染正文 HTML（服务端已 sanitize），不渲染卡片块', () => {
    const w = mountDrawer({
      preview: base({ type: 'article', type_label: '文章', card: null, content_html: '<p>四步法</p>' })
    });
    expect(body().querySelector('.mpd-html')?.innerHTML).toContain('四步法');
    expect(body().querySelector('.mpd-face')).toBeNull();
    w.unmount();
  });

  it('视频：有 url 出 video 标签；无 url 给空态', () => {
    const a = mountDrawer({
      preview: base({ type: 'video_intro', type_label: '入门视频', card: null, video: { url: '/api/video/7/stream' } })
    });
    expect(body().querySelector('.mpd-video')?.getAttribute('src')).toBe('/api/video/7/stream');
    a.unmount();

    const b = mountDrawer({
      preview: base({ type: 'video_intro', type_label: '入门视频', card: null, video: { url: '' } })
    });
    expect((body().textContent || '')).toContain('未绑定视频文件');
    b.unmount();
  });

  it('无任何内容时给空态（不白屏）', () => {
    const w = mountDrawer({
      preview: base({ type: 'lecture', type_label: '讲义', card: null, content_html: null })
    });
    expect((body().textContent || '')).toContain('该类型暂无预览内容');
    w.unmount();
  });

  it('loading / error 优先于内容', () => {
    const a = mountDrawer({ preview: null, loading: true });
    expect((body().textContent || '')).toContain('加载中');
    a.unmount();

    const b = mountDrawer({ preview: null, error: '资料不存在' });
    expect(body().querySelector('.mpd-error')?.textContent).toBe('资料不存在');
    b.unmount();
  });

  it('点关闭按钮 / 点遮罩 / 按 ESC 都会 emit close', async () => {
    const w = mountDrawer({ preview: base() });
    (body().querySelector('.mpd-x') as HTMLElement).click();
    (body().querySelector('.mpd-mask') as HTMLElement).click();
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
    await w.vm.$nextTick();
    expect(w.emitted('close')?.length).toBe(3);
    w.unmount();
  });

  it('后续批次字段为空时不渲染章节/原件块（契约稳定、UI 不空转）', () => {
    const w = mountDrawer({ preview: base() });
    const labels = Array.from(body().querySelectorAll('.mpd-block__label')).map((el) => el.textContent);
    expect(labels).not.toContain('章节');
    expect(labels).not.toContain('原件');
    w.unmount();
  });
});

// 让 vi 参与编译期检查（本文件未直接使用 mock，但保持与其他 spec 一致的导入风格）
void vi;

describe('B1 原件清单', () => {
  it('有原件时列出文件名 / 角色 / 大小', async () => {
    const { downloadMaterialFile } = await import('@/modules/library/api');
    mountDrawer({
      open: true,
      preview: base({
        type: 'lecture',
        content_html: '<p>讲义正文</p>',
        files: [
          {
            file_id: 7,
            file_name: '04_讲义_正常.docx',
            file_ext: 'docx',
            mime_type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
            size: 35898,
            size_label: '35 KB',
            sha256_short: 'abc123def456',
            role: 'primary',
            role_label: '主文件',
            source: 'import',
            download_url: '/api/materials/files/7/download',
            uploaded_at: '2026-11-07 11:38'
          }
        ]
      })
    });
    const block = body().querySelector('.mpd-files');
    expect(block).toBeTruthy();
    expect(block!.textContent).toContain('04_讲义_正常.docx');
    expect(block!.textContent).toContain('主文件');
    expect(block!.textContent).toContain('35 KB');
    expect(body().querySelector('.mpd-file__ext')!.textContent).toBe('DOCX');

    const btn = body().querySelector('.mpd-file') as HTMLButtonElement;
    btn.click();
    await Promise.resolve();
    expect(downloadMaterialFile).toHaveBeenCalledTimes(1);
    expect(vi.mocked(downloadMaterialFile).mock.calls[0][0].file_id).toBe(7);
  });

  it('没有原件时不渲染原件区', () => {
    // Teleport 到 body，上一个用例的节点不会自动清（组件不卸载就是残留）
    document.body.innerHTML = '';
    mountDrawer({ open: true, preview: base() });
    expect(body().querySelector('.mpd-files')).toBeNull();
  });
});

describe('C2/C4 试卷信息', () => {  it('试卷资料显示编号/年份/地区/题量/时长与「已关联 · 可考」', async () => {
    document.body.innerHTML = '';
    mountDrawer({
      open: true,
      preview: base({
        type: 'paper',
        type_label: '试卷',
        title: '2019年北京市公务员考试《公安专业科目》真题',
        card: null,          // 试卷没有正/背面，别让卡片分支先渲染
        content_html: '',
        paper: {
          paper_code: 'GZ-2019-BJ-T', year: 2019, region_name: '北京', region_code: 'BJ',
          book_kind_label: '题本', meta_label: '2019 · 北京 · 题本',
          exam_paper_id: 2, question_count: 100, total_score: 100,
          duration: 120, volume: null, paper_type: 'PUBLISHED', answerable: true
        }
      })
    });
    const block = body().querySelector('.mpd-paper')!;
    expect(block.textContent).toContain('GZ-2019-BJ-T');
    expect(block.textContent).toContain('2019');
    expect(block.textContent).toContain('北京');
    expect(block.textContent).toContain('100');
    expect(block.textContent).toContain('120 分钟');
    expect(body().textContent).toContain('试卷信息');
    expect(body().textContent).toContain('已关联 · 可考');
  });

  it('解析不出的字段显示 —，且未关联时提示题库没有', () => {
    document.body.innerHTML = '';
    mountDrawer({
      open: true,
      preview: base({
        type: 'paper', type_label: '试卷', content_html: '',
        paper: {
          paper_code: null, year: null, region_name: null, region_code: null,
          book_kind_label: null, volume: null,
          meta_label: '', exam_paper_id: null, question_count: null,
          total_score: null, duration: null, paper_type: null, answerable: false
        }
      })
    });
    const block = body().querySelector('.mpd-paper')!;
    expect(block.textContent).toContain('—');
    expect(block.textContent).toContain('题库里还没有这套卷');
  });

  it('非试卷不出试卷信息区', () => {
    document.body.innerHTML = '';
    mountDrawer({ open: true, preview: base({ paper: null }) });
    expect(body().querySelector('.mpd-paper')).toBeNull();
  });
});

/**
 * P1-c（2026-11-24）：「该类型暂无预览内容」的正解——正文为空时直接落原件。
 *
 * 现场：143 条资料里 14 条只有原件没有正文（127/128/141~151 等），
 * 改之前点预览只有一行空态文案，用户以为"不能预览"。
 */
const docxFile = {
  file_id: 7,
  file_name: '2017年多省联考《公安专业科目》考试.docx',
  file_ext: 'docx',
  mime_type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
  size: 728000,
  size_label: '711 KB',
  sha256_short: 'abc123def456',
  role: 'primary' as const,
  role_label: '主文件',
  source: 'import',
  download_url: '/api/materials/files/7/download',
  uploaded_at: '2026-11-24 10:00',
  preview_kind: 'docx'
};

describe('P1-c 内容 / 原件 双 Tab', () => {
  it('正文为空但有原件 → 自动落到原件，不再显示「该类型暂无预览内容」', async () => {
    document.body.innerHTML = '';
    mountDrawer({
      open: true,
      preview: base({
        type: 'lecture',
        type_label: '讲义',
        card: null,
        content_html: '',
        files: [docxFile],
        doc: { word_count: 14119, word_count_label: '1.41 万字', chapter_count: 1, pages: 15, pages_source: 'libreoffice' }
      })
    });
    await flushPromises();
    expect(body().textContent).not.toContain('该类型暂无预览内容');
    expect(body().querySelector('.mdv')).toBeTruthy();
    expect(body().querySelector('.mdv-html')?.innerHTML).toContain('第一章 公安执法依据');
    // 页数只写数字，来源挂 title（2026-11-24 用户要求去掉括号后缀）
    expect(body().querySelector('.mdv-info')?.textContent).toContain('15 页');
    expect(body().querySelector('.mdv-info')?.textContent).not.toContain('LibreOffice 排版');
    expect(body().querySelector('.mdv-info__item[title]')?.getAttribute('title')).toContain('LibreOffice');
  });

  it('正文与原件都有 → 出双 Tab，默认内容；点「原件」切过去', async () => {
    document.body.innerHTML = '';
    mountDrawer({
      open: true,
      preview: base({
        type: 'lecture',
        type_label: '讲义',
        card: null,
        content_html: '<p>讲义正文</p>',
        files: [docxFile]
      })
    });
    const tabs = Array.from(body().querySelectorAll('.mpd-tab')).map((el) => el.textContent?.trim());
    expect(tabs).toEqual(['内容', '原件（1）']);
    expect(body().querySelector('.mpd-html')?.innerHTML).toContain('讲义正文');
    expect(body().querySelector('.mdv')).toBeNull();

    (body().querySelectorAll('.mpd-tab')[1] as HTMLElement).click();
    await flushPromises();
    expect(body().querySelector('.mdv')).toBeTruthy();
  });

  it('原件行有独立「预览」按钮，点击切到原件并指定该文件', async () => {
    document.body.innerHTML = '';
    const second = { ...docxFile, file_id: 8, file_name: '第二份.docx', role: 'attachment' as const };
    mountDrawer({
      open: true,
      preview: base({ type: 'lecture', type_label: '讲义', card: null, content_html: '', files: [docxFile, second] })
    });
    await flushPromises();
    const views = body().querySelectorAll('.mpd-file__view');
    expect(views.length).toBe(2);
    (views[1] as HTMLElement).click();
    await flushPromises();

    const { fetchMaterialDocxHtml } = await import('@/modules/library/api');
    expect(vi.mocked(fetchMaterialDocxHtml)).toHaveBeenLastCalledWith(8);
  });

  it('既无正文也无原件时仍然给空态（不白屏）', () => {
    document.body.innerHTML = '';
    mountDrawer({ open: true, preview: base({ type: 'paper', type_label: '试卷', card: null, content_html: '', files: [] }) });
    expect(body().textContent).toContain('该类型暂无预览内容');
  });
});
