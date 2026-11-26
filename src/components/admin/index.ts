/**
 * 管理员端组件库（A0 · 2026-11-07）
 *
 * 6 个基础组件，配合 `src/styles/admin-tokens.css` 的令牌与 `.adm-btn/.adm-input`
 * 等工具类，构成管理端统一画风的地基。
 *
 * 引入方式：
 *   import { AdminStatCard, AdminTable } from '@/components/admin';
 *
 * 说明：这里顺带 import 一次令牌 CSS，保证任何用到组件的地方变量都在
 * （`main.ts` 也会全局引一次，重复 import 由打包器去重）。
 */
import '@/styles/admin-tokens.css';

export { default as AdminStatCard } from './AdminStatCard.vue';
export { default as AdminPageHeader } from './AdminPageHeader.vue';
export { default as AdminToolbar } from './AdminToolbar.vue';
export { default as AdminTable } from './AdminTable.vue';
export { default as AdminTag } from './AdminTag.vue';
export { default as AdminFormItem } from './AdminFormItem.vue';
// A3（2026-11-07）：统一预览抽屉，6 类资料共用一个
export { default as MaterialPreviewDrawer } from './MaterialPreviewDrawer.vue';
// B2（2026-11-07）：批量导入对话框（同名 docx+pdf 合并、逐文件队列、进度与重复跳过）
export { default as MaterialBatchUpload } from './MaterialBatchUpload.vue';
// C2b（2026-11-08）：改信息弹窗（标题/分类/试卷元数据/补原件）
export { default as MaterialMetaDialog } from './MaterialMetaDialog.vue';
// L4（2026-11-09）：文章批量上传（走解析导入，正文可读；与"文件留档"那条区分）
// 2026-11-25（D10）：入口已收敛进「导入资料」，解析链路抽到 `@/utils/articleImport`，
// 组件下线（文件删除，git 历史里可取回）。
// P2（2026-11-09）：考试定时弹层（开关在列表里，这里只设时间窗）
export { default as ExamGateDialog } from './ExamGateDialog.vue';
// P3（2026-11-09）：导题确认抽屉（拆题结果逐题核对 → 确认入库）
export { default as ParseDraftDrawer } from './ParseDraftDrawer.vue';
// P4（2026-11-09）：补答案抽屉（上传答案 PDF → 逐题核对 → 写入答案/解析）
export { default as AnswerDraftDrawer } from './AnswerDraftDrawer.vue';
// S3（2026-11-12）：xlsx 卡片智能导入（旧版独有能力搬回新版；预览表头 + 手选列映射 → 建 N 张卡）
export { default as CardXlsxImportDialog } from './CardXlsxImportDialog.vue';
// S2（2026-11-12）：手写资料弹窗（文章/讲义富文本正文、卡片正反面；旧版「＋新建资料」的替代）
export { default as MaterialEditorDialog } from './MaterialEditorDialog.vue';

// P2（2026-11-22）：资料导入/上传的「格式说明」浮层，管理端与学生端共用
export { default as MaterialFormatHelp } from '../materials/MaterialFormatHelp.vue';
