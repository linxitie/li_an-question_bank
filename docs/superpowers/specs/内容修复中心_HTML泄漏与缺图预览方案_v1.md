# 内容修复中心 HTML 标签泄漏与缺图预览方案 v1

> 状态：✅ 已实施（2026-11-30），待人工验收；未 commit / push / merge。
> 日期：2026-11-30
> 范围：教师端「内容修复中心」列表预览；不改学生端渲染、不改题图文件、不自动补图。

## 1. 现象

教师端合并后的「内容修复」页出现两类问题：

1. 题干摘要直接显示 `<img src="/static/questions/432/img_0_31ce516f.png" ...>` 文本，形成“HTML 标签泄漏”。
2. 同一批题目提示“图片文件不存在”，但其中部分图片实际存在，教师无法从列表判断哪些是真缺图、哪些只是未渲染。

实测数据（2026-11-30，当前工作区）：

- `content_gaps.scan_query` 全库扫描 4326 题，248 题有待修缺口。
- 分类：`missing_image=77`、`missing_blank=35`、`missing_option=16`、`missing_answer=0`、`missing_analysis=111`、`missing_material=15`。
- 题 432：题干含有效 `<img src="/static/questions/432/img_0_31ce516f.png">`，该文件存在；实际只有选项缺失。
- 题 433：题干图 `img_0_11833b8a.png` 存在；`question_image` 表另有一条 `img_1_5661de6d.png` 记录，但文件不存在，因此被标为缺图。
- 实施后（2026-11-30）：`gap_questions=257`、`missing_image=86`。`+9` 来自把选项/要求中的 `<img>`/marker 纳入缺图检查；`data:` base64 内联图不计入。

## 2. 根因

### 2.1 HTML 标签泄漏

`backend/app/services/content_gaps.py:301` 的列表摘要：

```python
"snippet": (str(q.question_content or "")[:80]),
```

直接截取原始 HTML。`src/views/teacher/pc/ContentRepair.vue:100` 又用 `{{ it.snippet }}` 插值，Vue 会转义 `<`，于是 `<img>` 变成可见文本。不是题库数据损坏，而是修复中心少了一层安全渲染。

### 2.2 缺图提示不可读

`content_gaps.check_question` 已能检查：

- `[IMAGE:hash_seq_idx]` 占位符；
- 存量 `<img src="...">`；
- `question_image` 表路径；
- 缺图写入 `missing_images` / `details.missing_image`。

但列表只返回一段字符串摘要，前端没有拿到结构化的图片清单，无法区分“有效图”“缺失图”“表里有记录但题干未引用”。同时摘要截断在 80 字，可能从 `<img` 中间截断，无法安全地 `v-html`。

## 3. 目标

1. 修复中心列表不再出现任何字面 `<img ...>` / `&lt;img ...&gt;` 标签。
2. 每题显示结构化图片缩略图：存在的图正常显示，缺失的图显示明确占位和“缺图”标识。
3. 图片缺失计数保持真实：有效图不误报，`question_image` 表缺失记录仍计入。
4. 不新增虚假的“HTML 标签泄漏”缺口分类——这是渲染问题，不是题库数据缺口；用正确渲染消除它，避免把 77 条缺图统计进一步污染。
5. 不改变学生端已有安全渲染链路，不引入第二套渲染规则。

## 4. 设计

### 4.1 后端：结构化图片清单

`backend/app/services/content_gaps.py`：

- 新增 `_plain_snippet(text, limit=140)`：去 `<img>`、去其他标签、去 `[IMAGE:...]`、压缩空白，返回纯文本摘要。
- 新增 `_collect_image_refs(q, options, image_rows, cache)`：合并三类来源并去重：
  - `<img src>`：保留原 `src`，用 `_static_exists` 判存在；
  - `[IMAGE:hash_seq_idx]`：用 `image_markers.resolve` 解析，存在则给 `url`；
  - `question_image` 表路径：用 `_static_exists` 判存在。
- `check_question` 返回值新增 `image_refs`，每项：

```json
{
  "src": "/static/questions/433/img_0_11833b8a.png",
  "url": "/static/questions/433/img_0_11833b8a.png",
  "exists": true,
  "source": "html",
  "label": "题干图"
}
```

`url` 为空表示缺失；`source` 取 `html` / `marker` / `question_image`；`label` 用于前端分组。

- `scan_query` 的 `items`：
  - `snippet` 改为 `_plain_snippet(...)`；
  - 新增 `image_refs`；
  - 保留 `kinds` / `details` / `missing_images`，兼容现有调用。
- 不改变 `KINDS` 与 `by_kind` 计数逻辑，确保缺图数量与修复前一致。

### 4.2 前端：文本摘要 + 图片状态条

`src/views/teacher/pc/ContentRepair.vue`：

- 摘要改为纯文本显示；仍调用 `renderQuestionSummary(it.snippet)` 做二次兜底，杜绝任何标签泄漏。
- 在摘要下新增 `.cr-media`：
  - `exists=true`：显示缩略图，`src` 经 `normalizeImageUrl` 归一化；点击新窗口打开原图；
  - `exists=false`：显示虚线占位 + “缺图”红标 + 文件短名；
  - `source=question_image` 且题干未引用：显示“关联记录缺失”说明，避免教师误以为题干里有一张看不见的图。
- 图片最多展示 6 张，超出显示“还有 N 张”；避免列表被大图撑高。
- 缺失图片同时保留在 `details.missing_image` 文案中，但列表主视觉以缩略图状态为准。
- 复用 `src/utils/questionRender.js` 的 `normalizeImageUrl`，不再新增图片地址解析逻辑。

### 4.3 安全边界

- 摘要不再使用 `v-html`；图片标签由 Vue 模板生成，不拼接后端 HTML。
- 若后续要展示完整题干，必须走 `renderQuestionContent()` 的 `decodeEscapedTags → convertImageMarkers → normalizeImageTags → sanitizeHtml → attachImageFallback` 链路，不得直接 `v-html` 原文。
- 不改 `questionRender.js` 的既有白名单与 `onerror` 兜底。

## 5. 验收

| # | 验收项 | 证据 |
|---|---|---|
| A1 | 修复中心列表无字面 `<img` / `&lt;img` | 浏览器截图 + `renderQuestionSummary` 单测 |
| A2 | 题 432 显示有效题干图，不再出现“2 张图不存在” | 浏览器定位 #432 + API 返回 `image_refs` |
| A3 | 题 433 的 `img_0` 正常显示、`img_1` 显示缺图占位 | 浏览器定位 #433 |
| A4 | `missing_image` 计数为真实值；本次因纳入选项图升至 86，已解释 +9 来源 | `/api/content-gaps/summary` 前后对比 |
| A5 | 列表接口不返回原始 HTML 摘要 | `pytest` 断言 `snippet` 不含 `<`/`&lt;` |
| A6 | 前端类型检查、构建、门禁通过 | `npm run typecheck`、`npm run build`、`gate_all.py --quick` |
| A7 | 现有图片筛选/分页/定位补录不受影响 | 浏览器点筛 + 翻页 + 定位 |

## 6. 非目标

- 不自动恢复缺失图片文件；
- 不新增图片上传/替换编辑器；
- 不改变单题缺图判定原则；本次只把选项/要求中的缺图引用纳入检查（计数 77→86）；
- 不重构整个内容修复中心；
- 不修改学生端页面。

## 7. 风险与回退

| 风险 | 处理 |
|---|---|
| 后端 `image_refs` 增加响应体积 | 只回结构化元数据，不回图片二进制；每题最多 6 个引用进入前端展示 |
| `question_image` 表缺图被误当成题干图 | `source` 区分；题干未引用的显示“关联记录缺失”，不混排 |
| 摘要去标签后信息过少 | 保留 140 字纯文本 + 图片缩略图 + “定位题目补录”入口 |
| 渲染规则分叉 | 只复用 `normalizeImageUrl`；不新增 HTML 清洗器 |
| 回退 | 回退 `content_gaps.py` 的 `snippet`/`image_refs` 与 `ContentRepair.vue` 模板即可，无数据库变更 |

## 8. 涉及文件

- `backend/app/services/content_gaps.py`
- `src/views/teacher/pc/ContentRepair.vue`
- `src/utils/questionRender.d.ts`（补 `normalizeImageUrl` 声明）
- `backend/tests/test_content_gaps_preview.py`（新增）
- 文档：本方案 + 实施计划 + `docs/README.md`

## 9. 批准与实施

用户已批准按本方案执行。实施分支 `fix/content-repair-preview-20261130`，当前未 commit / push / merge；验收证据见实施计划第 10 节。
