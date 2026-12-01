# AI 自动化网络安全保障 · 自生长威胁知识库 搭建方案 v1

> 归属：`docs/design/系统网络安全AI自动化保护屏障设计方案_v4.0.md` §6 的落地细化篇
> 目标库：`D:\Obsidian仓库\AI自动化网络安全保障`（同一 Obsidian vault 下的第 8 个子库，已建目录、当前为空）
> 本文是**方案**，不是实施记录。审核通过后再按 §12 的 S0–S6 动手建库。
> 决策依据：用户 2026-11-12 拍板 Q1 按需加载 / Q2 云端禁止 / Q3 **知识库纳入 Git** / Q4 接受 / Q5 仅副本 / Q6 站内 / Q7 不采用重平台。

---

## 0. 一句话

用一个**纯 Markdown + frontmatter** 的 Obsidian 子库，把「谁在攻击我们（actor）→ 用什么手法（ttp）→ 发生过什么（incident）→ 怎么发现（detection）→ 打了哪个资产（asset）」串成可被后端程序读写的闭环；知识库与屏障服务双向通信，**机器只写事实区、人只写判断区**，冲突不可能发生。

---

## 1. 定位与边界

### 1.1 它是什么

| 维度 | 说明 |
|---|---|
| 记忆体 | 屏障每次告警/复盘的**结论载体**。AI 不重复解释同一类攻击，而是查这张卡 |
| 训练集 | 金标准集的来源：每条 detection 卡都带正/反例，可直接喂 §3.7 的 50 例评测 |
| 审计物 | 谁在什么时候改了哪条检测规则、依据是什么、谁批的 |
| 汇报物 | 覆盖矩阵 / 知识债务 / MTTD 趋势，可直接贴给领导 |

### 1.2 它不是什么（防膨胀）

- ❌ **不是攻击工具库**：不存 exploit 代码、不存可一键复现的攻击脚本、不存目标清单。存的是"行为特征 + 检测思路"。
- ❌ **不是 SIEM**：不做实时日志存储（那是 `sec_finding` 表 + `data/security/` 的事）。本库只存**聚合后的结论**。
- ❌ **不是情报平台**：不部署 OpenCTI/MISP（Q7 已定）。外部情报以**离线快照卡**形式落盘，一个源一张卡。
- ❌ **不是给人看的博客**：每张卡必须有 `status`、`confidence`、`evidence`，缺一不成立。

### 1.3 合规红线（写进库内铁律）

1. **TLP 标记强制**：`tlp: white | green | amber | red`，`red` 的卡**不得入 Git**（见 §9）。
2. **不写真实身份**：攻击者只写 `actor_id` + 行为画像，不写姓名/手机号/身份证；我方资产写组件名与路径，不写公网 IP 与域名。
3. **证据可追溯**：每条结论必须挂 `evidence`（finding id 或 文件 sha256），无证据的判断只能进「收件箱/待归类」。
4. **不复现攻击**：卡内禁止出现可直接执行的攻击命令；需要说明手法时写"行为链"而非"命令"。
5. **人工区不可被机器覆盖**：`<!-- human:begin -->` 与 `<!-- human:end -->` 之间，程序只读不写。

---

## 2. 为什么不能照抄「AI 舆情审核知识库」

舆情库（66 个文件，已上线）与本库**同源不同体**，可复用骨架、不可复用内容模型：

| 维度 | 舆情库 | 本库 | 处理 |
|---|---|---|---|
| 卡片主键 | 政策条款 P-01-001 | 五类实体 ACT/TTP/INC/DET/AST | 新建 ID 规则（§4.3） |
| 时间性 | 政策相对稳定 | 威胁**半衰期 90 天** | 新增 `half_life` 与 `review_due` 自动计算 |
| 证据 | 原文片段 | 文件 sha256 + finding id | 新增 `evidence[]` 结构化数组 |
| 分级 | 严重度 1–5 | 严重度 + **TLP** | 两维并存 |
| 可执行性 | policy_dsl | detection 规则片段（semgrep/YARA/nginx） | 规则必须能跑，跑不通的卡 `status: draft` |
| 外部依赖 | 无 | 情报源快照、CVE/KEV | 新增 `07-情报源与快照` |
| 演练 | 无 | **只打孪生副本**（Q5） | 新增 `08-演练与复盘`，且强制写"副本路径" |

**可直接复用的既有代码**（不要重写）：

| 能力 | 现成实现 | 复用方式 |
|---|---|---|
| 安全写盘（防越界/防覆盖/原子替换） | `backend/app/services/content_guard/obsidian.py` 的 `_safe_path` / `_safe_name` / `_write_if_changed` / `_write_once` | 抽成 `kb/vault_fs.py`，逻辑照搬 |
| 清单与漂移检测 | 同文件 `_load_manifest` / `_digest`（sha256） | `99-系统/导出清单.json` 同款 |
| 收件箱回写解析 | `backend/app/services/obsidian_sync.py` 的 `parse_note` / `_checkbox_action` / `sync_review_inbox` | 改成读 `90-收件箱/提案/` |
| 定时任务挂载 | `backend/app/services/scheduler.py:85`（10 个 job 的注册处） | 追加 2 个 job |

> 结论：**接口层不是从零写**，是把已验证的 content_guard 范式换一套卡片契约。

---

## 3. 目录拓扑（12 个一级区，约 58 个文件）

```
D:\Obsidian仓库\AI自动化网络安全保障\
├── 首页.md                          ← 驾驶舱（Dataview 汇总，人看）
├── 变更日志.md                       ← 每次结构变更一行
├── 00-入口\
│   ├── 使用手册.md                   ← 三类读者：人 / 屏障程序 / AI 助手
│   ├── 库内铁律.md                   ← §1.3 五条 + 写入禁区
│   ├── 术语表.md                     ← actor/ttp/incident/detection/asset/TLP/confidence
│   └── 目录与资源地图.md             ← 目录职责 + 命名规则 + ID 规则
├── 01-契约与模板\
│   ├── 契约\
│   │   ├── frontmatter契约.md        ← 字段表（§4）
│   │   ├── 标签体系.md               ← 前缀白名单（§7）
│   │   ├── ID与命名规则.md
│   │   └── 分区协议.md               ← system/human 标记的读写权限
│   └── 模板\
│       ├── 威胁主体卡模板.md          ← actor
│       ├── 技战术卡模板.md            ← ttp
│       ├── 事件卡模板.md              ← incident
│       ├── 检测规则卡模板.md          ← detection
│       ├── 资产卡模板.md              ← asset
│       └── 情报源快照模板.md          ← source
├── 02-资产与攻击面\
│   ├── 资产台账.md                    ← 本系统 9 类资产（表）
│   ├── 攻击面清单.md                  ← 对外暴露的入口（端口/路由/上传/登录）
│   └── 资产\                          ← AST-001 … AST-009（每资产一卡）
├── 03-威胁主体\
│   ├── 威胁主体索引.md
│   └── ACT-2026-001…（按需生长，首年目标 ≥ 6 张）
├── 04-技战术\
│   ├── 技战术索引.md                  ← 按 ATT&CK 战术分组的导航
│   └── TTP-2026-001…（首年目标 ≥ 30 张，覆盖 8 个战术）
├── 05-事件库\
│   ├── 事件库索引.md
│   ├── 2026\
│   │   └── INC-20261112-001-…（真实告警升级后成卡）
│   └── _私有\                        ← 含敏感细节的事件卡（**不入 Git**，§9）
├── 06-检测规则\
│   ├── 检测规则索引.md                ← 规则 → 覆盖的 TTP 矩阵
│   ├── 静态\DET-2026-001…（semgrep/bandit 规则）
│   ├── 运行时\DET-2026-0xx…（nginx/中间件/限流）
│   └── 数据\DET-2026-0xx…（SQL/越权/YARA）
├── 07-情报源与快照\
│   ├── 情报源索引.md
│   ├── SRV-2026-001-cisa-kev.md      ← 每源一卡：URL/许可/更新频率/离线快照路径
│   └── 快照\YYYYMMDD\               ← 离线 JSON/CSV（体积大者不入 Git）
├── 08-演练与复盘\
│   ├── 演练台账.md                    ← 每次演练：范围/副本路径/结论（强制"仅副本"）
│   └── DRL-2026-001…（复盘报告）
├── 09-度量与治理\
│   ├── 知识健康度自检.md              ← 六项指标 + 检查命令
│   ├── 覆盖矩阵.md                    ← 资产 × TTP 热力表
│   ├── 知识债务报告.md                ← 机器每周生成
│   └── 度量口径.md
├── 90-收件箱\
│   ├── 提案\                          ← 屏障产出的"规则草稿/新卡提案"，人批
│   ├── 待归类\                        ← 无证据/无归属的碎片
│   └── 待复核\                        ← 过期（review_due 已到）的卡被移入
└── 99-归档\
    └── _说明.md                       ← 退役卡不删除，移入并按年分目录
```

**文件数与工作量**

| 区块 | 文件数 | 首建工作量 |
|---|---|---|
| 00-入口 | 4 | 0.5 人日 |
| 01-契约与模板 | 10 | 1 人日（模板要能直接用） |
| 02-资产 | 11 | 1 人日（9 张资产卡要实测字段） |
| 03/04/05/06/07/08 | 约 20 张种子卡 | 2 人日（详见 §12 S3） |
| 09-度量 | 4 | 0.5 人日 |
| 90/99 | 4 | 0.2 人日 |
| **合计** | **约 58** | **约 5.2 人日**（单人） |

> 种子卡不是凑数：03/04/06 必须覆盖"本系统真实存在的风险"，否则库一上线就是空的。

---

## 4. frontmatter 契约 v1

### 4.1 必填（8 个，缺一不参与编译）

| 字段 | 类型 | 取值 | 说明 |
|---|---|---|---|
| `id` | string | `ACT-2026-001` / `TTP-2026-001` / `INC-20261112-001` / `DET-2026-001` / `AST-001` / `SRV-2026-001` / `DRL-2026-001` | 稳定 ID，**改名不改 ID** |
| `type` | enum | `actor` `ttp` `incident` `detection` `asset` `source` `drill` `index` `doc` `contract` `template` `dashboard` | 决定被哪个脚本处理 |
| `title` | string | 中文短名 | 展示用 |
| `status` | enum | `draft` `active` `deprecated` `archived` | 状态灯；`draft` 不参与告警匹配 |
| `version` | int | 从 1 递增 | 每次实质修改 +1 |
| `owner` | enum | `SEC` `BE` `ARCH` `QA` `DOC` | 责任角色（沿用 QBDM 九角色枚举） |
| `updated` | date | `YYYY-MM-DD` | 最后修改日 |
| `tags` | list | 2–5 个，按 §7 前缀 | 横向检索 |

### 4.2 安全专有（按 type 启用）

| 字段 | 类型 | 适用 | 说明 |
|---|---|---|---|
| `tlp` | enum | 除 index/doc | `white` `green` `amber` `red`；`red` 不入 Git |
| `severity` | 1–5 | actor/ttp/incident/detection | 1 提示 … 5 最高 |
| `confidence` | 0.0–1.0 | 全部实体卡 | **只能由证据数量与一致性算出**，AI 不得直接填 |
| `half_life` | int（天） | actor/ttp/detection | 默认 90；到期进 `90-收件箱/待复核/` |
| `review_due` | date | 同上 | `updated + half_life`，由脚本维护 |
| `evidence` | list[obj] | incident/ttp/detection | `{kind, ref, sha256}`；`kind ∈ finding|log|rule|screenshot|snapshot` |
| `attack` | list | ttp | ATT&CK 技术 ID，如 `T1566`、`T1190` |
| `asset_ref` | list | incident/ttp | 指向 `AST-xxx` |
| `actor_ref` / `ttp_ref` | list | 互相引用 | 双向双链 |
| `rule_format` | enum | detection | `semgrep` `bandit` `yara` `sigma` `nginx` `python` `sql` |
| `rule_status` | enum | detection | `draft`（未跑通）/ `shadow`（只观察）/ `enforced`（拦截）/ `disabled` |
| `fp_rate` | float | detection | 实测误报率（来自 `sec_ai_eval`），无实测写 `null` |
| `source_ref` | list | ttp/actor | 指向 `SRV-xxx` 情报源 |
| `copy_path` | string | drill | **必须**是副本路径（如 `data/security/twin/question_bank.db`），指向主库即校验失败 |

### 4.3 ID 与命名规则

```
ACT-<年>-<3位>        威胁主体     ACT-2026-001-组织化撞库团伙
TTP-<年>-<3位>-<ATT&CK> 技战术    TTP-2026-001-T1190-上传接口无类型校验
INC-<年月日>-<3位>    安全事件     INC-20261112-001-上传目录路径穿越
DET-<年>-<3位>        检测规则     DET-2026-007-nginx-上传目录禁执行
AST-<3位>             资产         AST-003-backend-api
SRV-<年>-<3位>        情报源       SRV-2026-001-cisa-kev
DRL-<年>-<3位>        演练         DRL-2026-001-越权只读演练
```

文件名 = `ID-中文短名.md`；**中文标题可改，ID 段不可改**；文件名不得含 `/ \ : * ? " < > |`。

### 4.4 分区协议（防冲突的核心）

每张实体卡正文固定三段：

```markdown
## 事实（系统生成，只读区）
<!-- system:begin -->
（屏障程序写入：观测计数、最近命中时间、规则版本、证据摘要）
<!-- system:end -->

## 判断（人工区）
<!-- human:begin -->
- [ ] 采纳为检测规则
- [ ] 标记误报
- [ ] 归档
<!-- human:end -->

## 处置与复盘（人工区）
<!-- human:begin -->
<!-- human:end -->
```

| 区 | 程序 | 人 | 冲突处理 |
|---|---|---|---|
| `system` | 可写（整块替换） | 只读 | 程序替换前先 `_digest` 比对，无变化不写 |
| `human` | **只读** | 可写 | 程序永不触碰；发现 human 区被改坏 → 告警不覆盖 |
| 正文自由区 | 不写 | 可写 | — |

> 这条是"人机同时编辑不打架"的唯一保障。**没有它，双向同步一定丢数据。**

---

## 5. 五类实体卡：字段与判定标准

### 5.1 actor（威胁主体）——"谁"

| 必答 | 内容 |
|---|---|
| 是谁 | 组织化黑产 / 自动化爬虫 / 内部威胁 / 脚本小子 / 供应链上游 / 未知 |
| 动机 | 数据倒卖 / 作弊器材售卖 / 泄题 / 破坏 / 炫技 / 误触 |
| 能力 | 是否有 0day、是否只打公开漏洞、是否自动化 |
| 惯用手法 | 双链到 `TTP-xxx`（≥2 条） |
| 已观测 | 双链到 `INC-xxx`（可为空，但空则 `status: draft`） |
| 不写 | 真实姓名、组织真实地址、社交账号 |

### 5.2 ttp（技战术）——"怎么打"

按 ATT&CK 11 个战术归组（本系统只需覆盖 8 个）：初始访问 / 执行 / 持久化 / 提权 / 防御规避 / 凭据访问 / 收集 / 影响。

每卡必须有：
1. **行为链**（3–6 步，写"做什么"不写"用什么命令"）；
2. **我方暴露点**（`asset_ref`）；
3. **检测思路**（双链 `DET-xxx`，无则 `status: draft`）；
4. **误报来源**（哪些正常业务会长得像它）。

### 5.3 incident（事件）——"发生过什么"

| 字段 | 要求 |
|---|---|
| 时间线 | 首次观测 / 最近观测 / 持续时长 |
| 影响 | 数据（是否外泄）/ 可用性 / 完整性，三选一为主 |
| 证据 | ≥1 条 `evidence`，含 sha256 |
| 处置 | 阻断 / 隔离 / 加固 / 忽略（必写理由） |
| 复盘 | 一句话根因 + 一条改进项 |

### 5.4 detection（检测规则）——"怎么发现"

**唯一要求：规则必须能跑。** 卡内 `rule_snippet` 字段贴可执行片段（semgrep YAML / nginx location / SQL 校验伪码），并写明：

| 字段 | 说明 |
|---|---|
| `rule_format` | 见 §4.2 |
| `rule_status` | `draft` 未跑通 → `shadow` 只记录 → `enforced` 拦截 |
| 正例 / 反例 | 各 ≥2 条，进金标准集 |
| `fp_rate` | 有实测填数，无实测 `null`（禁止编 0.02 这种数） |

> 状态机：`draft → shadow（≥2 周）→ enforced`；回退：`enforced → disabled` 必写原因卡。

### 5.5 asset（资产）——"打了哪"

9 类，全部来自 v4.0 §1.1 实测：

`AST-001` Web 前端（Vite 构建产物 / `.vtj`）· `AST-002` FastAPI 后端（555 路由）· `AST-003` SQLite 库（WAL，301 MB）· `AST-004` Nginx 反代（deploy/nginx.conf）· `AST-005` 静态题图（1.8 GB）· `AST-006` 上传通道（200 m 限制）· `AST-007` 认证与会话（JWT）· `AST-008` 本地模型服务（Ollama）· `AST-009` 调度与备份（APScheduler / backup.sh）

资产卡字段：`owner` / `exposure`（公网|内网|本机）/ `data_class`（PII|题库|日志|无）/ `criticality`（1–5）/ `ttp_ref`（已知可被哪些手法打）。

---

## 6. 模板全文（可直接落盘）

### 6.1 事件卡

```markdown
---
id: INC-YYYYMMDD-000
type: incident
title: 事件短名
status: draft
version: 1
owner: SEC
updated: <% tp.date.now("YYYY-MM-DD") %>
tags: [阶段/待复盘, 域/未分类]
tlp: amber
severity: 3
confidence: 0.5
half_life: 90
review_due: <% tp.date.now("YYYY-MM-DD", 90) %>
evidence: []
asset_ref: ["[[AST-000]]"]
actor_ref: []
ttp_ref: []
---

# 事件短名

## 事实（系统生成，只读区）
<!-- system:begin -->
- 首次观测：
- 最近观测：
- 命中规则：`[[DET-000]]`
- 观测计数：
- 证据：`data/security/findings/YYYYMMDD/`
<!-- system:end -->

## 判断（人工区）
<!-- human:begin -->
### 影响
- [ ] 数据外泄
- [ ] 可用性受损
- [ ] 完整性受损
- [ ] 仅探测，无实质影响

### 处置
- [ ] 阻断
- [ ] 隔离
- [ ] 加固
- [ ] 忽略（理由必填）：

### 根因（一句话）
> 

### 一条改进项
> 
<!-- human:end -->

## 处置与复盘（人工区）
<!-- human:begin -->
### 时间线
| 时间 | 动作 | 人 |
|---|---|---|

### 沉淀
- [ ] 新建 TTP 卡
- [ ] 补检测规则
- [ ] 进金标准集反例
<!-- human:end -->
```

### 6.2 技战术卡

```markdown
---
id: TTP-YYYY-000
type: ttp
title: 手法短名
status: draft
version: 1
owner: SEC
updated: <% tp.date.now("YYYY-MM-DD") %>
tags: [战术/初始访问, 域/未分类]
tlp: green
severity: 4
confidence: 0.6
half_life: 90
review_due: <% tp.date.now("YYYY-MM-DD", 90) %>
attack: [T0000]
asset_ref: []
actor_ref: []
detection_ref: []
evidence: []
---

# 手法短名

## 事实（系统生成，只读区）
<!-- system:begin -->
- 首次观测：
- 关联事件：
<!-- system:end -->

## 判断（人工区）
<!-- human:begin -->
### 行为链（写"做什么"，不写"用什么命令"）
1. 
2. 
3. 

### 我方暴露点
- `[[AST-000]]`：

### 检测思路
- `[[DET-000]]`：
- 未覆盖部分：

### 误报来源（哪些正常业务会长得像它）
- 
<!-- human:end -->
```

### 6.3 检测规则卡

```markdown
---
id: DET-YYYY-000
type: detection
title: 规则短名
status: draft
version: 1
owner: SEC
updated: <% tp.date.now("YYYY-MM-DD") %>
tags: [形态/规则, 战术/初始访问]
tlp: green
severity: 3
confidence: 0.5
half_life: 180
review_due: <% tp.date.now("YYYY-MM-DD", 180) %>
rule_format: semgrep
rule_status: draft
fp_rate: null
ttp_ref: []
evidence: []
---

# 规则短名

## 事实（系统生成，只读区）
<!-- system:begin -->
- 最近运行：
- 命中数：
- 误报数：
- 规则文件：
<!-- system:end -->

## 判断（人工区）
<!-- human:begin -->
### 规则片段（能跑才算数）
```yaml
rules:
  - id: 
    pattern: 
    message: 
    severity: WARNING
```

### 正例（≥2）
1. 
2. 

### 反例 / 易误报（≥2）
1. 
2. 

### 上线记录
- [ ] `shadow` 观察 2 周，误报率：
- [ ] `enforced` 生效日：
<!-- human:end -->
```

### 6.4 资产卡

```markdown
---
id: AST-000
type: asset
title: 资产短名
status: active
version: 1
owner: BE
updated: <% tp.date.now("YYYY-MM-DD") %>
tags: [资产/后端]
tlp: green
severity: 3
confidence: 1.0
exposure: 内网
data_class: PII
criticality: 4
ttp_ref: []
---

# 资产短名

## 事实（系统生成，只读区）
<!-- system:begin -->
- 代码位置：
- 数据位置：
- 对外暴露：
<!-- system:end -->

## 判断（人工区）
<!-- human:begin -->
### 已知攻击面
- 

### 已有防护
- 

### 缺口
- 
<!-- human:end -->
```

### 6.5 情报源快照卡

```markdown
---
id: SRV-YYYY-000
type: source
title: 源短名
status: active
version: 1
owner: SEC
updated: <% tp.date.now("YYYY-MM-DD") %>
tags: [情报/公开源]
tlp: green
confidence: 0.5
half_life: 30
review_due: <% tp.date.now("YYYY-MM-DD", 30) %>
source_url: 
license: 
update_freq: 每日
snapshot_dir: 07-情报源与快照/快照/YYYYMMDD/
---

# 源短名

## 事实（系统生成，只读区）
<!-- system:begin -->
- 最近快照：
- 条目数：
- sha256：
<!-- system:end -->

## 判断（人工区）
<!-- human:begin -->
### 可信度评估
- 是否一手：　是否付费：
- 已知偏差：

### 本系统适用性
- 能用上的字段：
- 用不上的原因：
<!-- human:end -->
```

---

## 7. 标签体系

**层级由目录承担，标签只做横向检索。** 每卡 2–5 个，禁止自造前缀。

| 前缀 | 用途 | 示例 |
|---|---|---|
| `战术/` | ATT&CK 战术（与 04-技战术 子目录一致） | `战术/初始访问`、`战术/凭据访问` |
| `资产/` | 资产类型（与 02 一致） | `资产/后端`、`资产/上传通道` |
| `形态/` | 证据或规则的形态 | `形态/规则`、`形态/日志`、`形态/配置` |
| `域/` | 威胁域（与 03 主体类型一致） | `域/黑产`、`域/内部威胁`、`域/供应链` |
| `阶段/` | 生命周期 | `阶段/待复盘`、`阶段/已验证`、`阶段/待退役` |
| `来源/` | 证据来源类型 | `来源/扫描器`、`来源/人工`、`来源/外部情报` |

规则（沿用舆情库、已验证有效）：
1. 新标签先加到本表，否则视为孤立标签（健康度检查会列出来）；
2. 不用同义词：固定"越权"，不用"提权/越权限"；
3. 域标签与所在目录不一致 = 错位，每周自检列出。

---

## 8. 双向接口契约（系统 ↔ 知识库）

### 8.1 数据流

```mermaid
graph LR
  A[扫描器/中间件<br/>semgrep·nginx·限流] -->|Finding| B[(sec_finding 表)]
  B -->|去重/聚合| C[屏障服务<br/>kb/service.py]
  C -->|① 写事实区| D[威胁库 .md]
  D -->|② 人写判断区| D
  C -->|③ 读判断区| E[规则生效/提案<br/>sec_rule 表]
  D -->|MCP obsidian_*| F[AI 助手/人]
  G[外部情报源] -->|离线快照| H[SRV 卡 + 快照目录]
  H --> C
```

### 8.2 三个闭环（缺一不可）

| 闭环 | 触发 | 写入方 | 读出方 | 判据 |
|---|---|---|---|---|
| **① 检测闭环** | 扫描器出新 Finding | 程序写 `06-检测规则`/`90-收件箱/提案` | 人勾选 | 提案被勾"采纳"→ 规则进 `shadow` |
| **② 事件闭环** | 告警升级为事件 | 程序建 `05-事件库` 卡 + 事实区 | 人写复盘 | 复盘必须有"一条改进项"，否则卡不闭合 |
| **③ 情报闭环** | 每日/每周拉快照 | 程序写 `07` 快照 + 更新 SRV 事实区 | 程序算覆盖矩阵 | 新 TTP 未覆盖 → 进 `90-收件箱/待归类` |

### 8.3 代码结构（新增，不改既有）

```text
backend/app/services/security/kb/
├── __init__.py
├── vault_fs.py      # 移植 content_guard 的 _safe_path/_write_if_changed/_digest
├── schema.py        # frontmatter 校验（必填/枚举/交叉引用/TLP）
├── cards.py         # upsert_actor/upsert_ttp/upsert_incident/upsert_detection/upsert_asset
├── blocks.py        # 只替换 system:begin/end 块，human 区永不触碰
├── sync.py          # 读 90-收件箱 勾选 → 更新 sec_rule / finding 状态
├── health.py        # 六项健康度 + 知识债务报告
├── matrix.py        # 资产 × TTP 覆盖矩阵
└── cli.py           # python -m app.cli kb <cmd>
```

### 8.4 接口清单（函数级）

| 函数 | 输入 | 输出 | 幂等 |
|---|---|---|---|
| `export_finding(finding_id)` | Finding ID | 新建/更新 incident 卡 | 是（按 dedup_key） |
| `propose_rule(detection_id)` | 检测卡 ID | 新建 `90-收件箱/提案/T-…` | 是（同 ID 同版本不重写） |
| `read_decisions()` | — | `[{card_id, action, decided_at}]` | 只读 |
| `apply_decisions()` | — | 更新 `sec_rule.status` | 是 |
| `sync_expiry()` | — | 过期卡移入 `待复核` | 是 |
| `health_report()` | — | Markdown + JSON | 只读 |
| `coverage_matrix()` | — | 资产×TTP 布尔矩阵 | 只读 |
| `snapshot_source(srv_id, raw)` | 源 ID + 原始数据 | `07/快照/YYYYMMDD/` | 按 sha256 |

### 8.5 CLI

```bash
python -m app.cli kb export        # Finding → 库
python -m app.cli kb decisions     # 读勾选并生效
python -m app.cli kb health        # 健康度 + 债务报告
python -m app.cli kb matrix        # 覆盖矩阵
python -m app.cli kb expiry        # 过期搬迁
python -m app.cli kb check         # 全库契约校验（CI 用）
```

### 8.6 冲突与失败

| 场景 | 处理 |
|---|---|
| 人改了 `system` 区 | 程序比对 `_digest`，不一致 → 写 `90-收件箱/待归类/冲突` 并告警，**不覆盖** |
| 人删了卡但 `sec_rule` 还引用 | `health` 报孤儿引用，规则标 `disabled` 待人工确认 |
| vault 不可访问（盘未挂/路径变） | 全库操作降级为"只记 DB"，日志告警；**绝不阻塞启动**（与 §5 启动优化呼应） |
| frontmatter 不合法 | 卡进 `待归类`，不参与编译，不删 |

### 8.7 调度（挂到既有 scheduler.py:85）

| job | 时间 | 说明 |
|---|---|---|
| `kb.export` | 每 30 分钟 | 新 Finding 落卡 |
| `kb.decisions` | 每小时 | 读人批结果并生效 |
| `kb.health` | 每周一 03:40 | 健康度 + 债务报告 |
| `kb.expiry` | 每日 04:20 | 过期卡搬迁 |

---

## 9. Git 策略（Q3：纳入）

### 9.1 入库什么

✅ 00/01/02/03/04/06/08/09 全部 Markdown、模板、索引、矩阵
✅ `05-事件库` 中 `tlp ≤ amber` 且不含真实 IP/账号/证据原文的卡
✅ `07-情报源与快照` 的 SRV 卡（快照数据本身默认不入库）

### 9.2 不入库什么

```gitignore
# 子库根：D:/Obsidian仓库/AI自动化网络安全保障
05-事件库/_私有/
07-情报源与快照/快照/
**/附件/
.obsidian/workspace*
.trash/
```

| 内容 | 理由 |
|---|---|
| `_私有/` 事件卡 | 含真实 IP、账号、证据原文 |
| 快照原始数据 | 体积大、可重下、含第三方版权 |
| 附件 | 截图可能带敏感信息 |
| `.obsidian/workspace*` | 本机窗口状态，无意义且冲突 |

### 9.3 提交纪律

1. **提交前 `gitleaks protect --staged`**（P0 工具之一，§4.3）——库里的卡可能夹带密钥片段。
2. 提交信息：`kb(<区>): <动作> <卡片ID>`，如 `kb(detection): enforce DET-2026-007`。
3. `tlp: red` 的卡**永远不入库**；已在库中被改成 `red` 的，`kb check` 直接 FAIL。
4. 与主仓关系：知识库在**独立 Git 仓库**（`D:\Obsidian仓库` 下），不回灌砺安题库仓库；主仓只存 `docs/knowledge-vault/` 的导出副本（与 content_guard 现状一致）。

> 注：`docs/knowledge-vault/` 是**主仓内的投影**，不是本库。两者关系见 §8.1——本库是源，主仓目录是可公开的脱敏导出。

---

## 10. MCP 使用规范（给 AI 助手/后续会话）

本会话可直接调用 `obsidian_*` 工具（已实测通：`obsidian_list` 能列出 66 个文件的舆情库）。使用纪律：

| 操作 | 工具 | 纪律 |
|---|---|---|
| 读结构 | `obsidian_list` | 先 list 再 read，禁止盲猜路径 |
| 读卡 | `obsidian_read` | 一次读一张，禁止批量读全库 |
| 建卡 | `obsidian_write` | 只建 `status: draft`；不写 `human` 区结论 |
| 改卡 | `obsidian_append` / `obsidian_set_property` | 优先改 frontmatter；正文改动用 append |
| 检索 | `obsidian_search` | 按 ID 或标签前缀搜 |
| 禁止 | — | 不动 `.obsidian/`；不 `obsidian_delete`（用 `obsidian_move` 到 `99-归档`） |

**给 AI 的三条硬约束**：
1. 不允许在 `human:begin/end` 内写内容；
2. 不允许创建无 `evidence` 的 `incident` 卡（可建 `status: draft` 并在标题标"待补证据"）；
3. 不允许把攻击步骤写进卡（行为链 ≤ 6 步，且不写可执行命令）。

---

## 11. 度量与治理

### 11.1 六项健康度（每周自检，机器生成）

| # | 指标 | 口径 | 门槛 |
|---|---|---|---|
| H1 | 契约合规率 | frontmatter 合法卡 / 总卡 | ≥ 98% |
| H2 | 孤儿率 | 无任何双链指向的卡 / 总卡 | ≤ 5% |
| H3 | 过期率 | `review_due` 已过的卡 / 总卡 | ≤ 10% |
| H4 | 覆盖率 | 有 ≥1 条 detection 的 TTP / 总 TTP | 首年 ≥ 60% |
| H5 | 证据完备率 | 有 `evidence` 的 incident / 总 incident | 100%（硬性） |
| H6 | 复用率 | 被 ≥2 张卡引用的 TTP / 总 TTP | ≥ 30%（说明知识在沉淀而非散记） |

### 11.2 知识债务报告（每周一 03:40）

```markdown
## 知识债务 YYYY-Www
- 过期未复核：N 张（列表）
- 无检测覆盖的 TTP：N 条（列表）
- 无证据的 incident：N 张（**必须清零**）
- 孤儿卡：N 张
- 规则 `draft` 超 30 天未跑通：N 条
- 建议本周动作：3 条以内
```

### 11.3 半衰期与退役

`actor/ttp` 90 天、`detection` 180 天、`source` 30 天。到期 → `90-收件箱/待复核/`；连续 2 个周期无人处理 → `status: archived` 并移入 `99-归档/YYYY/`（**不删除**，历史复盘还要查）。

---

## 12. 实施步骤（S0–S6，审核通过后执行）

| 步 | 内容 | 产出 | 验收 | 人日 |
|---|---|---|---|---|
| **S0** | 建 12 区骨架 + `首页.md` + `变更日志.md` | 目录树齐全 | `obsidian_list` 能列出全部一级区 | 0.5 |
| **S1** | 落 4 份契约（frontmatter/标签/ID/分区）+ 6 份模板 | 10 个文件 | `kb check` 对模板自检通过 | 1.0 |
| **S2** | 落 9 张资产卡 + 攻击面清单（字段来自 v4.0 §1.1 实测） | 11 个文件 | 每卡 `exposure/data_class/criticality` 齐全 | 1.0 |
| **S3** | 落种子卡：6 actor + 12 ttp + 6 detection（对应 v4.0 §4 的 7 件 P0 覆盖） | 24 张 | 每张 detection 有可跑片段 + 正反例各 2 | 1.5 |
| **S4** | 落 09-度量 4 件 + `首页` Dataview + 覆盖矩阵初版 | 5 个文件 | `kb health` 输出六项指标 | 0.5 |
| **S5** | 写后端 `services/security/kb/` 8 个模块 + CLI（**代码，非本步**） | 代码 | `pytest tests/security/test_kb_*` 通过 | 2.0（后续实施阶段） |
| **S6** | 挂 scheduler 2 个 job + CI 加 `kb check` + 首份健康度报告 | 接线 | 门禁 PASS | 0.5 |

> **S0–S4 是本方案的"建库"部分（约 4.5 人日）；S5–S6 属主方案 §8 的 P1 阶段，与本篇分开批准。**

---

## 13. 验收清单（可测，写进后续门禁）

```
[ ] obsidian_list 能列出 12 个一级区，且 00-入口 有 4 个文件
[ ] 每张实体卡 8 个必填字段齐全（kb check 0 错）
[ ] 每张 detection 卡 rule_format 正确、正反例各 ≥2、fp_rate 为 null 或实测值
[ ] 每张 incident 卡 evidence ≥1 且含 sha256
[ ] 无 tlp:red 卡在 Git 跟踪内（gitleaks + kb check 双保险）
[ ] 覆盖矩阵能输出 9 资产 × N TTP，且空单元格可解释
[ ] 首页.md 的 Dataview 查询在 Obsidian 内真实渲染（非空）
[ ] kb health 输出 H1–H6 六项数值
[ ] 断网/盘不可访问时，屏障启动不受影响（降级验证）
```

---

## 14. 与主方案 v4.0 的对应关系

| v4.0 章节 | 本篇落点 |
|---|---|
| §6.1 五类卡 | §5（字段） + §6（模板） |
| §6.2 三闭环 | §8.2 |
| §6.3 接口设计 | §8.3–8.6 |
| §6.4 生长机制 | §11（半衰期/债务/退役） |
| §7.4 模型漂移看护 | 借用 H4 覆盖率指标做看护信号 |
| §8.1 P1 阶段"Obsidian 骨架" | §12 S0–S4 即该阶段的可执行拆解 |
| §9.1 接入点 `docs/knowledge-vault/威胁情报/` | §9.3 说明：主仓内为脱敏投影，真源在 `D:\Obsidian仓库\AI自动化网络安全保障` |

---

## 15. 三个实现前需确认的细节（不影响方案成立）

| # | 问题 | 默认取值 | 影响 |
|---|---|---|---|
| K1 | 子库是否独立 Git 仓库（`D:\Obsidian仓库\.git` 已存在？） | 若整个 vault 一个仓库，则本库用 `.gitignore` 局部排除；若无仓库，为子库单独 `git init` | 影响 §9 的忽略路径写法 |
| K2 | 是否启用 Templater 插件（模板里用了 `<% tp.date.now %>`） | 沿用舆情库：已启用 | 不启用则日期要手填 |
| K3 | 种子卡的 actor 名称用"组织化撞库团伙"这类**类型名**还是虚构代号 | **类型名**（不虚构代号，避免误导） | 影响 §5.1 写法 |
