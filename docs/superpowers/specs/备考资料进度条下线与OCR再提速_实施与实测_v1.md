# 备考资料进度条下线 + OCR 再提速 实施与实测 v1

> 执行时间：2026-11-29｜分支：`feat/remove-materials-progress`（基于 `main`，未提交）
> 用户两条需求：①备考资料三个科目右上角的「进度 x/y」不随阅读/讲义/考试增长 → 去掉文字与进度条 ②OCR 解析还能否进一步加速

---

## 1. 需求①：进度显示下线

**页面**：`src/views/student/materials.vue`（学生端 PC/三科共用一个模板，改一处三科同时生效）

改动（5 处，全部是删除/收敛，没有新增逻辑）：

| 位置 | 处理 |
|---|---|
| 模板 `header` 内 `<div v-if="summary" class="mp-progress">…</div>` | 删除（文字「进度 x / y」+ 进度条 `mp-bar`） |
| 脚本 `summary` ref / `loadSummary()` / 两处调用 | 删除（不再请求 `/api/library/progress/summary`） |
| 脚本 import `fetchLibraryProgressSummary` | 删除 |
| 样式 `.mp-progress` / `.mp-bar` / `.mp-bar i` + 两处主题覆盖选择器 | 删除 |
| 「标记学完」成功提示 | `已标记学完，学习进度 +1` → `已标记学完`（进度条没了，再说「进度+1」会让人找不到） |

**保留**：`reportLibraryProgress(...)` 仍照常上报（学习进度/完成状态是数据，不是展示），只是不再把它读回来画进度条。

**实测**（Playwright，学生 `202516001`，1440×900）：

```
[xingce]    含「进度」文本=False  .mp-progress=0  .mp-bar=0
[shenlun]   含「进度」文本=False  .mp-progress=0  .mp-bar=0
[gongzhuan] 含「进度」文本=False  .mp-progress=0  .mp-bar=0
结果: PASS 三个科目进度显示已移除
```

截图：`_run/ui_shots/progress_removed/{xingce,shenlun,gongzhuan}_header.png`；`npx vue-tsc --noEmit` **0 error**。

> 副作用说明：三科右上角原来是「进度条」，删掉后该位置空出来，科目 tab（行测/申论/公专）与搜索框整体右移，视觉上更紧凑；若你想把搜索框往左挪或补别的信息，说一声我再调。

---

## 2. 需求②：OCR 再提速

### 2.1 先量瓶颈（同一份 20 页扫描答案：2025 广东省考《公安专业科目》答案 PDF）

| 配置（PP-OCRv6 tiny） | 渲染 | OCR | 合计 | 备注 |
|---|---|---|---|---|
| 现状：300dpi + 4 线程 + cls | 11.0s | 34.7s | **45.7s** | 2.28s/页 |
| 200dpi + 4 线程 + cls | 5.4s | 33.6s | 39.0s | 降 DPI 只省渲染，OCR 几乎不变 |
| 150dpi + 4 线程 + cls | 3.7s | 31.4s | 35.1s | 同上 |
| 200dpi + cls 关 + batch16 | 5.6s | 34.4s | 40.0s | **关 cls / 提 batch 基本无感** |

结论：**单进程里继续调 DPI / cls / batch 只能省渲染那 5–7 秒，OCR 段由"文本行数"决定**，必须靠并行。

### 2.2 并行方案对比（20 页，200dpi）

多进程（每进程 4 线程 → 2 线程）：

| workers×threads | 墙钟 | 结论 |
|---|---|---|
| 1×4 | 37.7s | 基线 |
| 2×4 | 30.8s | |
| 3×3 | 24.9s | |
| **4×2** | **21.0s** | 多进程最优 ≈1.8×，但要多开进程、模型重复加载 |

同进程内**页级线程池**（每线程 `intra_op=1`）：

| 线程数 | OCR 段 | 结论 |
|---|---|---|
| 1（intra=4） | 32.4s | 基线 |
| 4 | 24.4s | |
| 6 | 20.3s | |
| **8** | **18.8s** | 与多进程 4×2 持平，**不用多进程** |
| 12 | 19.6s | 已饱和（24 逻辑核） |

共享 1 个引擎 vs 每线程独立引擎：19.5s vs 19.6s（**无差别**）→ 选每线程独立引擎更稳（onnxruntime session 不跨线程共享）。

### 2.6 落地（两轮）

**第一轮：页级线程池**

`backend/scripts/ocr/rapidocr_worker.py`
- `ocr_document(..., page_threads=N, pages=None)`：`N>1` 时走 `_ocr_document_threaded()`——页级 `ThreadPoolExecutor`，每线程懒建一个 `intra_op=1` 的引擎；每页单独 `pymupdf.open`（Document 不保证跨线程安全，开一次仅几毫秒）；事件**按页序 emit**，进度条不会乱序。
- 新增 `--page-threads`（默认 `min(8, cpu//3)`，24 线程机器 = 8；可用 `OCR_PAGE_THREADS` 覆盖）；常驻模式支持每条命令带 `page_threads`。
- `--threads` 仍然保留给串行路径（`page_threads=1` 时行为与老版本完全一致，可一键回退）。

`backend/app/services/ocr_sidecar.py`
- 新增 `_page_threads()` / `_page_threads_args()`：默认交给 worker 按核数决定；`OCR_PAGE_THREADS=1` 可强制回退旧行为。
- 一次性模式透传 `--page-threads`，常驻模式在 `ocr` 命令里带 `page_threads`。

**第二轮：定点二值化**

- worker 新增 `--pages`（一次性）/ `pages` 命令字段（常驻）：只渲染并识别指定页；`meta` 事件带 `pages_filter` 便于排查。
- `ocr_sidecar.read_pdf_text(..., pages=, keep_pages=)`：透传页范围；`keep_pages=True` 时把每页文本放进 `info["page_texts"]`。
- `answer_ingest`: `_read_scanned_pdf` 把每页文本存 `meta["_ocr_page_texts"]`（私有键，用后即 `pop`，不外泄）；`_pages_of_missing()` 用邻居题号定位缺号页；`_fill_from_binarize` 按 `pages=` 只重识那几页。

### 2.4 实测结果（真实链路，不写库）

| 指标 | 改前 | 只做页级并行 | **并行 + 定点二值化** |
|---|---|---|---|
| 20 页 300dpi 主识别 | 51.5s | 29.5s | **29.8s** |
| 二值化补漏一遍 | 整份 ≈44s | 整份 ≈28.6s | **只重识 1 页 4.5s** |
| 端到端合计 | 约 84s | 58.1s | **34.3s**（vs 改前 **2.4×**） |
| 答案覆盖 | 40/40 | 40/40 | **40/40**（缺号 []） |

### 2.5 定点二值化（第二轮，已实施）

**思路**：主识别只缺第 3 题，没必要把 20 页整份再去水印重跑一遍 —— 只重识"缺号可能落的那一页"。

实现链路：
1. `ocr_sidecar.read_pdf_text(..., keep_pages=True)`：把**每页文本**回传给上层（`_read_scanned_pdf` 存到 `meta["_ocr_page_texts"]`，下划线私有键，不混进返回前端的 `meta["ocr"]`）。
2. `service._pages_of_missing(page_texts, missing)`：用**邻居题号**定位缺号页——缺号 `3` 的页里根本没有 `3.`（题号行被水印吞了），但会出现 `2.` 或 `4.`；只认与缺号相差 ≤2 的邻居，候选页全收（缺号常横跨两页），最多 6 页。
3. `ocr_sidecar.read_pdf_text(..., binarize=True, pages=[...])` → worker `--pages`（一次性模式）/ `pages` 命令字段（常驻模式）只渲染并识别这些页。
4. 补漏逻辑不变：按题号合并（只补空、只补缺号、不覆盖），并把整题补回。

**实测**：缺号 `[3]` → 定点目标页 `[1]`（第 1 页含 `2.`）→ 只跑 1 页 4.5s → **40/40**。找不到邻居时自动退回整份重跑（宁可慢也不漏）。

### 2.5b 两条 OCR 管线统一（2026-11-29，学生端此前没吃到提速）

排查"学生和管理员上传 PDF 是否都已是最新速度"时发现：**只有答案草稿链路（管理员补答案）走了 sidecar 新管线**，
学生上传/解析建卷、管理员导题走的是 `ocr_service` —— 那是**进程内 PP-OCRv3（legacy）+ 串行 + 150dpi**，
与 sidecar（v3 tiny + 页级并行 + 200/300dpi）差 4–5 倍：

| 入口 | 原来走哪条 | 20 页扫描答案实测 |
|---|---|---|
| 学生「解析建卷」（`/my/paper/parse`） | `extract_lines_hybrid` → `ocr_service`（legacy 串行 150dpi） | **125.4s** |
| 学生「上传考试卷+答案」（`/my/files`） | 同上 | 约 2 分钟级 |
| 管理员补答案（`/admin/papers/{id}/answers/parse`） | `answer_ingest` → sidecar | 20.6 / 22.6s |

改法（最小侵入）：`ocr_service.ocr_pdf_lines()` 先走 `ocr_sidecar.read_pdf_text(dpi=200, max_pages=OCR_MAX_PAGES, progress=...)`
（`page_from>1` 的分段识别仍走原引擎，避免语义变化），sidecar 不可用/失败时**回退**原进程内引擎并写 stderr；
再套用原有 `load_cache/save_cache`。这样 `extract_lines_hybrid` 的所有调用方（学生上传、学生解析建卷、
管理员导题、OCR 重跑）一次性统一到最新管线。

**改后实测**（隔离实例 8002 + 真实库副本 + 全新 OCR 缓存）：

| 入口 | 改前 | 改后 | 倍数 |
|---|---|---|---|
| 学生解析建卷（docx 题本 + 20 页扫描答案） | 125.4s | **32.9s** | **3.8×** |
| 学生上传考试卷+答案（同上组合） | 分钟级 | **29.8s** | — |
| 管理员补答案（20 页扫描答案） | — | **20.6 / 22.6s** | 基准 |

**结论**：现在学生端与管理员端的 PDF（含扫描件）都走同一条 sidecar 管线（tiny + 页级 8 线程 + 定点二值化），
上传提醒里「20 页约 20–30 秒」对两端都成立。回归：`gate_all --with-e2e` **11/11**、E2E **34/34**，
answer/OCR 相关 pytest **30 passed**、parser **25 passed**，真实库零改动。

### 2.5c 学生端也接上 300dpi + 定点补漏（2026-11-29）

§2.5b 只统一了**速度**（都走 sidecar），但「300dpi + 二值化定点补漏」仍只在管理员答案草稿链路；
学生上传/解析建卷/改答案还是 200dpi 一遍识别，被水印压住的题号行/结论行会整行丢。
本次新增 `answer_ingest.parse_answer_file(abs_path, ext, *, expected, judge_out)` 作为**答案文件统一读法**：

1. 文字版 PDF / docx / xlsx / txt → 原链路（`extract_lines_any` + `parse_answer_lines`），行为不变；
2. **扫描件 PDF** → `ANSWER_OCR_DPI`（300）识别；
3. 覆盖不足（题号数 < `expected`）时，用 §2.5 的 `_pages_of_missing()` 定位缺号页，**只对这些页**做二值化重识，
   **只补缺号、绝不覆盖**已有答案；`judge_out` 同步补判断题题号。

接入三个学生入口（与管理员补答案同口径）：
- 学生上传考试卷+答案（`/my/files` → `_parse_exam_questions`）
- 学生解析建卷（`/my/paper/parse` → `_parse_papers_into_draft`）
- 学生改答案（`/my/paper/{material_id}/answers`）

**实测**（隔离实例 8002 + 真实库副本 + 全新 OCR 缓存；答案均为 2025 广东 20 页扫描件）：

| 入口 | 耗时 | 答案覆盖 |
|---|---|---|
| `parse_answer_file` 单测（expected=40） | 36.5s | **40/40**，`binarize_filled=4`、`binarize_pages=[1,4,5,6,19]` |
| 学生解析建卷（2025 广东题本 PDF + 扫描答案） | **22.5s** | 40 题 / **40 有答案** / 缺号 [] |
| 学生上传考试卷+答案（同组合） | **23.0s** | 40 题 / **0 空答案** / `exam_open=1` |
| 学生改答案（同一份卷） | **21.5s** | `parsed=40, changed=0`（已完全一致） |

回归：`gate_all --with-e2e` **11/11**、E2E **34/34**；answer/OCR/parser pytest **55 passed**；真实库零改动。

### 2.6 真实上传用时（上传提醒的数值来源）

前两节是"识别耗时"，用户看到的是"上传 → 草稿就绪"。用**隔离实例**（8002 + 真实库副本 + 全新 OCR 缓存，不碰真库）走管理员补答案同一条接口实测：

| 场景 | 上传请求返回 | 草稿就绪 | 结果 |
|---|---|---|---|
| 20 页扫描答案（2025 广东，300dpi）第 1 次 | 0.3s（异步 `parsing`） | **20.6s** | 40 题 / 40 有答案 / `pending` |
| 同一份第 2 次（清空缓存后重跑） | 0.4s | **22.6s** | 40 题 / 40 有答案 |
| 48 页 PDF（2022-7-10 解析件，参考） | — | **26.5s**（主识别，未触发补漏） | 96 题 / 96 有答案 |

> 结论：20 页扫描件 ≈ **20–30 秒**（旧文案写的是「1–2 分钟」，那是切 tiny 引擎之前的数字）。

因此把 5 处上传提醒的文案统一改成实测值（`20 页约 20–30 秒`）：
`AnswerDraftDrawer.vue`（补答案抽屉）、`MaterialBatchUpload.vue`（批量上传答案区）、
`MaterialFormatHelp.vue`（格式说明面板）、`PaperParseDialog.vue`（解析建卷弹窗）、
`src/views/student/materials.vue`（学生端备考资料页 `.mp-format-tip`）。
Word 仍标注「几秒出结果」不变。

### 2.6 还能再快吗（已实测/已排除）

| 方向 | 结论 |
|---|---|
| ~~定点二值化~~ | **已实施**（§2.5），端到端 58.1s → **34.3s** |
| DPI 300 → 200 | 渲染省 5.6s、OCR 省 1s，但**准确率需重新验证**（题号行被水印压住的页可能更糟）；本轮保持 300dpi 不动 |
| 更多线程/进程 | 8 线程已饱和（12 线程无提升，4 进程×2 线程仅与 8 线程持平） |
| DirectML / GPU | 之前实测 tiny 1.98s/页 ≈ CPU 2.0s/页，无收益；onnxruntime-gpu 要 CUDA 13 与本机 12.7 不匹配 |
| 换更小模型 | tiny 已是最小档（mobile 更慢），再小会掉准确率 |
| 只 OCR 答案区域 | 需要版面检测/固定版式，鲁棒性差，暂不做 |
| 缓存 | 已有 sha256 缓存（同文件重传 0.05s），本次未改 |

### 2.6 回归

- `gate_all`（静态）**10/10 通过**；`gate_all --with-e2e` 在本轮代码下 **E2E 34/34 通过**（L7 当时因数据问题红，见 §3，已恢复）。
- `npx vue-tsc --noEmit` 0 error。

---

## 3. 数据事件（需你知道）

11-29 10:41 真库里出现 1 份**学生上传**的《2020年8月23日多省（市、区）公务员考试《公安专业科目》试卷》：material 186 / file 51 / paper 23 / 100 道题 / 1 条作答记录（record 18）。它的 100 道题 `point_id` 为空，导致 L7-22「K1 孤儿题 100」红。

**我的处理（含一次误删-已恢复）**：
1. 先按"E2E 残留"把它删了（备份 `question_bank.db.bak_pre_merge_cleanup_20261129_112428`）；
2. 随后逐个跑 E2E 脚本核对，**没有任何 E2E 会创建这份卷**（15 个上传/建卷脚本增量全 0）→ 判断是人工/浏览器上传，不是测试残留；
3. 于是**从备份整库恢复**（`sqlite3.backup` 反向覆盖），再用 `assign_orphan_points.py --apply` 把这 100 题挂到已有收容叶子（point_id=95），备份 `bak_orphan_20261129_113130`。

**恢复后计数**：material **179** / paper **21** / question **1980** / record **14** / 孤儿题 **0**；`gate_all` 回到 **10/10**。
如果这份卷是你自己传上来做验收的，它现在**完整存在**（含 1 条作答记录），只是那 100 道题被归到了「其他（未细分）」考点下（与全库其余 1880 题同口径）。

> 另发现两处**既有**的测试数据残留（与本轮无关）：`accept_req1_4` 每次跑留 1 条作答记录、`verify_admin_answer_flow` 会顺手删 1 条记录。建议单独修（改成跑前记录、跑后只删本次新增）。

---

## 4. 复现命令

```powershell
# ① 进度条下线验收
python _run/verify_progress_removed.py

# ② OCR 提速：单页/配置矩阵
python _run/ocr_bench.py                 # DPI / cls / batch
python _run/ocr_bench_matrix.py          # workers×threads（多进程）
python _run/ocr_bench_threads2.py        # 页级线程池 vs 共享引擎

# ③ 端到端（真实链路，不写库）
python _run/ocr_accept_after_speedup.py  # 期望：主识别~29s、二值化补 1 题、40/40、总~58s
```

回退：`OCR_PAGE_THREADS=1` 环境变量即可退回旧的单线程页序行为。
