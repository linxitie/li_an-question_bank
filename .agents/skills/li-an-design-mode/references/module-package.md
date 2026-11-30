# 模块设计包（Module Design Package）

> 任何 M/L 级模块设计必须先出设计包，再写代码。S 级可只填 §0/§1/§13。
> 起稿用 `assets/module-package-template.md`；提交前跑 `scripts/check_design_package.py`。

## §0 任务卡（front-matter）

```yaml
---
module: 题目导入
branch: feat/question-import/fix-composite-image
owner: ARCH
roles: [ARCH, BE, API, QA]
budget_tokens: 60000
acceptance: cd backend && python -m pytest tests/test_question_import.py -q
measured_at: 2026-10-27
---
```

校验器要求：`module/branch/roles/budget_tokens/acceptance` 五项齐全；`branch` 形如 `feat/<模块>/<子任务>`（占位符允许但告警）。

## 14 节结构与责任角色

| 节 | 写什么 | 责任角色 | 通过信号 |
|---|---|---|---|
| 1 目标与度量 | 用户问题、成功指标、不做什么 | PM | 指标可量化 |
| 2 范围与非目标 | 涉及/不涉及的模块、文件、端点 | PM | 有“非目标”清单 |
| 3 现状实测 | 路径:行号、数量、数据现状、测量日期 | ARCH | 每条事实有出处 |
| 4 角色与分支 | 主/协角色、分支名、合并顺序 | PM | 分支符合拓扑 |
| 5 数据模型 | 表/字段/索引/迁移/备份/回滚 | BE | 迁移与回滚成对 |
| 6 API 契约 | method/path/req/resp/错误码/鉴权 | API | 与基线 diff 仅新增 |
| 7 前端契约 | 页面、状态、设备矩阵、VTJ 约束 | FE | 三端路径明确 |
| 8 事件与数据流 | 三端一致性、WS/事件、缓存失效 | ARCH | 有失败兜底 |
| 9 安全设计 | 威胁模型、授权矩阵、校验、密钥 | SEC | 高危 0 |
| 10 测试计划 | 单测/集成/门禁/E2E、夹具、黄金样本 | QA | 每条有命令 |
| 11 可观测与运维 | 日志、指标、健康检查、回滚手册 | BE | 可定位、可回滚 |
| 12 风险与回滚 | 风险登记、开关、数据回滚 | PM | 每风险有触发条件 |
| 13 交付与验收 | DoD、证据命令、签署角色 | QA | 证据三件套 |
| 14 Token 预算与账本 | 级别、清单、预算、实际、有效率 | PM | 账本可核对 |

## 四张契约（contract-first）

代码之前先定四张契约；任何一张缺失，禁止进入实现。

### 6.1 数据契约
- 表名、字段、类型、可空、默认值、索引、唯一约束。
- 迁移方式（新增表/加列/回填）与**回滚 SQL**。
- 备份方式：必须 `sqlite3.backup()`，禁止 `shutil.copy2`。

### 6.2 API 契约
- `method + path + 鉴权 + 请求字段 + 响应外壳 + 错误码 + 分页`。
- 与 `backend/data/refactor_baseline/api_surface.json` 比对：只允许新增；既有路径/方法/响应外壳零变更。
- 注意：基线实际前缀是 `/api/...` 与 `/ws`（35 个前缀），**不是** `/api/v1/...`；以基线文件为准。

### 6.3 前端契约
- 路由、页面 id、角色/设备矩阵（PC/平板/手机）、状态来源、loading/empty/error 三态。
- VTJ 约束：只改 `<script>`；`raw: true` 页不同步 DSL；不新建平板重复页。

### 6.4 事件契约
- 事件名、payload、触发方、消费方、幂等键、失败重试/兜底。
- 三端一致性：谁写、谁读、缓存何时失效。

## DoD（完成定义）

- [ ] §0 任务卡齐全，分支正确，预算已登记。
- [ ] §3 每条现状有 `path:line` 或命令输出。
- [ ] 四张契约齐全，API diff 仅新增/零变更。
- [ ] 迁移与回滚成对；备份用 `sqlite3.backup()`。
- [ ] 相关 pytest 全绿；`gate_all.py --quick` 通过；涉及前端时 `npm run typecheck` 通过。
- [ ] 安全：密钥扫描 PASS；三角色越权矩阵覆盖；高危 0。
- [ ] 前端三端关键路径核对（或明确“不涉及”）。
- [ ] 证据三件套：命令 + 输出 + 退出码。
- [ ] 文档归档到 `docs/plans/` + `solve_problems_files/`，索引已更新。
- [ ] Token 账本已填，有效率 ≥95%。

## 评审门（按顺序，不得跳）

1. **ARCH**：边界/依赖/四张契约 → 签署或退回。
2. **API**：冻结面 diff → 仅新增才放行。
3. **SEC**：威胁模型/授权/密钥 → 高危一票否决。
4. **QA**：证据三件套 → 缺一不放行。
5. **LEAD**：合并令（目标分支 = 模块父分支，不是 main）。

## 反模式

- 先写代码后补设计包（契约必然失真）。
- 契约写“参考现有实现”（等于没写）。
- 只写正常路径，不写错误/空/越权路径。
- 迁移没有回滚，或回滚靠“重装”。
- 验收写“功能正常”（不可执行）。
