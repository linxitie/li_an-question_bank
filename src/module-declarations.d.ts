/**
 * 第三方依赖类型补全（配置层噪音消除，不改业务代码）。
 *
 * 背景：
 * - `@vtj/icons@0.16.35` 的 package.json 声明 `types: ./types/index.d.ts`，
 *   但发布包内并不存在该目录，导致所有 `from '@vtj/icons'` 的导入报 TS7016。
 *   `@vtj/web/src/icons/index.ts` 只是 `export * from '@vtj/icons'` 的 TS 源码重导出，
 *   同样被拖累。
 * - `@vtj/web` 的入口是 TS 源码（非 .d.ts），其图标/插件导出经多级 re-export
 *   后类型链断裂，TS 无法解析出 Bell/Lock/SwitchButton/IconsPlugin。
 * - `wangeditor` 仅提供 UMD 构建，无类型声明。
 *
 * 这些图标与插件在运行时确实存在（main 分支的 App.vue/main.ts 同样引用），
 * 属于声明缺失而非代码错误，因此在全局脚本里补齐，避免逐个改业务文件。
 */
declare module '@vtj/icons' {
  import type { Component, Plugin } from 'vue';
  export const Bell: Component;
  export const Lock: Component;
  export const SwitchButton: Component;
  export const Briefcase: Component;
  export const ArrowRight: Component;
  export const IconsPlugin: Plugin;
  export const HomeFilled: Component;
  export const Edit: Component;
  export const ChatLineRound: Component;
  export const User: Component;
  export const Shop: Component;
  export const Suitcase: Component;
  export const Trophy: Component;
  export const ChatDotRound: Component;
  export const QuestionFilled: Component;
  export const UserFilled: Component;
  export const DataLine: Component;
  export const GoldMedal: Component;
  export const Collection: Component;
  export const Warning: Component;
  export const Star: Component;
  export const Notebook: Component;
  export const Document: Component;
  export const TrendCharts: Component;
  export const Setting: Component;
  const icons: Record<string, Component>;
  export default icons;
}

declare module 'wangeditor' {
  const Editor: any;
  export default Editor;
}
