---
name: li-an-design-mode
description: 砺安题库模块设计模式：按角色卡分派架构/项目/前端/后端/接口/安全/测试职责，用任务卡、上下文清单、Token 账本与门禁证据约束从设计到交付的全过程。Use when designing, changing, reviewing, or testing any 砺安题库 module, choosing an agent role (architect/PM/frontend/backend/API/security/QA), planning token-efficient execution, or preparing branch/commit/merge work for this repo.
---

# 砺安题库设计模式

## 何时启用
- 本仓库任何模块的功能设计、改造、修复、评审、测试、导入优化。
- 用户提到角色（架构师/项目管理/前端建模/后端建模/接口建模/安全/测试）、分支、门禁、Token 节省。
- 不适用：与 `li_an-question_bank` 无关的通用问答；纯文件浏览。

## 启动（按顺序，不得跳步）
1. **红线**：确认已读 `AGENTS.md` R1-R12；未读则先读该文件。
2. **定级**：S/M/L（见 `references/context-and-token.md` §2）。
3. **选角色**：主角色 1 个 + 协作角色 ≤2（见 `references/roles.md`）。
4. **任务卡**：按 `references/module-package.md` §0 填卡，请用户确认后再动工。
5. **上下文清单**：列出待读 `path:lines` 与用途；S 级 ≤3 个文件。
6. **角色锁**：回复首行声明 `[ROLE: BE]`；一个回合只做一个角色。
7. **CTC**：按下方 11 问逐条作答（每问 ≤1 行），答完再写代码/方案。
8. **实现/验证**：一个逻辑变更一个提交；每次提交前跑门禁。
9. **归档**：方案落 `docs/plans/`，同步 `solve_problems_files/` 与索引。

## 三条铁律
| # | 铁律 | 违反后果 |
|---|---|---|
| 1 | **角色锁**：一个回合只有一个角色；跨角色必须用交接卡 | 上下文污染、越权改动 |
| 2 | **上下文清单**：每次读取先声明路径+行段+用途；禁止整树/整文件回显 | Token 爆炸、幻觉 |
| 3 | **证据门禁**：没跑命令不得说“完成/通过” | 虚假完成、返工 |

## CTC（代码前置思考链，11 问）
1. 为什么这样写？收益是什么？
2. 有无 SQL 注入 / XSS / 越权？
3. 后期运维是否方便（日志、回滚、配置）？
4. 文件位置是否符合分层（api/service/model/core）？
5. 前端能否正常显示（状态、响应式、三端）？
6. 后端字段是否完善？是否需迁移？
7. 路由是否已在 `main.py` 注册？
8. 前端调用是否闭环（请求→状态→渲染→错误）？
9. VTJ 语法是否符合 0.16.35 规范？
10. 是否与既有算法/识别机制冲突（禁止重复造轮子）？
11. 是否已有开源实现可复用/可借鉴？

## Token 纪律（摘要，全文见 references/context-and-token.md）
- 一次读取：同一 `path:lines` 不重复读；引用用行号。
- 三文件上限：S 级任务 ≤3 个文件；超了先拆任务。
- 不整树：禁止全目录递归读取；用 glob/grep 定位。
- 不整文回显：交付用 diff/片段，不复述已读内容。
- 输出预算：方案 ≤120 行；结论 ≤3 条要点 + 证据路径。
- 失败即停：门禁红先修，不带病提交。

## 分支纪律（摘要）
- 只在 `feat/<模块>/<子任务>` 提交；禁止向 `main` 发起 PR。
- 暂存用显式路径：`git add -- <path>`；禁止 `git add -A`。
- 合并顺序：子 → 模块域 → main，不跳层。
- 详见 `references/branch-and-delivery.md`。

## 校验命令
```powershell
# 设计包结构体检（本模式自带）
python .agents/skills/li-an-design-mode/scripts/check_design_package.py docs/plans/<设计包>.md

# 基线复测（页面/端点/模型/门禁/资产数量）
python .agents/skills/li-an-design-mode/scripts/measure_baseline.py

# 后端门禁快检（必须在 backend 目录执行）
cd backend
python scripts/gates/gate_all.py --quick
```

## 参考文件（按需加载，一次只读一个）
| 文件 | 何时读 |
|---|---|
| `references/roles.md` | 选角色、写交接卡、判定完成 |
| `references/context-and-token.md` | 定预算、记账、判断是否拆任务 |
| `references/module-package.md` | 写模块设计包、DoD、评审 |
| `references/branch-and-delivery.md` | 开分支、提交、合并、冲突 |
| `references/system-baseline.md` | 需要系统现状数字/工具清单 |
| `assets/module-package-template.md` | 新模块设计包起稿 |
