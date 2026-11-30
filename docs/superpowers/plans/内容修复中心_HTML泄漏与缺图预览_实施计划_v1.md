# 内容修复中心 HTML 标签泄漏与缺图预览 实施计划 v1

> 状态：✅ 已实施（2026-11-30），待人工验收；未 commit / push / merge。
> 日期：2026-11-30
> 关联方案：`docs/superpowers/specs/内容修复中心_HTML泄漏与缺图预览方案_v1.md`

## 0. 已确认与待确认

已确认：

- 用户要求把“HTML 标签泄漏 + 缺图”一起纳入内容修复中心处理。
- 不伪造缺图、不自动补图、不新增虚假缺口分类。
- 当前分支 `main`，最近提交 `6c8716db`；工作区仅 `.vtj/vue/question_preview_list.vue` 既有脏文件，不纳入。

待用户批准：

- 本计划 P0–P4 的执行范围；
- 若需提交，单独批准 commit；不 push / 不 merge。

## 1. 任务总览

| 阶段 | 内容 | 产出 |
|---|---|---|
| P0 | 复现与基线 | 基线 4326 题/248 缺口/77 缺图；实施后 257/86，确认 432、433 的真实状态 |
| P1 | 后端结构化图片清单 | `content_gaps.py` 返回 `snippet` 纯文本 + `image_refs` |
| P2 | 前端修复中心渲染 | 无标签泄漏；缩略图/缺图占位 |
| P3 | 测试与门禁 | pytest、typecheck、build、gate quick、浏览器截图 |
| P4 | 文档与交付 | 更新方案/计划/README，列证据与回退 |

## 2. P0 复现与基线

### 2.1 先做

1. 重启后端到当前工作区代码（避免截图来自旧进程）。
2. 调用：

```bash
curl -s "http://127.0.0.1:8000/api/content-gaps/summary" -H "Authorization: Bearer <token>"
curl -s "http://127.0.0.1:8000/api/content-gaps/questions?kind=missing_image&page=1&page_size=20"
```

3. 记录：
   - `scanned`、`gap_questions`、`by_kind`；
   - #432 是否仍有 `missing_image`；
   - #433 的 `image_refs` 现状（当前无该字段，先用 `check_question` 直查）；
   - 列表 `snippet` 是否含 `<img`。

### 2.2 基线（2026-11-30 实测，供对比）

- `scan_query`：`scanned=4326`、`gap_questions=248`。
- `by_kind`：`missing_image=77`、`missing_blank=35`、`missing_option=16`、`missing_answer=0`、`missing_analysis=111`、`missing_material=15`。
- 实施后（同一工作区，2026-11-30）：`gap_questions=257`、`missing_image=86`；`+9` 来自把选项/要求中的 `<img>`/marker 纳入缺图检查，`data:` base64 内联图已排除。
- #432：题干图存在；`check_question` 无 `missing_image`，只有选项占位。
- #433：题干图 `img_0_11833b8a.png` 存在；`question_image` 表 `img_1_5661de6d.png` 缺文件。

### 2.3 通过条件

- 能用一条命令复现“列表摘要含 `<img`”；
- 确认 432 的缺图提示是否来自旧进程/旧缓存，避免修错对象。

## 3. P1 后端改动

### 3.1 文件

`backend/app/services/content_gaps.py`

### 3.2 函数

```python
def _plain_snippet(text: str, limit: int = 140) -> str:
    """去掉图片标签/占位符/其他标签，压缩空白，供列表纯文本摘要。"""

def _collect_image_refs(q, options, image_rows, cache) -> list[dict]:
    """合并 <img src>、[IMAGE:...]、question_image 三类来源并去重。"""
```

### 3.3 接入

- `check_question(...)` 返回值新增 `image_refs`。
- `scan_query(...)` 的 `items`：
  - `snippet`: `_plain_snippet(str(q.question_content or ""))`
  - `image_refs`: `detail.get("image_refs", [])`
  - 保留 `kinds` / `details` / `missing_images`。

### 3.4 契约

```json
{
  "question_id": 433,
  "snippet": "据此，对该案可做出初步判断是（）",
  "image_refs": [
    {
      "src": "/static/questions/433/img_0_11833b8a.png",
      "url": "/static/questions/433/img_0_11833b8a.png",
      "exists": true,
      "source": "html",
      "label": "题干图"
    },
    {
      "src": "/static/questions/433/img_1_5661de6d.png",
      "url": "",
      "exists": false,
      "source": "question_image",
      "label": "关联图（题干未引用）"
    }
  ]
}
```

### 3.5 通过条件

- `snippet` 不含 `<`、`&lt;`、`[IMAGE:`；
- `image_refs` 覆盖三类来源且去重；
- `by_kind` 计数与 P0 基线一致（允许数据变化导致的真实波动）；
- 无数据库写入。

## 4. P2 前端改动

### 4.1 文件

`src/views/teacher/pc/ContentRepair.vue`

### 4.2 模板

- 摘要：
  - 使用 `renderQuestionSummary(it.snippet)` 作为兜底；
  - 不再用可能含标签的原始 HTML。
- 图片区：
  - `v-for="img in visibleImages(it)"`；
  - `exists`：`<a :href="normalizeImageUrl(img.src)" target="_blank">` + `<img>`；
  - 缺失：虚线占位 + “缺图”红标 + 文件名；
  - 超过 6 张显示“还有 N 张”；
  - 无 `image_refs` 但有 `missing_image`：显示“未解析到图片引用，请定位题目检查”。
- 保留“定位题目补录”“复制题号”。

### 4.3 脚本

- `import { normalizeImageUrl, renderQuestionSummary } from '@/utils/questionRender';`
- 新增 `visibleImages(it)`、`imageName(src)`；
- 不改 `loadSummary/loadList/pickKind/goPage/goFix` 行为。

### 4.4 样式

- `.cr-media` 水平滚动/自动换行，缩略图 96×64，圆角 8px，边框浅灰；
- 缺图占位用 1px 虚线 + 浅红底，不显示破图图标；
- `:focus-visible` 保留 2px 焦点环；
- 移动端媒体区不超出容器。

### 4.5 通过条件

- 浏览器中 #432 / #433 不再显示 `<img>` 文本；
- #432 显示有效缩略图；
- #433 的 `img_0` 显示缩略图，`img_1` 显示缺图占位；
- 筛选、分页、定位按钮正常。

## 5. P3 测试与门禁

### 5.1 后端测试

新增 `backend/tests/test_content_gaps_preview.py`：

1. `test_plain_snippet_strips_img_and_marker`：
   - 输入含 `<img>`、`[IMAGE:...]`、普通文本；
   - 断言无 `<`、无 `&lt;`、无 `[IMAGE:`。
2. `test_image_refs_marks_existing_and_missing`：
   - 用临时目录/ monkeypatch `STATIC_IMG_ROOT`；
   - 一条存在、一条缺失；
   - 断言 `exists` 与 `source`。
3. `test_scan_query_snippet_is_plain_text`：
   - 构造 fake `QuestionBank`；
   - 断言返回 `snippet` 为纯文本且 `image_refs` 存在。

运行：

```bash
cd backend
python -m pytest tests/test_content_gaps_preview.py -q
```

### 5.2 前端

```bash
npm run typecheck
npm run build
```

### 5.3 门禁

```bash
python backend/scripts/gates/gate_all.py --quick
```

需 full-access（已知普通沙箱会在 `subprocess.run` 报 WinError 5）。

### 5.4 浏览器

- 登录教师账号，打开 `#/teacher/questions/repair`；
- 截图：列表摘要、#432、#433、缺图筛选；
- 验证无字面标签、图片状态正确、无横向溢出。

### 5.5 通过条件

- pytest 全绿；
- typecheck 0；
- build 成功；
- gate 4/4；
- 截图证据齐全。

## 6. P4 文档与交付

- 更新方案状态为“✅ 已实施，待人工验收”；
- 更新本计划“交付记录”；
- 更新 `docs/README.md` 活跃索引；
- 清理临时脚本/截图；
- 输出 `git diff --stat` 与证据清单；
- 不 commit / push / merge，除非用户单独批准。

## 7. 风险与回退

| 风险 | 处理 |
|---|---|
| 去掉 HTML 后摘要信息不足 | 保留 140 字纯文本 + 缩略图 + 定位入口 |
| 图片地址格式多 | 复用 `normalizeImageUrl`，不新写解析 |
| `question_image` 缺图与题干图混淆 | `source` + 标签区分，题干未引用的标“关联记录缺失” |
| 列表响应变大 | 只回元数据，不回二进制；每题最多展示 6 张 |
| 误改计数 | 不改 `KINDS/by_kind`；P0/P3 对比计数 |
| 回退 | 回退 `content_gaps.py`、`ContentRepair.vue`、`questionRender.d.ts` 三个文件；无数据库变更 |

## 8. 文件清单

- `backend/app/services/content_gaps.py`
- `src/views/teacher/pc/ContentRepair.vue`
- `src/utils/questionRender.d.ts`（补 `normalizeImageUrl` 命名导出声明）
- `backend/tests/test_content_gaps_preview.py`（新增）
- `docs/superpowers/specs/内容修复中心_HTML泄漏与缺图预览方案_v1.md`
- `docs/superpowers/plans/内容修复中心_HTML泄漏与缺图预览_实施计划_v1.md`
- `docs/README.md`

## 9. 批准清单

- [x] 确认 P0–P4 范围
- [x] 确认不新增 `html_leak` 缺口分类（按渲染问题处理）
- [x] 确认不改学生端
- [x] 确认不自动补图
- [x] 确认实施完成后再单独申请 commit

## 10. 交付记录（2026-11-30 实测）

- 后端：`pytest backend/tests/test_content_gaps_preview.py tests/test_route_roles.py -q -p no:cacheprovider` → **10 passed**（其中新增 4 个）。
- 前端：`npm run typecheck` → 0；`npm run build` → 成功（4435 modules，45.42s）；`gate_all.py --quick` → 4/4 PASS。
- 浏览器：`#/teacher/questions/repair` 显示 `257 全部缺口 / 86 配图缺失 / 35 横线 / 16 选项 / 0 答案 / 111 解析 / 15 材料`；摘要无字面 `<img`；#432 有效缩略图，`naturalWidth=1360`；#433 一张有效图 + 一张“关联记录缺失”虚线占位，`naturalWidth=1091`。
- 计数口径变化：旧基线 248/77 → 新 257/86，`+9` 来自选项/要求中的缺图引用纳入检查；`data:` base64 已排除。
- 回退：`backend/app/services/content_gaps.py`、`src/views/teacher/pc/ContentRepair.vue`、`src/utils/questionRender.d.ts`、`backend/tests/test_content_gaps_preview.py`；无数据库变更。
- 分支：`fix/content-repair-preview-20261130`；未 commit / push / merge。
