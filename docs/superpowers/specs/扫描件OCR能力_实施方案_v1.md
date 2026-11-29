# 扫描件 OCR 能力 实施方案 v1（T107）

- 立项依据：用户 2026-11-27 决策「OCR 要立项，实现各类型账号 OCR 能力」
- 前置数据：`docs/superpowers/specs/46套试卷答案配对体检报告_v1.md`（6 套答案 PDF 文字层 0 字符）
- 状态：**阶段一已实现并验收**（详见第 5 节）；阶段二见第 6 节

## 1. 为什么要做

46 套「题本 + 答案」全量体检的结论：**6 套答案 PDF 的文字层是 0 字符**——整页就是一张扫描图，
pdfplumber / PyMuPDF / PyPDF2 三档解析全部返回空。这不是"解析器有 bug"，文本解析类手段
天花板就在这里：

| 卷 | 页数 | 文字层字符 | 内嵌图片 |
|---|---|---|---|
| 2017年多省联考《公安专业科目》考试 | 24 | **0** | 24 |
| 2021年3月28日多省（市、区）公务员联考 | 27 | **0** | 27 |
| 2022年7月10日多省联考精选题 | 48 | 224（只有水印） | 48 |
| 2025年国家公务员考试 | 43 | **0** | 43 |
| 2025年天津市公务员考试 | 41 | **0** | 41 |
| 2025年广东省考试录用公务员 | 20 | **0** | 20 |

合计 **203 页**。这 6 套卷此前 100% 无法建卷（学生端会被 D84-B 判"答案只覆盖 0/N 题"）。

## 2. 引擎选型（实测，非推断）

| 引擎 | 结论 |
|---|---|
| **RapidOCR（onnxruntime）** | ✅ **选它**。`pip install rapidocr-onnxruntime`，onnxruntime 1.32 有 **cp314** 轮子，模型随包、无需联网下载；中文识别准确 |
| EasyOCR（已装 1.7.2 + torch 2.12 cpu） | 可用，但慢（torch cpu 推理），留作备用 |
| Tesseract | ❌ 本机没有可执行文件，`pytesseract` 装了也没用 |

速度实测（DPI 150，本机 CPU，同一 3 页样本）：

| 配置 | 单页耗时 |
|---|---|
| 默认 | 5.6 s |
| `intra_op_num_threads=8` | 5.3 s |
| `intra_op_num_threads=12` | 5.0 s |

→ **线程调优只快 ~10%，压不到秒级**。203 页全量约 19 分钟、单份最大 48 页约 4.4 分钟。
**这直接决定了架构必须是"后台任务"而不是"同步请求"**（网关 60 s 就会把请求掐断）。

准确度样例（2017 联考答案 PDF 第 1 页，OCR 原文）：

```
1、正确答案是：D
解析
本题考查公安时政。
2016年5月20日，习近平总书记主持召开中央全面深化改革领导小组第二十四次会议。
…
故正确答案为D。
```

→ 题号、选项字母、结论句都能读出来，**可以直接复用现有 `parse_answer_lines()`**。

## 3. 设计

```
上传题本/答案（docx | pdf）
        │
        ▼
ocr_service.extract_lines_hybrid(path)     ← 三端共用唯一入口
        │  ① 先走文字层解析（行为与改造前完全一致，40 套能解析的卷一个字节都不变）
        │  ② 文字层为空/极稀（<40 字符/页）才 OCR
        ├── 命中缓存 backend/data/ocr_cache/<sha256>_d150.json → 秒回
        └── 逐页 PyMuPDF 渲染(150dpi) → RapidOCR → 按 y→x 排序成行
        │
        ▼
paper_docx_parser.parse_answer_lines(..., judge_out)   ← 既有 6 种格式规则 + 判断题映射，全部复用
        │
        ▼
草稿（MaterialParseJob.draft_json）→ 预览 → 确认建卷
```

四条硬设计：

1. **先文字层、后 OCR**（`extract_lines_hybrid`）。绝不无条件跑 OCR——那会把 40 套本来
   秒级解析的卷拖到几分钟，还会引入 OCR 误识风险。
2. **按文本行序排序**。RapidOCR 的返回顺序是检测顺序，而题本切题、答案归属都依赖"行序"
   （本项目已出现过"答案配到别的题"的事故），所以按 `(y, x)` 排序。
3. **结果落盘缓存**，键 = 文件 sha256 + DPI。上传-失败-重试是常态，重复 OCR 4 分钟不可接受。
4. **不猜**：OCR 只负责"把图变成字"，答案归属仍由既有规则判定；识别不出的题就是没有答案，
   交给预览页人工补（与既有 D84-B 流程一致）。

分流阈值（可用环境变量覆盖）：

| 参数 | 默认 | 作用 |
|---|---|---|
| `OCR_SYNC_MAX_PAGES` | 3 | ≤3 页在请求里同步 OCR（约 18 s），超过转后台任务 |
| `OCR_MAX_PAGES` | 200 | 后台任务页数上限，防止超大扫描件占死机器 |
| `OCR_DPI` | 150 | 渲染 DPI（实测 150 已足够，200 更慢且收益小） |
| `OCR_MIN_CHARS_PER_PAGE` | 40 | 每页非空白字符低于此值判为"无文字层" |
| `OCR_CACHE_DIR` | `backend/data/ocr_cache` | 缓存目录（已在 `.gitignore` 的 `backend/data/*` 覆盖内） |

## 4. 三端覆盖（"各类型账号"落到具体入口）

OCR 不在 UI 里做，而做在**解析服务层**——因为三类账号的解析都过同一条链路：

| 账号 | 入口 | 走到的函数 | 状态 |
|---|---|---|---|
| 学生 | 资料页「＋ 上传资料 → 逐题确认后再建卷」`POST /api/materials/my/paper/parse` | `_parse_papers_into_draft` → `extract_lines_hybrid` | ✅ 扫描件转后台 OCR + 前端轮询进度 |
| 教师 | 同上（同一端点，角色校验放行 student/teacher） | 同上 | ✅ 同上 |
| 管理员 | 资料页「导入资料」`POST /api/admin/files/upload`、`POST /api/admin/{id}/ensure-paper`、`POST /api/admin/papers/{pid}/answers/parse` | `_parse_exam_questions` → `extract_lines_hybrid` | ✅ 已接（同步，见 6.1） |

前端改动（`src/components/materials/PaperParseDialog.vue`）：上传后若后端回 `status=parsing`，
每 3 秒轮询 `GET /api/materials/my/paper/parse/{job}`，把 `progress`（"12/24 页"）显示成
「正在 OCR 识别扫描件：…」，ready 后自动进逐题预览；失败则显示后端 `error`。

## 5. 阶段一验收

| 用例 | 结果 |
|---|---|
| `_run/test_ocr_service.py`（离线：判定/真 OCR/缓存） | ✅ **6/6** |
| `backend/tests/e2e/verify_ocr_scan_pdf.py`（在线：学生+管理员两条链路） | ✅ **8/8** |

关键实测数字：

| 场景 | 结果 |
|---|---|
| 2017年多省联考（24 页扫描件，0 字符文字层） | OCR 24 页 / 170 s → 1103 行 → **97/100 答案**（缺 40、80、98） |
| 2025年广东省（20 页扫描件） | 学生端上传 **0.4 s 返回** `status=parsing` → 后台 OCR → **36/40 答案** |
| 缓存命中 | 同一文件第二次 **0.05 s** |
| 文字版答案（2016 联考，1703 字符/页） | 判定 **不需要 OCR**，行为零变化 |
| 管理端同款函数 `_parse_exam_questions` | 同样拿到 36/40 |

## 6. 已知限制与阶段二

1. **管理端仍是同步 OCR**：管理员上传 48 页扫描件，请求会挂 4 分钟（学生端已走后台）。
   阶段二：把 `_parse_exam_questions` 也改成"建任务 + 后台跑 + 轮询"，管理端批量导入页加进度条。
2. **OCR 覆盖不到 100%**：2017 联考 97/100、2025 广东 36/40。原因是被硬换行切开的结论句、
   低分辨率页、题号与答案分列排版。按用户口径（缺 1 题不允许建卷），这些卷仍需在预览页
   人工补最后几题——这正是既有"逐题确认"步骤存在的意义。
3. **进度只在内存**：`_OCR_PROGRESS` 是进程内字典，服务重启会丢（任务本身仍在 DB 里，
   重启后状态会停在 `parsing`，需要人工重上传或清理）。阶段二把进度写进表。
4. **单机串行**：OCR 期间占用 CPU（5–6 s/页）。多人同时上传扫描件会排队。
5. **图片题本**同样受益，但题本 OCR 对行序更敏感，实测 2023-2-26 的软换行题本走文字层即可，
   暂未发现必须 OCR 的题本（若出现再补用例）。

## 7. 运维手册（片段）

```powershell
# 预扫（上传前先把答案 OCR 好，之后用户上传就命中缓存、秒回）
cd backend
C:\Python314\python.exe -c "from app.services.ocr_service import extract_lines_hybrid as h; h(r'..\题库\答案解析（不用打印）\2025年天津市公务员考试《公安专业科目》答案.pdf')"

# 看缓存
Get-ChildItem backend\data\ocr_cache

# 清缓存（改了 DPI 或引擎后再清）
Remove-Item backend\data\ocr_cache\* -Force
```

依赖安装（换机后）：

```powershell
C:\Python314\python.exe -m pip install rapidocr-onnxruntime
```

引擎不可用时：`ocr_service.engine_ready()` 返回 `(False, 原因)`，解析接口会退回"只读文字层"，
并把 `stats.answer_source.ocr_error` 带出来——**不会让整个解析功能挂掉**。

## 8. 明确没做（边界）

- 不做 PDF 版面还原（表格/双栏重排）；只按行序输出，够用即可。
- 不做手写体识别（题库语料全是印刷体）。
- 不接云 OCR（按页计费 + 学生数据出境，与本项目"数据不出本机"口径冲突）。
- 不自动把 OCR 结果写进 `question_bank.answer`：必须经"逐题确认"这一步（人工看一眼）。
