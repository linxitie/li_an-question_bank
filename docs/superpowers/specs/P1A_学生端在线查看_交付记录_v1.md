# 学生端「在线查看 / 预览原件」交付记录 v1

- 日期：2026-11-24
- 对应需求：你的第 1 条「学生端不能上传资料和预览」——上传入口已在 `8c989e97` 交付，本轮补**在线查看**
- 验收口径：「使用时能正常查看资料内容」= 学生点开资料，正文或原件都能在系统内看，不需要先下载

---

## 一、现场（改之前）

| 现象 | 根因 |
|---|---|
| 学生点「在线阅读」，正文为空的讲义/试卷只有一句「这篇资料只有原件、没有正文。点下面的『下载原件』…」 | 阅读器只渲染 `reader.html`，不认原件 |
| **试卷卡片根本没有在线阅读入口**，只有「下载原卷」 | `paper` 分支只放了下载 + 去考试 |
| 详情接口不给 `content_html` | 学生端拿到的是**未消毒**的 `content`，前端不敢直接 v-html |
| 详情接口不给页数/字数 | 只有 `doc_meta`，前端要自己猜 |

实测受影响的已上架资料：**13 条**（9 试卷 + 4 讲义）正文为空但有原件——学生此前只能下载。

---

## 二、改了什么

| 层 | 文件 | 改动 |
|---|---|---|
| 后端 | `backend/app/api/v1/library/materials.py`（详情端点） | 补三个字段，与管理员预览**同一口径**：`content_html`（服务端 `sanitize_html`）、`doc`（字数/字数文案/章节数/章节列表/页数/页数来源）、`files[].preview_kind`；卡片类不给 `content_html`。原有 `content`/`doc_meta` 保留，老页面不受影响 |
| 前端类型 | `src/modules/library/api.ts` | `LibraryMaterialDetail` 补 `content_html?` 与 `doc?` |
| 前端页面 | `src/views/student/materials.vue` | ①阅读器加「内容 / 原件（n）」双 Tab，**正文为空自动落到原件**；②原件视图复用 `MaterialDocViewer`（docx 走服务端 HTML、pdf 走逐页页图、图片走 data URL）；③原件列表每行加「预览」按钮；④**试卷卡片补「在线阅读」入口**；⑤`reader.html` 优先用 `content_html`（已消毒），老接口回落 `content` |

## 三、真机验收（Playwright + 真实前后端，学生账号 `202516001`）

| 检查 | 结果 |
|---|---|
| 详情契约 | 148 → `content_html` 存在、`pages=11(libreoffice)`、`files[0].preview_kind=docx`；127 → `pages=29(pdf)`、`preview_kind=pdf` |
| 未上架 122 | 学生访问 **404**（权限口径不变） |
| 讲义 148「在线阅读」 | 自动落原件，信息条 `字数 1.3 万字 · 页数 11 页 · 章节 15 章`，正文可滚动 ✅ |
| 试卷 127「在线阅读」 | 原件 Tab，信息条 `页数 29 页`，翻页器 `第 1 页 / 共 29 页`，页图正常 ✅（PDF 无字数时不再显示「字数 —」） |
| 截图 | `assets/materials-student/` 三张 |

**回归**：后端 `pytest tests/test_materials_a2_meta.py tests/test_materials_a3_preview.py tests/test_materials_files_b1.py` → **47 passed**；`vue-tsc --noEmit` **0 error**；`@vue/compiler-sfc` 学生页 **0 模板错误**。

## 四、已知限制

1. **学生端没有"上传前预览"**：学生只能上传卡片 xlsx（Excel 导入有自己的预览表），不需要 Word 式预览；若要给学生也开 docx 上传，临时预览端点得从"仅管理员"放开（未做）。
2. **试卷"去考试"仍取决于卷状态**：在线阅读与能否作答是两条独立链路，本批只补前者。
3. **卡片类**仍旧走翻卡详情页（VTJ 页），本轮不改。
4. `vitest` 仍受沙箱 `spawn EPERM` 限制未跑；学生页没有专属 spec（靠 Playwright 真机验收覆盖）。

## 五、复现

```powershell
cd "C:\Users\35709\OneDrive\Desktop\题库\li_an-question_bank"
python _run\shots_student_viewer.py    # 学生端三步验收 + 打印契约与页码
```
