# 整体验收报告（计划 Task 1–10 全量）v1

> 日期：2026-11-27
> 范围：`docs/superpowers/plans/待办与缺陷收口_实施计划_v1.md` 全部 10 个 Task
> 结论：**验收通过**。全量门禁 11/11、E2E 29/29、`vue-tsc` 0 error、数据基线干净。

---

## 1. 验收结论一览

| 项 | 期望 | 实测 | 判定 |
|---|---|---|---|
| `gate_all --with-e2e` | 全绿 | **11/11 通过**（L0/L1-G/L3/L1/L1-H/L2/L4/L5/L6/L7/E2E） | ✅ |
| E2E 用例 | 全通过 | **29/29** | ✅ |
| `npx vue-tsc --noEmit` | 0 error | **0 error** | ✅ |
| 重复路由 | 0 组 | **0 组**（609 条声明） | ✅ |
| 悬挂资料 | 0 条 | **0 条** | ✅ |
| 回收站历史行 | 7 条未动 | **7 条**（`deleted_at` 为空，从未被清理） | ✅ |

---

## 2. 十个 Task 的完成情况

| Task | 内容 | 状态 | 证据 |
|---|---|---|---|
| 1 | 管理端给已有卷补答案（D87） | 已完成 | `verify_admin_answer_flow` 8/8 |
| 2 | 回收站真定时清理（D81） | 已完成 | `verify_purge_job` 7/7、`verify_delete_deleted_at` 5/5 |
| 3 | 解析建卷保存原件（D85） | 已完成 | `verify_parse_stores_file` 7/7、`verify_parse_file_preview_ui` 4/4 |
| 4 | 两个建卷入口收敛（D79） | 已完成 | `verify_d79_d93_ui` 8/8 |
| 5 | 被拦后一键改传资料试卷（D86） | 已完成 | `verify_d86_retry_material` 5/5 |
| 6 | 手机/平板补齐资料库能力（D82） | 已完成 | `verify_d82_mobile_mine` 4/4 |
| 7 | 回归脚本进门禁（T98） | 已完成 | `gate_e2e.py` 29 用例 + `--with-e2e` |
| 8 | `POST /my` 契约统一（E5） | 已完成 | `verify_my_create_contract` 7/7 |
| 9 | 数据与路由治理（E1/E4/D83） | 已完成 | 悬挂 0、重复路由 0 组 |
| 10 | 题目完全私有（D88，只出方案） | 已完成 | `题目私有化_实施方案_v1.md` |

---

## 3. 本轮（D108/D109/D104 + 建议项）做了什么

### 3.1 Task 8：E5 契约
- `POST /api/materials/my`、`POST /api/materials/my/card` 返回体补 `material_id`（与 `id` 同值，纯增量）
- `CardCreateForm.vue` 补 `material_id = id` 回退，调用方只认一个字段
- 新增 `verify_my_create_contract` 7/7

### 3.2 Task 9：E1 + D83
- **E1**：material 128 的悬挂卷号 `GZ-2016-JX-T` 清空（改前二次确认该卷号在 `exam_paper` 里确实不存在）
- **D111**（本轮追加）：该资料的 `badge` 列也清空 —— 前端取 `paper_code || badge`，只清一半会继续显示编号、仍暗示"有卷"
- **D83**：重复路由 4 组 → 0 组
  - 删 `agent.py::import_today_task`（同路径声明两次，无按名引用）
  - 删 `papers.py` 的 GET/PUT `/{paper_id}`、POST `/{paper_id}/publish`（被 `paper_generation.py` 遮蔽）

### 3.3 去重时揪出的真 bug（重要）
`emit_exam_snapshot`（文档投影事件）原来只写在**被遮蔽的** `papers.py::publish_paper`/`update_paper` 里，
**从未执行** → L7-19 长期靠死代码假通过，真正生效的发布/更新路径一次都没发过文档快照。

修法：emit 补到 `paper_generation.py` 的生效端点；L7-19 的检查目标从 `papers.py` 改成 `paper_generation.py`
（门禁必须查活的文件，否则还会被死代码骗）。L7 现在 **16 PASS / 0 FAIL**。

### 3.4 Task 10：D88 方案（只写文档）
影响面实测：`QuestionBank` **574 处 / 40 文件 / API 层 20 模块**。
方案给出：加两列 + 迁移 SQL + 收敛成单一 `visible_question_filter()`、8 类入口按风险排序、
分三期（阶段 1 只做最危险的 3 个入口，1–2 天；阶段 2 才是 20 模块审计）。

### 3.5 D104：广西卷 10 题补答案并开考
- 答案 Q87–Q96：`B/B/A/A/B/A/A/A/B/B`（A 五题、B 五题），写前逐题核对、写后逐题复验
- **解析也换掉**：只修答案的话学生看到的解析还在讲别的题；按官方 PDF 正确块
  88/89/90/91/92/94/95/96/97/98 回填 `answer_analysis`
- 内容级校验 `audit_gx_scope`：修前 **10 题错位** → 修后 **0 题错位**
- 重新开考；新增 `verify_gx_paper_ready` 5/5（96 题全有答案、学生可进、18 道判断题选项与答案齐、
  抽查 5 题解析话题与题干一致、其它 4 套公开卷不受影响）

### 3.6 D112：`mode=exam` 的 500（本轮修复）
`GET /api/papers/{id}?mode=exam` 原返回 **500**：该模式会 pop 掉 `answer`，而
`QuestionResponse.answer` 声明为必填 `str` → pydantic 校验失败。改为 `Optional[str] = None`。
新增 `verify_paper_detail_modes` 5/5：三种 mode 都 200，**exam 模式答案全为 null（不泄露）**，
preview 模式仍带答案（没隐藏过头）。

---

## 4. 数据基线（验收时实测）

| 项 | 值 | 说明 |
|---|---|---|
| `study_material` | **154** | 145 公开 + 9 私有（含用户 14:34/14:38 上传的两套） |
| `exam_paper` | **14** | 12 + 用户 paper 15 / 16 |
| `question_bank` | **1359** | 1162 + 用户两套卷的 197 题 |
| `paper_question_relation` | **1259** | 1062 + 197 |
| `exam_record` | **9** | 含用户 17:47/17:49 两次真实作答（2 分 / 5 分） |
| `material_parse_job` | 0 | 无遗留任务 |
| 回收站 `status=-1` | 8 条（其中 `deleted_at` 为空的历史行 **7** 条） | 历史行从未被 7 天清理动过 |
| 悬挂资料 | **0** | E1 已修 |
| 重复路由 | **0 组** | D83 已修 |

公开卷状态：4 套（8/9/10/11）可考；**广西卷 12 已补答案并开考**（96 题全覆盖）。

---

## 5. 明确的遗留（不在本轮范围 / 需产品决策）

| # | 事项 | 说明 |
|---|---|---|
| T107 | 6 份扫描件答案 PDF 的 OCR | 纯图 PDF，`parse_answer_lines` 抽到 0–5 条。需要 OCR 通道（仓库有 `mineru` 相关设施），是一次独立功能，非解析 bug |
| — | 若干答案文件仍有缺号（甘肃 55–62、2019 届 68、2020年8月23日 37、2023年1月7号 66 条） | 与"枚举劫持"不同源：这些块在 PDF 里没有可解析的结论句，需人工或 OCR。**不影响**已上线的 5 套可考卷 |
| D103 | 验收截图是否改为不入库 | 目前每跑一次全量会刷新一批 PNG 并产生提交噪音 |

---

## 6. 本轮清理（用户「无用的东西清掉」）

删除 **41 项 / 约 93 MB**，全部为可重建或纯临时：

| 类别 | 内容 |
|---|---|
| 仓库根 | `文件`（0 字节空文件） |
| 缓存 | `storage/`（原件预览缓存，可重建） |
| `_run` 临时 | `_edge_profile_probe`（Playwright 配置）、`_tmp_*`（11 个验收临时目录）、`_wb*.png`（截图中间文件） |
| 日志 | `backend/logs/app.log.1/.2/.5`（已轮转）、`logs/backend*.out.log`（20 个历史重启日志，保留当前 `backendW.out.log`） |

**刻意不删**（有留存价值或属他人工作）：
- `_run/video_*`（**1.14 GB**，AI 讲师视频实验产物）
- `_run/*.db`（4 个约 49 MB 的探测备份）
- `_run/*.py`（908 个历史验收脚本）
- `backend/data/*.bak*`（R8：禁止清理）

> `_run` 清理后仍约 1.49 GB，其中 1.14 GB 是 video_*。这部分建议你自己确认后
> 决定是否归档/删除 —— 它是别的任务产物，我没有擅自处理。

---

## 7. 提交状态

- 分支：`feat/d82-d86-mobile-private-lib`（本地，**未推送、未合并**，按 D102）
- 本轮新增提交：Task 8/9/10 + 广西卷补答案 + D111/D112 + 探针清理 + 本报告
- `main` 未移动，`origin` 未触碰
