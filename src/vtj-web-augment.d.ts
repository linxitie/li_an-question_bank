/**
 * @vtj/web 模块增强：补齐类型链断裂的图标与插件导出。
 *
 * 该文件是模块（含顶层 import/export），因此是对 '@vtj/web' 的「模块增强」
 * 而非环境声明。运行时这些导出确实存在（见 @vtj/web/src/icons/index.ts
 * 的 `export * from '@vtj/icons'` 与 main 分支 App.vue/main.ts 的用法），
 * 仅类型推断未穿透多级 re-export。
 */
import type { Component, Plugin } from 'vue';

declare module '@vtj/web' {
  export const Bell: Component;
  export const Lock: Component;
  export const SwitchButton: Component;
  export const IconsPlugin: Plugin;
}
