# D2「require_full 先写入后报错」改动预演 v1

> **状态更新（2026-11-28）**：用户已批准，**本预演已按 §4 实施并复测通过**。
> 实施结果与遗留项见《缺陷修复记录_v1_20261128.md》：被拦套答案写入量 0、草稿回 `pending` 可重试、审计无假账。

> **状态**：仅方案，**未改任何代码**。等你批准后按 §4 施工。
> **依据**：`backend/app/api/v1/library/materials.py`（HEAD `b040b30d`）+ 2026-11-28 隔离副本实测。
> **配套证据**：`管理端四步链路全量实测_报告_v1.md`（D2 条目）、`试卷台账与题本解析缺口_报告_v1.md`。

---

## 1. 一句话问题

`require_full=true` 的语义是「缺一题就整批不写」，但实现是**先提交、后报错**：
答案已经落库、草稿已被标记 `applied`、审计日志已经记成"写入答案 N 题"，然后才 `400`。

## 2. 三个入口的现状对照（结论：只有管理端是后置）

| 入口 | 检查位置 | 时机 | 结论 |
|---|---|---|---|
| 学生/教师上传口 `POST /my/files` | `materials.py:5417-5422`（`答案/题干只覆盖 X/Y 题`） | 建资料/建卷**之前** | ✅ 正确 |
| 解析建卷确认 `POST /my/paper/parse/{job}/confirm` | `materials.py:6197-6216` | 任何写库**之前** | ✅ 正确（且同时挡空题干） |
| 管理端补答案 `POST /admin/answers/drafts/{id}/apply` | `materials.py:3368` 之后 `3377-3391` | **`db.commit()` 之后** | ❌ **就是这里** |
| 共用内核 `_apply_answers_to_paper(require_full=True)` | `materials.py:6508-6514` | 循环改答案**之后**、`paper.exam_open=1` 之前 | ⚠️ 同函数内后置，但**它不 commit**，靠调用方控制 |

## 3. 精确根因（`admin_apply_answer_draft`，3349→3392）

当前语句顺序：

```
3349  result = answer_ingest.apply_draft(...)      # ① 写 answer / answer_analysis
3353  _audit(db, ..., "answer_apply", "写入答案 N 题")  # ② 审计先记成功
3361  db.flush()                                    # ③
3362-3367  missing = count(没答案的题)               # ④ 数缺口
3368  db.commit()                                   # ⑤ ★ 落库
3369-3391  if missing and require_full: raise 400    # ⑥ ★ 报错在落库之后
```

- ⑤ 之后的 ⑥ 无论怎么抛，① 的答案、② 的审计都已持久化；
- 草稿状态被 `apply_draft` 置为 `applied`（同样已被 ⑤ 提交），**再也不能重试**；
- 报错文案只说"不能开考"，不说"已经写进去了"——与《本周新增功能验收手册》§4.3/§5.1 的「整批拒写」直接冲突。

**实测后果（7 套，均可复核）**：`paper 5` 99/100、`13` 62/72、`24` 80/90、`25` 80/90、`28` 99/100、`36` 66/70、`39` 99/100 题答案已入库；
草稿全部 `status=applied`；`sys_operation_log` 里有对应的 `写入答案 99 题`（log_id 3546）、`写入答案 66 题`（3529）等**假成功记录**。

## 4. 修复预演（三处移动，单函数，约 15 行）

**核心：把"数缺口 + require_full 判定"整体前移到 `db.commit()` 之前、`_audit` 之前。**

```diff
  3349  result = answer_ingest.apply_draft(db, draft, overwrite=bool(body.get("overwrite")))
+       db.flush()                       # 让 apply_draft 的改动在当前事务内可见
+       missing = <同 3362-3367 的查询>   # 移到 commit 之前
+       if body.get("require_full") and missing:
+           _head = <同 3378-3388 的缺号查询>
+           db.rollback()                # ★ 撤回答案写入 + 草稿状态 + 审计
+           raise HTTPException(400, f"这套卷还有 {missing} 题没答案（第 {_head} 题…），"
+                                    "**未写入**，请补一份完整答案或逐题录入")
  3353  _audit(db, ..., "answer_apply", ...)   # 只有真写入才走审计
- 3361  db.flush()
- 3362-3367  missing = ...
  3368  db.commit()
- 3369-3391  if missing and require_full: raise 400
+       if missing:                      # 非 require_full 分支：保持原语义（写入并回报缺口）
+           result["missing"] = int(missing); result["note"] = ...
```

要点：

1. **只在 `require_full` 命中时 `db.rollback()`**；`require_full=false`（默认）行为**完全不变**——前端"补了一批但还缺几题"的提示不受影响。
2. `db.flush()` 必须在数缺口之前（该 Session 是 `autoflush=False`，3361 的原注释已说明）。
3. 文案要改成「**未写入**」——这是用户能感知的唯一区别。
4. `draft.status` 因 rollback 回到 `pending`，**草稿可重试**（现在被吃掉是更严重的隐性损失）。

## 5. 影响面与回归清单

| 对象 | 影响 | 怎么验 |
|---|---|---|
| 管理端「补答案」弹窗 | `require_full` 命中时不再写入；提示更强 | `verify_admin_answer_flow` |
| 学生/教师两条链路 | **无影响**（`require_full=False`，走原路径） | `verify_judge_options_and_coverage` |
| 46 套实测脚本 | 7 套从「BLOCKED 但已写」变成「BLOCKED 且 0 写入」 | `_run/diag_admin_clean.py` 重跑 |
| 审计日志 | 不再记假成功 | 查 `sys_operation_log` 中 `写入答案` 条数应减少 7 条 |
| 门禁 | L0–L7 不涉及该时序 | `gate_all.py`（10 层静态） |

**验收标准（可量化）**：重跑 46 套后 —— 7 套的 `question_bank.answer` 有答案数应**等于上传前**（即 0 新增），
草稿状态应为 `pending` 而非 `applied`，且 `sys_operation_log` 不再新增这 7 条 `写入答案`。

## 6. 为什么不选方案 B（只改文档/取消 require_full）

- 取消 `require_full`：等于承认"缺题也能写"，与用户 2026-11-28 的口径「缺 1 题不允许建可考卷」冲突；
- 只改文档：代码仍会在被拒时写库 + 吃掉草稿，**下次照样误判为"已补好"**，而且审计继续记假账。

## 7. 风险与回滚

- 改动集中在 `admin_apply_answer_draft` 一个函数，**不动 `_apply_answers_to_paper` 内核**，也不动上传口/confirm；
- 回滚 = 把三段移回原位（无迁移、无 schema 变更、无数据修复）；
- 唯一副作用：`require_full` 命中时草稿保持 `pending`，管理端会多看到一条"待确认"草稿——这是**期望行为**。

## 8. 施工顺序（批准后）

1. 改 `admin_apply_answer_draft`（§4）；
2. `python -m pytest backend/tests -k "answer or draft"`（先跑窄集）；
3. 起 8002 副本实例，重跑 `diag_admin_clean.py`，核对 §5 的三个量化指标；
4. 需要时把结论追加进《管理端四步链路全量实测_报告_v1.md》的 D2 条目，标注"已修复并复测"。
