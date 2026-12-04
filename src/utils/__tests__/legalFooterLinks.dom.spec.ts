// @vitest-environment jsdom
import { beforeEach, describe, expect, it } from 'vitest';
import { applyLegalFooterLinks } from '../legalFooterLinks';

const FOOTER_HTML = `
<div class="footer-links">
  <a href="#"> 用户协议</a>
  <span class="footer-divider"> |</span>
  <a href="#"> 隐私政策</a>
  <span class="footer-divider"> |</span>
  <a href="#"> 法律声明</a>
  <span class="footer-divider"> |</span>
  <a href="#"> 联系我们</a>
  <span class="footer-divider"> |</span>
  <a href="#"> 加入我们</a>
</div>
<p class="footer-copy">© 2025 砺安题库 · 专注公安联考备考 备案号：京ICP备2025000000号</p>
`;

describe('legalFooterLinks 页脚补丁', () => {
  beforeEach(() => {
    document.body.innerHTML = FOOTER_HTML;
  });

  it('把五个页脚链接改成真实地址并新标签页打开', () => {
    const changed = applyLegalFooterLinks(document);
    expect(changed).toBeGreaterThan(0);

    const links = Array.from(document.querySelectorAll<HTMLAnchorElement>('.footer-links a'));
    expect(links).toHaveLength(5);
    expect(links.map((a) => a.getAttribute('href'))).toEqual([
      '#/legal/user-agreement',
      '#/legal/privacy',
      '#/legal/notice',
      '#/legal/contact',
      '#/home'
    ]);
    links.forEach((a) => {
      expect(a.target).toBe('_blank');
      expect(a.rel).toBe('noopener noreferrer');
      expect(a.getAttribute('aria-label')).toContain('在新标签页打开');
    });
    expect(document.querySelector('.footer-copy')?.textContent).toBe('© 2026 砺安题库 · 专注公安联考备考');
  });

  it('重复执行不会反复改属性', () => {
    applyLegalFooterLinks(document);
    const second = applyLegalFooterLinks(document);
    expect(second).toBe(0);
  });

  it('不误改其它链接', () => {
    document.body.insertAdjacentHTML('beforeend', '<a id="other" href="#/help">帮助中心</a>');
    applyLegalFooterLinks(document);
    expect(document.getElementById('other')?.getAttribute('href')).toBe('#/help');
  });
});
