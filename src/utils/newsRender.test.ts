import { describe, expect, it } from 'vitest';
// @ts-ignore TS7016: newsRender 是无声明文件的纯 JS 模块
import { renderNewsContent } from './newsRender';

describe('renderNewsContent - markdown images', () => {
  it('converts markdown image syntax to a responsive inline image', () => {
    const html = renderNewsContent('![新闻图片](/uploads/news/a.jpg)', [], []);
    expect(html).toContain('<img');
    expect(html).toContain('src="/uploads/news/a.jpg"');
    expect(html).toContain('class="inline-img"');
    expect(html).not.toContain('![新闻图片]');
  });
});
