/**
 * 首页/平板首页页脚法务链接补丁（2026-12-04）。
 *
 * 为什么用运行时补丁而不是改 home_page.vue 模板：
 *   home_page.vue 的 setup 被 VTJ parseVue 判定为「不符合低代码模版要求」，
 *   直接改模板后无法回写 DSL，设计器保存会把模板覆盖回去（R3 的根因）。
 *   本补丁只改 href/target/rel/aria-label，不改布局、样式与文字。
 *
 * 用户决定（2026-12-04）：保留「加入我们」在原位置，指向首页。
 */
const LEGAL_LINK_MAP: Record<string, string> = {
  用户协议: '#/legal/user-agreement',
  隐私政策: '#/legal/privacy',
  法律声明: '#/legal/notice',
  联系我们: '#/legal/contact',
  加入我们: '#/home'
};

let started = false;
let timer = 0;
let observer: MutationObserver | null = null;

export function applyLegalFooterLinks(root: ParentNode = document): number {
  const links = Array.from(root.querySelectorAll<HTMLAnchorElement>('.footer-links a'));
  let changed = 0;

  links.forEach((link) => {
    const label = (link.textContent || '').replace(/\s+/g, '');
    const href = LEGAL_LINK_MAP[label];
    if (!href) return;

    if (link.getAttribute('href') !== href) {
      link.setAttribute('href', href);
      changed += 1;
    }
    if (link.target !== '_blank') {
      link.setAttribute('target', '_blank');
      changed += 1;
    }
    if (link.rel !== 'noopener noreferrer') {
      link.setAttribute('rel', 'noopener noreferrer');
      changed += 1;
    }
    const ariaLabel = label + '（在新标签页打开）';
    if (link.getAttribute('aria-label') !== ariaLabel) {
      link.setAttribute('aria-label', ariaLabel);
      changed += 1;
    }
  });

  // 首页页脚仍写着示例备案号；真实备案信息未提供前，先移除假信息，避免对外发布。
  const copy = root.querySelector<HTMLElement>('.footer-copy');
  const copyText = '© 2026 砺安题库 · 专注公安联考备考';
  if (copy && (copy.textContent || '').trim() !== copyText) {
    copy.textContent = copyText;
    changed += 1;
  }

  return changed;
}

function schedule() {
  window.clearTimeout(timer);
  timer = window.setTimeout(() => {
    const changed = applyLegalFooterLinks();
    if (changed > 0) {
      console.info('[legal-footer] 已更新页脚法务链接', changed);
    }
  }, 80);
}

export function installLegalFooterLinks(): void {
  if (typeof window === 'undefined') return;
  applyLegalFooterLinks();
  if (started) return;
  started = true;
  observer = new MutationObserver(schedule);
  observer.observe(document.body, { childList: true, subtree: true });
  window.setTimeout(() => applyLegalFooterLinks(), 300);
}
