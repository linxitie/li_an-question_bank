/**
 * 题库检索入口注入（2026-11-25，D22）
 *
 * 为什么要注入：学生端题库两页在 `.vtj/vue/`，R3 禁止改模板，设计器回存还会覆盖脚本。
 * 本项目的既有解法是运行时注入（见 `materialsCreateEntry.ts`、`adminMaterialTypes.ts`）。
 *
 * 做法：
 *   1. 在 body 末尾挂一个独立 Vue 应用，渲染 `QuestionSearchOverlay`（全屏检索面板）；
 *   2. 监听 `#/questions*`、`#/mobile/question*` 等题库路由；页面渲染出来后：
 *      · 找到原搜索输入框（PC: `input[placeholder*="搜索题目"]`；
 *        手机: 折叠搜索栏里的 `input[placeholder*="搜索题目"]`）；
 *      · 在 **捕获阶段** 拦 `keydown Enter` 与「搜索」按钮的 click，
 *        `preventDefault + stopPropagation` 掉原页面那套"功能开发中"的假实现；
 *      · 用输入框里的词打开我们的面板。
 *   3. 用 MutationObserver + 定时兜底，应对路由切换/懒加载重渲染；同一个输入框只绑一次。
 */
import { createApp } from 'vue';
import QuestionSearchOverlay from '@/components/search/QuestionSearchOverlay.vue';
import { openQuestionSearch } from '@/utils/questionSearchState';

const HOST_ID = 'qs-overlay-host';
const MARK = 'data-qs-bound';

let host: HTMLDivElement | null = null;
let observer: MutationObserver | null = null;
let fallback: number | undefined;

/** 题库页可能挂在 `/`（PC 题库就是根路由），所以不靠 hash 判断，
 *  直接用"页面上有没有『搜索题目』输入框"作为判据 —— 只有题库页有。 */
function scan(): void {
  const inputs = Array.from(document.querySelectorAll<HTMLInputElement>('input')).filter((i) =>
    (i.placeholder || '').includes('搜索题目')
  );
  for (const input of inputs) bindInput(input);
}

function bindInput(input: HTMLInputElement): void {
  if (input.getAttribute(MARK) === '1') return;
  input.setAttribute(MARK, '1');

  input.addEventListener(
    'keydown',
    (e: KeyboardEvent) => {
      if (e.key !== 'Enter') return;
      e.preventDefault();
      e.stopPropagation();
      openQuestionSearch(input.value || '');
    },
    true
  );

  // 原页面还有一个「搜索」按钮（点它只会弹"功能开发中"）——把它的 click 也接管
  const form = input.closest('form') || input.parentElement?.parentElement || document.body;
  const buttons = Array.from(form.querySelectorAll('button')).filter((b) =>
    (b.textContent || '').includes('搜索')
  );
  for (const btn of buttons) {
    if (btn.getAttribute(MARK) === '1') continue;
    btn.setAttribute(MARK, '1');
    btn.addEventListener(
      'click',
      (e: MouseEvent) => {
        e.preventDefault();
        e.stopPropagation();
        const box = form.querySelector('input');
        openQuestionSearch((box as HTMLInputElement | null)?.value || '');
      },
      true
    );
  }
}

export function installQuestionSearchEntry(): void {
  if (typeof window === 'undefined' || typeof document === 'undefined') return;
  if (document.getElementById(HOST_ID)) return;

  // 1) 独立挂载一个 Vue 应用：不侵入 App.vue，也不受页面重渲染影响
  host = document.createElement('div');
  host.id = HOST_ID;
  document.body.appendChild(host);
  createApp(QuestionSearchOverlay).mount(host);

  // 2) 页面结构变化就重扫（路由切换、搜索栏展开/收起都会触发）
  observer = new MutationObserver(() => scan());
  observer.observe(document.body, { childList: true, subtree: true });

  // 3) 兜底：某些页面用 v-show 折叠，不触发 childList，定时再扫一次
  fallback = window.setInterval(scan, 1500);
  scan();
}

export function uninstallQuestionSearchEntry(): void {
  observer?.disconnect();
  observer = null;
  if (fallback) window.clearInterval(fallback);
  fallback = undefined;
  host?.remove();
  host = null;
}
