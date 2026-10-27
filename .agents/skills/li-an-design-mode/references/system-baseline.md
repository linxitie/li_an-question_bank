# 系统基线（实测）与工具地图

> 测量时间：2026-10-27（Asia/Shanghai）。所有数字均由本机命令得出，可用 §6 复测。
> 原则：**先测量再陈述**；与 `AGENTS.md` 冲突时，以本节实测 + 复测命令为准，并回写 AGENTS。

## 1. 关键计数

| 项 | 实测 | 命令/来源 |
|---|---|---|
| VTJ 页面 | 75（PC 61 / 平板 7 / 手机 7） | `.vtj/vue/*.vue` 计数 |
| 路由中 `$vtj/vue/` 引用 | 49 | `src/router/index.ts` 计数 |
| 已登记端点 | 343 | `backend/data/refactor_baseline/api_surface.json` 求和 |
| 端点前缀 | 35 个（`/api/...` 与 `/ws`） | 同上，去重 `prefix` |
| `include_router` | 39 | `backend/app/main.py` |
| 模型类 | 72 | `backend/app/models/models.py` |
| models.py 行数 | 1965 | 行计数 |
| `api/v1` 模块文件 | 50（按域分目录） | `backend/app/api/v1/**/*.py` |
| 服务文件 | 43 | `backend/app/services/*.py` |
| 测试文件 | 41 | `backend/tests/test_*.py` |
| 门禁 | L0/L1-G/L1/L1-H/L2/L3/L4/L5/L6 + `check_secrets`/`check_module_boundary` | `backend/scripts/gates/` |
| Skill 目录 / lock | 39（含本模式）/ 38 | `.agents/skills/`、`skills-lock.json` |
| CI 工作流 | 1 个（VTJ 版本一致性） | `.github/workflows/` |
| SQLite 主库 | 8.5 MB（含 5.3 MB WAL） | `backend/data/question_bank.db` |
| 题库语料 | 497.3 MB / 517 文件 | `题库/` |
| 前端静态图 | 46.1 MB / 748 文件 | `backend/app/static/` |
| Python / Git | 3.14.0 / 2.45.1 | `python --version`、`git --version` |

## 2. 与 AGENTS.md 的漂移（必须修正认知）

| 项 | AGENTS 记 | 实测 | 影响 |
|---|---|---|---|
| 路由 `$vtj/vue` 引用 | 92 处 | 49 处 | 红线依据需复核，不能拿 92 当验收数 |
| `include_router` | 38 | 39 | 端点数说法偏差 |
| 模型/行数 | 71 / 1668 | 72 / 1965 | 拆分基线需更新 |
| API 路径 | `/api/v1/...` | 实际 `/api/...`（35 前缀） | **R11 的路径写法失真**，冻结面以 `api_surface.json` 为准 |
| 门禁入口 | `backend/scripts/gate_all.py` | `backend/scripts/gates/gate_all.py` | 命令照抄会 404 |
| DB 体积 | 292 MB | 8.5 MB | 当前 checkout 可能是精简副本，不能按生产体量估算 |
| 静态图 | 4.3 GB | 46.1 MB | 同上 |
| 题库语料 | 662 MB | 497.3 MB | 同上 |
| 备份 | `backend/data/*.bak*` 41 份 | 当前无 `.bak*` | **待用户确认**是否在别处/已清理 |
| `li-an-workflow` 等 skill | 文档引用 `.opencode/skills/...` | 该目录不存在 | 本模式用角色卡+门禁替代 |

> 结论：文档数字与当前工作区存在系统性偏差，**任何“按文档估算”的结论都可能错一个数量级**。模块设计包 §3 必须写测量日期与命令。

## 3. MCP / Skills / Workflow 盘点

### 3.1 MCP
- 唯一在册 MCP：`vtj`（`.mcp.json`）→ `vtj-mcp-server/vtj-mcp-server.js`，stdio JSON-RPC。
- 能力：19 工具 / 3 资源；核心为页面读写、模板/脚本/样式分区写、DSL 同步（`dryRun`）、一致性检查、路由、物料目录。
- 护栏：`raw: true` 页调 `vtj_sync_vue_to_dsl` 返回 `RAW_PAGE_PROTECTED`；写脚本支持 `dryRun`。
- 缺口：无 `backend-mcp-server`、无 `test-mcp-server`；不要假装存在。后端/测试用 pytest + gates 替代，确有需要再立项（W3）。

### 3.2 Skills
- 38 个来自 `mattpocock/skills` 的通用工程技能（`skills-lock.json` 记录来源与哈希），外加本模式 `li-an-design-mode`，共 39 个目录。
- 与本题库强相关的：`codebase-design`、`domain-modeling`、`tdd`、`diagnose`、`review`、`write-a-skill`。
- 缺失：方案中提到的 `li-an-workflow`、`completion-verifier`、`scope-guard`、`context-minimal-loader`、`plan-control` 在本仓库**不存在**。本模式用以下映射替代：

| 方案中的机制 | 本模式落地物 |
|---|---|
| `context-minimal-loader` | 上下文清单（context-and-token.md §3） |
| `spill/attachment` | 大资产只读元数据（T6） |
| `completion-verifier` | 证据门禁（铁律 3 + DoD） |
| `scope-guard` | 任务卡“非目标” + 越界即停（O 类浪费） |
| `li-an-workflow` 五步法 | SKILL.md 启动 1–9 步 |

### 3.3 Workflow / 门禁
- CI 仅 `.github/workflows/vtj-version-check.yml`（VTJ 版本一致性），**不跑 pytest、不跑门禁**。
- 本地门禁：`backend/scripts/gates/gate_all.py`（L0→L1-G→L3→L1→L1-H→L2→L4→L5→L6；`--quick` 只跑 L0/L1-G/L1/L1-H；`--layer` 单层）。
- 前端校验：`npm run typecheck`、`npm run test:unit`、`npm run verify:health`、`npm run test:vite-resilience`。
- 预提交：根目录有 `.pre-commit-config.yaml`（需确认是否已 `pre-commit install`）。

## 4. 架构强项（应复用，不重造）

1. **冻结基线资产**：`api_surface.json`(343)、`model_map.json`、`coupling.json`、`table_usage.json`、`db_tables.json`；API 建模师先查这里。
2. **域化路由**：`api/v1/{catalog,community,content,growth,platform,...}` 已按域分目录，50 个模块文件；新端点应进对应域。
3. **core 契约层**：`core/{contracts,events,module_registry,db_router,middleware,security}.py` 已存在，跨域通信优先走事件/契约，不直接 import 他域。
4. **VTJ MCP**：页面读写有分区与 dryRun 护栏，前端建模师必须走它而不是文本编辑器硬改。
5. **测试可用**：`backend/tests/conftest.py` 用内存 SQLite + TestClient，可在不碰生产库的情况下跑接口。

## 5. 风险登记（设计前必看）

| 编号 | 风险 | 证据 | 处置 |
|---|---|---|---|
| R-SEC-1 | `backend/.env` 的 `JWT_SECRET_KEY` 待轮换（可伪造管理员） | AGENTS §5 | 用户轮换；AI 不经手值；涉及鉴权的模块先确认 |
| R-SEC-2 | 历史 DeepSeek 密钥曾泄露（已吊销） | AGENTS §5 | 不引用旧文档中的密钥 |
| R-DRIFT-1 | 文档数字与代码漂移（见 §2） | 本次实测 | 设计包 §3 写测量日期；W0 回写 AGENTS |
| R-DRIFT-2 | 备份 `.bak*` 不在当前工作区 | §2 | **待用户确认**，确认前不做任何清理/覆盖 |
| R-ASSET-1 | 题库/静态图体积大（497MB/46MB） | §1 | 只读元数据；禁止入上下文 |
| R-ORDER-1 | P3B 十域搬迁未完成前启动导入改造会撞文件 | AGENTS §6 | 新模块设计前确认 P3B 状态 |
| R-CI-1 | CI 不跑测试/门禁，坏代码可合入 | §3.3 | 本地门禁为唯一闸门，必须贴输出 |
| R-GIT-1 | 分支拓扑与 Git 引用冲突 | branch-and-delivery.md §2 | 父分支放远端，本地只留子分支 |

## 6. 复测命令

```powershell
# 一键复测（本模式自带，输出 JSON）
python .agents/skills/li-an-design-mode/scripts/measure_baseline.py

# 手工核对关键项
(Get-ChildItem .vtj/vue -Filter *.vue).Count
(Select-String -Path src/router/index.ts -Pattern '\$vtj/vue/' -AllMatches).Matches.Count
(Get-ChildItem backend/app/api/v1 -Recurse -File -Filter *.py).Count
(Select-String -Path backend/app/main.py -Pattern 'include_router' -AllMatches).Matches.Count
(Get-ChildItem backend/app/services -File -Filter *.py).Count
(Get-ChildItem backend/tests -Filter 'test_*.py' -Recurse).Count
```

> 复测后若与本节不一致：更新本节 + `measure_baseline.py` 的输出快照，并在提交信息注明“基线更新”。
