# P1-d + P1-e 交付记录：上传前逐条预览 v1

- 日期：2026-11-24
- 对应需求：你 4 条需求里的第 1 条 + 第二批要求的第 2、3 条
  - 「上传资料时也要能预览，文件名列表每一条名字后面加预览按钮」
  - 「管理员端上传文章只能看到要上传几个文件，要求列出资料名列表 + 同款预览」
- 范围：**P1-d（批量导入弹窗逐条预览）+ P1-e（上传文章文件列表 + 同款预览）**；不碰学生端（D8 未定）

---

## 一、改了什么

| 文件 | 改动 |
|---|---|
| `src/components/materials/MaterialUploadPreview.vue`（**新增**，约 400 行） | 上传前临时预览弹窗：把本地 `File` POST 到 `/api/materials/admin/preview/tmp`，docx 渲染服务端 HTML、pdf 逐页取 PNG，**不落库** |
| `src/components/admin/MaterialBatchUpload.vue` | 编排列表每条文件名后加「预览」按钮（双格式时主件/附件各一个）；挂载预览弹窗 |
| `src/components/admin/ArticleBatchUpload.vue` | 新增**文件名列表**（扩展名徽标 + 文件名 + 大小 + 预览）；挂载预览弹窗 |
| `src/modules/library/api.ts` | 新增 `MaterialTmpPreview` 类型、`previewMaterialFileTmp(file)`、`materialTmpPageUrl(token, n)` |

### 为什么必须走临时端点

`/files/{id}/docx` 这类接口按 `material_file.file_id` 取原件，而上传前文件**还没入库**（没有 id、没有 sha256 记录）。
`MaterialBatchUpload` 又是「点开始导入才逐条上传」，所以预览时无 id 可用。
后端 T1 的 `POST /admin/preview/tmp` 正是为此：落临时目录、当场解析、1 小时自动清理、不写任何表。

### 关键实现点

- **不嵌套按钮**：`MaterialBatchUpload` 的行本身不是按钮，预览是并列的小按钮；抽屉里的原件行同理。
- **文件名回查**：`UploadGroup.primary` 只带 `name/size`（`PickedFile`），所以预览按钮按文件名回查 `picked` 里的 `File`；查不到给提示，不静默失败。
- **页数口径**：临时预览只显示后端给的真实页数（pdf）或字数（docx）；docx 的页数要 LO 转 PDF（1–10 秒），上传前不为它等，入库后由 `doc.pages` 给。
- **CSP**：pdf 页图同样走 `fetchAuthedDataUrl()`（`img-src 'self' data:` 不含 blob）。

---

## 二、真机验收（Playwright + 真实前后端）

用库里现成两份原件（`04_讲义_正常.docx` 35KB、`2024年国考.pdf` 1.29MB）只点「预览」、**不点「开始导入」**：

| 场景 | 结果 | 截图 |
|---|---|---|
| 批量导入弹窗选 2 个文件 | 分组列表 2 条、预览按钮 2 个 | `assets/materials-p1de/验收_批量导入_文件列表与预览按钮.png` |
| 点 docx 的「预览」 | 弹窗内出纸面正文（首行「第一章 行政执法程序」） | `.../验收_上传前预览_docx正文.png` |
| 点 pdf 的「预览」 | 信息条 `页数 29 页 · 大小 1.29 MB`，页图正常渲染 + 翻页 | `.../验收_上传前预览_pdf页图.png` |
| 上传文章弹窗选 2 个文件 | 出现**文件名列表**（DOCX/PDF 徽标 + 文件名 + 大小 + 预览），2 行 2 按钮 | `.../验收_上传文章_文件名列表与预览.png` |
| 点文章列表里的「预览」 | 同款弹窗出正文 | `.../验收_上传文章_上传前预览.png` |

**不落库自证**：脚本前后各数一次表行数 → `study_material 150→150`、`material_file 24→24`。

**编译验证**：`vue-tsc --noEmit` **0 error**；`@vue/compiler-sfc` 三个 SFC **0 模板错误**。`vitest` 仍受沙箱限制未跑。

---

## 三、已知限制

1. **docx 临时预览没有页数**：临时端点不跑 LibreOffice（否则每次预览多等 1–10 秒），页数入库后才有；
2. **10MB 上限**：`/admin/preview/tmp` 只收 ≤10MB；更大的文件会提示「暂不提供上传前预览」，直接上传即可；
3. **只支持 docx / pdf**：xlsx（卡片导入）走自己的导入预览表，不在本弹窗里；
4. 预览弹窗宽 760px，pdf 页图按宽度缩放，长页需要滚动。

## 四、复现命令

```powershell
cd "C:\Users\35709\OneDrive\Desktop\题库\li_an-question_bank"
python _run\test_tmp_preview.py    # 临时端点 20 项自测（不落库、越界、权限）
python _run\shots_p1de.py          # 真机截图（会打印分组数/按钮数/库行数前后对比）
```
