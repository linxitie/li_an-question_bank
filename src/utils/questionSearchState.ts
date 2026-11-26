/**
 * 题库检索的全局状态（2026-11-25，D22）
 *
 * 为什么用"全局小组件 + DOM 注入"，而不是直接改页面：
 *   学生端题库两页都在 `.vtj/vue/`（`question_bank.vue` / `mobile_question_bank.vue`），
 *   R3 规定 AI 不得改它们的 `<template>`，且设计器回存会覆盖脚本。
 *   本项目既有做法（`materialsCreateEntry.ts`、`adminMaterialTypes.ts`）就是"运行时注入"，
 *   这里沿用：在页面上拦住原有搜索框的提交动作，弹一个统一的检索面板。
 *
 * 面板本身是一个独立的 Vue app（挂在 body 末尾），状态放在这个模块里，
 * 注入器（`questionSearchEntry.ts`）只负责设置 `open / keyword`。
 */
import { reactive } from 'vue';

export const questionSearchState = reactive({
  open: false,
  /** 注入器把原输入框里的词带进来，实现"点原搜索框 → 看到结果" */
  keyword: ''
});

export function openQuestionSearch(keyword = ''): void {
  questionSearchState.keyword = String(keyword ?? '');
  questionSearchState.open = true;
}

export function closeQuestionSearch(): void {
  questionSearchState.open = false;
}
