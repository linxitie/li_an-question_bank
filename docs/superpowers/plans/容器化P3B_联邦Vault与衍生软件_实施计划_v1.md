# 容器化 P3B：联邦 Vault 与衍生软件接入实施计划 v1

> 状态：**已批准，本地实现完成，待部署与七仓接入**（2026-12-11）
> 范围：P3B（联邦知识库同步 + 徽章生成器等衍生软件接入 + P3A 遗留数据修复）
> 前置：P2 已完成并部署；P3A 已完成（提交 `5cdb6118`，未 push）
> 读者：项目负责人、后端/前端/运维、知识库成员、徽章生成器开发者
> 配套说明书：`docs/ops/联邦Vault成员规则说明书_v1.md`

---

## 0. 一句话结论

**每个知识库模块只有一个“正仓库”；成员在自己电脑的 Obsidian 里写，推到 GitHub；服务器只做“拉取 → 验货 → 暂存 → 原子换展柜”，生产目录永远只读；徽章生成器走同一套“验货后发布”的接口，不直接改数据库。**

系统、知识库、徽章包各自有版本号，发布时写进同一张“发布清单”，任何一项对不上就不许上线；出问题一条命令回到上一版。

---

## 1. 现状与证据（先测量，再设计）

### 1.1 P3A 已完成的部分

| 项 | 实测 |
|---|---|
| 四库落盘 | `/srv/liankao/{data,static,docs,graph,vectors}` 均已挂载 |
| 只读对账 | `deploy/scripts/library_reconcile.py`，7 类检查、`--json/--report/--strict` |
| 服务器结果 | DB/media/docs/graph/vectors **PASS**；static 缺 13/331（3.93%）**WARN**；outbox 6 dead/1269 **WARN** |
| 测试 | `deploy/tests/test_library_reconcile.py` 6/6 |
| 提交 | `5cdb6118 feat(deploy): P3A 四库挂载与只读对账`（6 files / 986 insertions，未 push） |

### 1.2 还没有的部分

| 缺口 | 现状 |
|---|---|
| Vault 同步 | 后端只读 `VAULT_PATH_*`，目前指向 `/app/uploads/vault/{quote,news,job}`，没有 Git 拉取、校验、暂存、原子发布、审计、回滚 |
| 多成员协作 | 无“模块唯一发布源”约束，无仓库契约，无冲突预检 |
| 离线兜底 | 无 `vault-bundle` 导入命令 |
| 徽章生成器接入 | `Achievement.style_params`（JSON）已存在，但无图片字段、无 pack 版本、无发布/回滚接口 |
| 数据完整性 | 13 张题图缺失、6 条 dead outbox 未处理 |

### 1.3 现有可复用的代码/目录

| 现有资产 | 位置 | P3B 怎么用 |
|---|---|---|
| 三 Vault 路径 | `backend/app/core/config.py:288-301`（`VAULT_PATH_QUOTE/NEWS/JOB`） | 改为指向 `/app/vaults/<module>/current` |
| 舆情知识库 | `policy_compiler.DEFAULT_SUBVAULT = "AI舆情审核知识库"`，`POLICY_DIRNAME = "政策库"` | 作为 `moderation` 模块的固定子结构 |
| 考点知识库 | `backend/app/api/v1/knowledge.py:407`，目录 `law/recruit/exam_point/wrong` | 作为 `knowledge` 模块的固定子结构 |
| 徽章视觉 | `backend/app/services/badge_service.py` 的 `CATEGORY_SHAPE`、`style_params` | 有图用图，无图回落现有形状 |
| 成就接口 | `/api/achievements`（`backend/app/api/v1/growth/achievements.py`） | 生成器拉目录、发布后刷新 |
| 运维入口 | `deploy/ops.sh` | 新增 `vault`、`release`、`badge` 子命令 |

---

## 2. 目标与非目标

### 2.1 目标

1. 七个知识库模块（daily/xiaozhi/weekly/lecturer/security/moderation/knowledge）都能从**受信 Git 仓库**同步到系统；其中 `daily` 一个仓库内分 `quote/news/job` 三类。
2. 同步失败只降级该模块，**不影响登录、答题、考试、题库**。
3. 同一模块同一时刻只有一个发布源；多人写走“正仓库 + PR”，不互相覆盖。
4. 每次发布可追溯（repo + commit sha + 文件数 + 校验和 + 操作者），可一键回滚。
5. 学校不能访问 GitHub 时，能用离线包导入。
6. 徽章生成器能“拉目录 → 本地编辑/预览 → 校验 → 发布 → 回滚”，不直接写数据库。
7. 系统版本、各 Vault 版本、徽章包版本能在同一个发布清单里对齐。
8. P3A 遗留的 13 张缺图、6 条 dead outbox 在 P3B 内闭环。
9. `xiaozhi/weekly/lecturer/security` 四个新库先完成“同步 + 校验 + 管理端只读展示”，为后续 RAG/任务/课件/安全编排留数据入口。

### 2.2 非目标（本期不做）

- 不做 GitHub webhook，不把学校服务器暴露到公网。
- 不把 SQLite 换成 PostgreSQL/MySQL。
- 不做 K8s、不做多副本、不做对象存储迁移。
- 不允许成员直接写生产目录，也不允许生成器直接连数据库。
- 不在生产里跑大模型生成徽章图片；生成器是独立本地软件。
- 不把四个新库接进 RAG 问答、周任务执行、课件渲染、安全编排；这些是 P4/P5 之后的业务改造，P3B 只管“库能同步、内容能看”。

---

## 3. 七个模块与命名

### 3.1 模块清单

| module | 中文名 | GitHub 正仓库（已确认放 `linxitie`） | 服务器发布目录 | 系统消费方 |
|---|---|---|---|---|
| `daily` | 每日资讯（金句/新闻/招考） | `linxitie/liankao-vault-daily` | `/app/vaults/daily` | 金句/新闻/招考，按 `kind` 过滤 |
| `xiaozhi` | 联考小智知识库 | `linxitie/liankao-vault-xiaozhi` | `/app/vaults/xiaozhi` | AI 助手/问答；本期先同步+只读展示 |
| `weekly` | 周任务知识库 | `linxitie/liankao-vault-weekly` | `/app/vaults/weekly` | 周任务/计划；本期先同步+只读展示 |
| `lecturer` | AI讲师知识库 | `linxitie/liankao-vault-lecturer` | `/app/vaults/lecturer` | 讲稿/课件；本期先同步+只读展示 |
| `security` | AI自动化网络安全保障 | `linxitie/liankao-vault-security` | `/app/vaults/security` | 制度/预案/检查表；**不存运行日志和密钥** |
| `moderation` | 舆情审核 | `linxitie/liankao-vault-moderation` | `/app/vaults/moderation` | 论坛敏感词/政策库 |
| `knowledge` | 考点知识 | `linxitie/liankao-vault-knowledge` | `/app/vaults/knowledge` | 知识图谱/考点笔记 |

> 仓库统一放 `linxitie` 个人账号（已确认）；后续要转组织时 GitHub 会自动重定向，不需要成员改 `remote`。
>
> 新增的四个库本期只做“同步 + 校验 + 管理端只读展示”；RAG 向量化、任务自动执行、课件渲染、安全自动化编排都不在 P3B 内，另立阶段，避免把“知识库”误当成“运行时能力”。

### 3.2 Obsidian 库命名

- 仓库名：`liankao-vault-<module>`，全小写，连字符。
- 仓库内内容目录：`vault/`；成员在 Obsidian 里“打开文件夹作为库”时选 **`vault/`**，不是仓库根。
- Obsidian 库显示名：`砺安题库-<中文模块>`，例如 `砺安题库-每日资讯`；`daily` 只建一个库，不再拆金句/新闻/招考三个库。
- 不允许用“新建库”让 Obsidian 把 `.obsidian/` 建到仓库根；统一放 `vault/.obsidian/`。

### 3.3 目录结构

`daily` 是**一个仓库、三棵子树**；`quote/news/job` 各自用同一套生命周期目录：

```text
vault/
├── quote/
│   ├── 00-收件箱/        # 草稿、素材
│   ├── 01-待审核/        # 写完待审
│   ├── 02-已发布/        # 系统可展示
│   ├── 03-已拒绝/        # 明确不要
│   ├── 04-归档/          # 历史
│   └── 99-系统/          # 索引、同步说明
├── news/                 # 同上
└── job/                  # 同上
```

`xiaozhi` 用问答/条目生命周期：

```text
vault/
├── 00-收件箱/
├── 01-待审核/
├── 02-已发布/
├── 03-归档/
└── 99-系统/
```

`weekly` 按周组织：

```text
vault/
├── 00-模板/              # 周任务模板
├── 01-本周/
├── 02-历史/              # 按 YYYY-Www 分目录
└── 99-系统/
```

`lecturer` 按讲稿生命周期：

```text
vault/
├── 00-收件箱/
├── 01-讲稿/
├── 02-课件/
├── 03-素材/
└── 04-归档/
```

`security` 按文档类型：

```text
vault/
├── 00-制度/
├── 01-预案/
├── 02-检查表/
├── 03-演练/
└── 04-归档/
```

`moderation` 沿用现有结构：

```text
vault/AI舆情审核知识库/
├── 政策库/           # P-xx-xxx.md
├── 模型与规则/词表/   # *.yaml
├── 收件箱/提案/
└── 产出/变更集/
```

`knowledge` 沿用现有四类：

```text
vault/
├── law/              # 法条
├── recruit/          # 报考信息
├── exam_point/       # 考点
└── wrong/            # 错题经验
```

### 3.4 文件命名

| 类型 | 规则 | 示例 |
|---|---|---|
| 金句/新闻/招考正文 | `YYYYMMDD-短标题-四位序号.md` | `20261210-公安联考报名-0001.md` |
| 小智问答/条目 | `X-短标题.md`，frontmatter 必须有稳定 `id` | `X-报名条件.md` |
| 周任务 | `YYYY-Www-短标题.md` | `2026-W50-申论批改.md` |
| 讲师讲稿 | `L-短标题.md` | `L-图形推理第一讲.md` |
| 安全制度/预案 | `S-短标题.md` | `S-数据备份检查表.md` |
| 政策条款 | `P-<两位域>-<三位序号>.md` | `P-07-003.md` |
| 考点/知识笔记 | `<类别>-<短标题>.md`，frontmatter 必须有稳定 `id` | `exam_point-判断推理-图形推理.md` |
| 图片 | 与正文同名 + `-img-01.png`，放同级 `attachments/` | `20261210-...-img-01.png` |
| 索引 | `index.md`、`Dashboard.md` | 不参与业务统计 |

禁止：空格、`#%&{}<>*?/\\|`、以 `.` 开头、超过 120 字符、中文全角空格。

### 3.5 frontmatter 最小契约

```yaml
---
id: daily-quote-20261210-0001     # 全局唯一，发布后不改
module: daily                    # 必须与仓库声明一致
kind: quote                      # daily 必填：quote|news|job，且与所在子树一致
title: "今日金句：坚持"
status: published                # draft|pending|published|rejected|archived
owner: linxitie                  # GitHub 用户名
created: 2026-12-10
updated: 2026-12-10
source: "人民日报"                # 各模块按需
tags: [金句, 坚持]
---
```

模块附加必填：

| module | 附加字段 |
|---|---|
| daily（kind=quote） | `kind`、`source`、`author`（可空）、`quote_date` |
| daily（kind=news） | `kind`、`source_url`、`published_at`、`region` |
| daily（kind=job） | `kind`、`region`、`agency`、`deadline`（可空） |
| xiaozhi | `category`、`audience`、`source`（可空） |
| weekly | `week`（YYYY-Www）、`due`、`assignee`（可空） |
| lecturer | `lecture_id`、`audience`、`duration_min` |
| security | `doc_type`、`severity`、`scope`、`review_cycle` |
| moderation | `policy_id`、`domain`、`severity`、`scope` |
| knowledge | `category`、`subject` |

`status` 必须与所在目录一致；`daily` 的 `kind` 必须与所在子树一致；不一致直接拒绝该源，不自动搬文件。

### 3.6 命名注册表（先占位、后启用）

P3B-0 先落 `deploy/vault/modules.yaml`，它是**唯一命名源**；仓库名、frontmatter、系统配置、目录都从它派生：

| id | 中文名 | 迁移别名（只用于吸收旧库） | 仓库占位 |
|---|---|---|---|
| `daily` | 每日资讯（金句/新闻/招考） | 金句、每日一句、每日金句、新闻、资讯、招考、招聘、公告 | `linxitie/liankao-vault-daily` |
| `xiaozhi` | 联考小智知识库 | 小智、AI助手、联考助手、问答库 | `linxitie/liankao-vault-xiaozhi` |
| `weekly` | 周任务知识库 | 周任务、周计划、周报 | `linxitie/liankao-vault-weekly` |
| `lecturer` | AI讲师知识库 | AI讲师、讲师库、讲稿库 | `linxitie/liankao-vault-lecturer` |
| `security` | AI自动化网络安全保障 | 网络安全、安全保障、等保、自动化安全 | `linxitie/liankao-vault-security` |
| `moderation` | 舆情审核 | 审核、敏感词、政策库 | `linxitie/liankao-vault-moderation` |
| `knowledge` | 考点知识 | 考点、知识库、学习笔记 | `linxitie/liankao-vault-knowledge` |

规则：

- **id 不可改**（`daily` 永远叫 `daily`）；中文名只是显示名，可以改。
- `daily` 里的金句/新闻/招考不再各建仓库，用 `kind: quote|news|job` 区分；成员旧文件夹名登记为别名，落到 `daily` 下对应 `kind`。
- 成员已有的文件夹叫“每日一句”没关系，迁移时登记为别名；**不要**为了名字私开新模块，也不要再把金句/新闻/招考拆成三个库。
- 仓库先建**私有空仓库占位**，不要求成员当天迁移；占位仓库不写内容也能通过预检。
- 以后整体转到 GitHub Organization 时，GitHub 会自动重定向旧 URL，成员不用改 `remote`。
- 新增模块必须改 `modules.yaml` + `schema_version`，并由负责人批准；不接受成员私自开新模块。

---

## 4. 仓库契约

### 4.1 `vault.source.yaml`（仓库根，必须有）

```yaml
module: daily
owner: linxitie
branch: main
content_root: vault
schema_version: 1
publish_mode: auto          # auto | manual_approve
max_total_mb: 200
max_file_mb: 20
```

硬规则：

- `module` 必须在七模块白名单内（`daily/xiaozhi/weekly/lecturer/security/moderation/knowledge`）。
- 一个模块只能有一个源；`deploy/vault-sources.yaml` 出现重复 module，预检直接失败。
- `content_root` 必须是仓库内相对路径，不能是 `..`、不能是符号链接。
- `publish_mode=manual_approve` 时，同步只到 staging，等人点“批准”。

### 4.2 仓库目录模板

```text
liankao-vault-daily/
├── vault.source.yaml
├── README.md                  # 谁负责、怎么写、怎么求助
├── .gitignore                 # .obsidian/workspace.json、cache、回收站
├── .github/workflows/vault-check.yml
├── scripts/check_vault.py     # 从模板仓库复制，CI 与本地共用
└── vault/
    ├── .obsidian/
    ├── quote/{00-收件箱,01-待审核,02-已发布,03-已拒绝,04-归档,99-系统}
    ├── news/{同上}
    └── job/{同上}
```

其他六个库用同一模板，只替换 `vault/` 下的顶层目录（见 §3.3）。

模板仓库：`linxitie/liankao-vault-template`。新成员用 “Use this template” 建库，不手抄目录。

### 4.3 校验规则（CI 与服务器同一套）

1. 只允许 `.md`、`.png`、`.jpg`、`.jpeg`、`.webp`、`.svg`；禁止可执行文件、压缩包、符号链接。
2. 单文件 ≤ 20 MB，仓库 ≤ 200 MB。
3. 路径不得逃出 `content_root`；不得含 `..`。
4. frontmatter 必填字段齐全；`id` 全局唯一；`module` 与仓库一致。
5. `status` 与目录一致；`02-已发布` 的正文必须有标题。
6. Markdown 内部链接、图片链接必须能解析；外链只警告不阻断。
7. UTF-8；不允许 NUL；不允许私钥、`ghp_`、`sk-`、`AKIA` 等密钥特征。
8. 删除超过 **30% 或 50 个文件**，转人工审批，不自动发布。
9. 上游强推/历史改写（新 commit 不是旧 commit 的后代）拒绝，要求人工确认。

---

## 5. 同步链路

### 5.1 六步

| 步 | 动作 | 失败行为 |
|---|---|---|
| 1 | 按 `vault-sources.yaml` `git fetch` 指定仓库/分支 | 保留上一版，告警 |
| 2 | 校验 `vault.source.yaml`、schema、文件类型、大小、路径 | 拒绝该源，不影响其他源 |
| 3 | 内容校验：frontmatter、链接、图片、重复 id、编码、密钥 | 拒绝并给文件级错误 |
| 4 | 写入 `staging/<sha>`，不碰生产 | 保留 staging 供排查 |
| 5 | 原子切换 symlink：`current -> releases/<sha>` | 失败自动切回 `last-good` |
| 6 | 写审计：repo、sha、时间、文件数、校验和、操作者 | 审计失败视为发布失败 |

### 5.2 服务器目录

```text
/srv/liankao/vaults/<module>/
├── current -> releases/<sha>       # backend 只读
├── last-good -> releases/<sha>
├── releases/<sha>/                 # 已发布快照
├── staging/<sha>/                  # 待验/失败现场
├── audit.jsonl                     # 每次运行追加一行
└── state.json                      # 最后成功版本
```

`state.json` 示例：

```json
{
  "module": "daily",
  "repo": "linxitie/liankao-vault-daily",
  "branch": "main",
  "commit": "abc1234",
  "published_at": "2026-12-10T20:00:00+08:00",
  "file_count": 1469,
  "sha256": "…",
  "result": "success"
}
```

### 5.3 触发方式

- 定时：host cron 每 `VAULT_SYNC_INTERVAL_MINUTES`（默认 15）分钟 `docker compose --profile ops run --rm vault-sync`；`VAULT_SYNC_ENABLED=0` 时不装定时器。
- 手动：`deploy/ops.sh vault sync [module]`。
- 管理端：只读展示 `state.json`、`audit.jsonl`、当前/上一版；本期不做“网页点一下立即同步”，避免后端拿 docker 权限。

### 5.4 回滚

```bash
deploy/ops.sh vault rollback daily            # 回到 last-good
deploy/ops.sh vault rollback daily <sha>      # 回到指定历史版本
```

回滚只切 symlink，不删 releases；审计追加 `action=rollback`。

---

## 6. 多成员规则

| 场景 | 规则 |
|---|---|
| 一个模块一位负责人 | 该仓库 = 唯一发布源，`auto` 发布 |
| 一个模块多人写 | 默认：都往“正仓库”提 PR，负责人合并后自动发布 |
| 必须每人一个仓库 | 只允许 `manual_approve`；模块负责人批准后才发布；系统拒绝两个 `auto` 源 |
| 两仓库声明同一 module | 预检失败，列出冲突源，要求指定唯一发布源 |
| 上游强推 | 拒绝，人工确认；禁止自动 `reset --hard` |
| 大批删除 | 超阈值转人工审批 |

**默认推荐**：daily/xiaozhi/weekly/lecturer/security/moderation/knowledge 各一个正仓库；个人仓库只作为 fork/草稿，不作为生产源。

### 6.1 中心仓 + 成员工作副本（推荐）

“中心”不是一个大仓库，而是**同一个账号下的 7 个正仓库**。一个大仓库会让 7 个模块互相踩文件、无法单独回滚，也会让权限和冲突失控。

- 短期：7 个私有空仓库先放 `linxitie`（已确认个人账号）占位；以后要转组织再说，GitHub 会自动重定向。
- 成员默认**不是** `main` 的直接写入者：推自己的分支到正仓库（协作者）或 fork，开 PR；负责人合并。`main` 开保护，禁止 force push。
- 每个成员本地是一份完整 clone：`origin` 指自己的 fork（如有），`upstream` 指正仓库；每天 `git pull --rebase upstream main`。
- 已有自己 vault 的成员：**保留原目录不动**，先做一次“存量导入 PR”；合并后它只是工作副本，不再是独立发布源。
- 不强制一次迁完：按模块逐个切；未切的模块继续用旧路径，切一个、验一个。

### 6.2 已有 Obsidian 库怎么统一（迁移四步）

1. **盘点**：每个成员报“模块、目录、文件数、最后修改、有没有别人给的更新包、和现有仓库重名的文件”。
2. **冻结基线**：给现有正仓库打 `baseline-<date>` 标签，迁移期间不接新改动。
3. **导入 PR**：从正仓库开 `import/<成员>/<日期>` 分支，只把 `content_root` 下的内容拷进去；跑 `check_vault.py`，列冲突，不提直接改 `main` 的 PR。
4. **切换**：合并后，成员用正仓库重新 clone（或给现有目录加 `upstream` 后 `git pull --rebase`）；旧个人仓库设为只读归档，不再接收新内容。

迁移时的裁决顺序：

- 同一个 `id`：以正仓库为准，成员版本作为 PR 补充内容。
- 同一篇不同名：按别名表归到同一个 `module`，不合并正文，先列出来人工选。
- 金句/新闻/招考三个旧库合并：分别落到 `daily/quote`、`daily/news`、`daily/job`；**不要保留三个正仓库**。如果成员只有一个混装目录，按 frontmatter `kind` 拆；拆不出的列人工，不猜。
- 四个新库（xiaozhi/weekly/lecturer/security）：先建空仓 + 模板即可，成员内容可以后补；占位不阻塞其他模块。
- 成员手里有“别人持续更新”的库：先找到那个上游仓库；只能有一个正源，其余转 fork 或归档。
- 成员不会 Git：负责人用 `vault export/import` 收离线包，仍然走“导入分支 + 校验 + 合并”，不直接改生产。

---

## 7. 配置与安全

### 7.1 服务器配置

`deploy/vault-sources.yaml`（真实值，放服务器，权限 600，不进 Git）：

```yaml
sources:
  - module: daily
    repo: https://github.com/linxitie/liankao-vault-daily.git
    branch: main
    auth: token_file
    token_file: /run/secrets/vault-daily.token
    mode: auto
```

- 默认 HTTPS + fine-grained token（仅 `Contents: Read-only`），一仓一 token，可单独吊销。
- 也支持只读 deploy key（SSH），但学校出站 22 端口常被封，默认不用。
- token 文件 600，不写日志、不回显；`config check` 只报“已配置/未配置”。

### 7.1.1 与 P1 已预留配置的衔接

`deploy/lib/config_check.py` 已预留三个联邦库开关，P3B **直接复用，不另造一套**：

| 键 | 用法 |
|---|---|
| `VAULT_SYNC_ENABLED` | `1` 才启用定时同步；`0` 时只保留手动 `ops.sh vault sync` 与离线导入 |
| `VAULT_SYNC_INTERVAL_MINUTES` | 定时器间隔，默认 15 分钟 |
| `VAULT_SYNC_ALLOWED_HOSTS` | 允许拉取的 Git 主机白名单；不在名单内的 repo URL 预检直接失败 |

`deploy/config/keys.md` 同步增补 `VAULT_ROOT`、`VAULT_PATH_KNOWLEDGE`、`BADGE_*` 的说明。

> `knowledge` 模块有一个现状要特别处理：`backend/app/api/v1/knowledge.py:407` 把 `docs/knowledge-vault` 写死，P3B 增加 `VAULT_PATH_KNOWLEDGE` 并把导入接口的默认目录改为它；接口仍只允许 `VAULT_ROOT` 下的路径，避免任意文件读取。


### 7.2 容器权限

`vault-sync` 一次性容器：

- `read_only: true`，仅挂载 `/app/vaults`（rw）、`/run/secrets`（ro）、`/tmp`。
- `cap_drop: ALL`、`no-new-privileges`。
- 只允许出站 HTTPS 到 GitHub（或校内 Git 镜像）；不暴露端口。
- backend 只挂 `/app/vaults` **ro**，不装 git。

### 7.3 审计

- `audit.jsonl` 每次运行一行，字段：`ts, module, repo, sha, action, result, file_count, sha256, operator, error`。
- 管理端 `/api/admin/vault/status` 只读返回最近 20 条。
- 审计写入失败 → 本次发布失败，切回上一版。

---

## 8. 离线兜底

```bash
# 成员电脑
deploy/ops.sh vault export daily          # 生成 daily-bundle.tar.gz + manifest
# 运维上传后
deploy/ops.sh vault import daily-bundle.tar.gz
```

- bundle 内含 `manifest.json`（repo、sha、文件校验和、导出时间）。
- 导入走同一套校验/暂存/原子发布；`source=offline` 写入审计。
- 硬要求：GitHub 不可达时，登录/答题/考试/题库不受影响；知识库只显示“最后同步时间 + 降级提示”。

---

## 9. 徽章生成器接入

### 9.1 现状

- 徽章没有图片文件，前端按 `category` + `badge_tier` + `style_params` 画 CSS 形状。
- `Achievement.style_params` 是 JSON，可存 `shape/material/palette/icon`，但没有 `image_url`。
- 没有 pack 版本、没有发布/回滚接口、没有图片存储约定。

### 9.2 目标形态

生成器在**本地**工作：

1. 用只读令牌拉 `/api/achievements` 目录（含 `style_params`）。
2. 本地编辑/生成预览图（PNG/SVG）。
3. 导出 `badge-pack.json` + `previews/`。
4. 调 `validate` 看差异和错误，不写库。
5. 调 `publish` 原子发布；失败整体回滚。
6. 需要时 `rollback` 到上一包。

### 9.3 `badge-pack-v1` 契约

```json
{
  "schema_version": 1,
  "pack_id": "badge-pack-20261210-01",
  "generated_at": "2026-12-10T20:00:00+08:00",
  "generator_version": "1.0.0",
  "items": [
    {
      "achievement_id": 12,
      "style_params": {
        "shape": "shield",
        "material": "gold",
        "palette": ["#B8860B", "#FFD700"],
        "icon": "🏅"
      },
      "preview": "previews/12.png",
      "preview_sha256": "…"
    }
  ]
}
```

规则：

- `achievement_id` 必须存在；一个 id 只能出现一次。
- 图片 512×512、≤ 512 KB、PNG 或已清洗 SVG；不接受远程 URL。
- `pack_id` 全局唯一；发布后不可改内容，只能新包。
- 未提供图片的成就回落现有 CSS 形状，不报错。

### 9.4 新增接口

| 方法 | 路径 | 作用 |
|---|---|---|
| GET | `/api/achievements?include_hidden=true` | 生成器拉目录（已有，确认权限） |
| POST | `/api/admin/badge-packs/validate` | 只校验，返回新增/修改/冲突 |
| POST | `/api/admin/badge-packs/publish` | 事务发布 pack + 图片 |
| POST | `/api/admin/badge-packs/rollback` | 回滚到指定 pack |
| GET | `/api/admin/badge-packs/status` | 当前 pack、上一包、发布时间 |

鉴权：管理员 JWT，**或**专用 `X-Badge-Pack-Token`（服务器环境变量，600，constant-time 比较）。生成器把令牌放 OS keychain，不写仓库。

### 9.5 存储与模型

- 图片：`/app/app/static/badges/<pack_id>/<achievement_id>.png`，静态 URL `/static/badges/...`。
- `Achievement` 新增 `image_url`（nullable）；启动时 `ensure_model_columns` 自动补列，无需手写迁移。
- 新增 `badge_pack` 表：`pack_id, schema_version, manifest_json, sha256, status, created_at, created_by`。
- `sys_config` 存 `badge_pack_current`；发布事务内切换。
- 前端：有 `image_url` 用 `<img>`；没有则沿用 `CATEGORY_SHAPE`，不破坏旧徽章。

### 9.6 同步保证

发布清单 `/srv/liankao/releases/current.json`：

```json
{
  "system_commit": "5cdb6118",
  "vaults": {"daily": "abc1234", "xiaozhi": "def5678"},
  "badge_pack": "badge-pack-20261210-01",
  "updated_at": "2026-12-10T20:00:00+08:00"
}
```

`deploy/ops.sh release status` 打印三项；管理端“版本”页展示；任一项缺失标黄，不允许称为“完整发布”。

### 9.7 契约放主仓，生成器放独立仓

**结论：你这边设计“接口 + 参考样例”有用，但不要做生成器 UI；生成器放成员自己的独立 GitHub 仓库。**

主仓（本仓库）负责：

- `badge-pack-v1` 的 JSON Schema、示例包、错误码；
- 5 个后端接口与契约测试；
- 一个**参考 CLI**（`pull / validate / publish / rollback`），只演示怎么调，不含界面；
- 一个本地 mock/固定样例，成员没连服务器也能开发。

生成器仓（成员或小组自己的 GitHub 仓库）负责：

- 本地 UI、图片生成、预览、批注、导出；
- 读主仓的 schema 和示例，按契约实现；
- CI 用固定样例跑契约测试，联调时再指向 staging；
- 版本号写进 `generator_version`，与 pack 一起留痕。

不建议“每个成员各造一个生成器”：

- 首选**一个**生成器正仓库，其他人提 PR；
- 如果确实要多套，也必须全部对准同一份 schema，服务端只认 pack，不认客户端；
- 生成器不直接连数据库、不写生产目录、不占服务器渲染资源；图片在成员本机生成，服务端只存成品。

资源边界：

- 生成器跑在成员电脑，耗的是本地 CPU/内存；你的服务器只多 5 个轻量接口和图片存储。
- 单包建议 ≤ 50 MB、单图 ≤ 512 KB、保留最近 10 个 pack；超限先清理或扩存储。
- 服务端不跑大模型、不做图片渲染；无 GPU 需求。

---

## 10. 代码改动清单

| 文件 | 动作 | 说明 |
|---|---|---|
| `deploy/vault/__init__.py` | 新增 | 包入口 |
| `deploy/vault/modules.yaml` | 新增 | 七模块 ID/中文名/迁移别名/占位仓库，唯一命名源 |
| `deploy/vault/badge-pack.schema.json` | 新增 | `badge-pack-v1` JSON Schema，生成器可直接复用 |
| `deploy/vault/badge_cli.py` | 新增 | 参考 CLI：pull/validate/publish/rollback，不含 UI |
| `deploy/vault/validate.py` | 新增 | 共用校验器（CI/服务器同一套） |
| `deploy/vault/sync.py` | 新增 | fetch/校验/暂存/原子发布/审计/回滚 |
| `deploy/vault/manifest.py` | 新增 | `vault.source.yaml`、bundle manifest |
| `deploy/vault-sources.example.yaml` | 新增 | 服务器配置模板，不含真实 token |
| `deploy/vault/template/` | 新增 | 仓库模板（README、CI、check_vault.py） |
| `deploy/ops.sh` | 修改 | `vault sync/status/rollback/export/import`、`release status`、`badge validate/publish/rollback` |
| `deploy/docker-compose.yml` | 修改 | 新增 `vault-sync`（profile `ops`）；backend 增加 `/app/vaults` ro 挂载 |
| `deploy/.env.school.example` | 修改 | `VAULT_ROOT`、`VAULT_PATH_KNOWLEDGE`、`BADGE_PACK_TOKEN`、`BADGE_STORAGE_ROOT` |
| `backend/app/core/config.py` | 修改 | `VAULT_ROOT`、`VAULT_PATH_KNOWLEDGE`、`VAULT_SYNC_*`、`VAULT_SOURCES`、`BADGE_*` |
| `deploy/lib/config_check.py` | 修改 | 增补 `VAULT_PATH_KNOWLEDGE`、`BADGE_*` 元数据；复用已预留的 `VAULT_SYNC_*` |
| `backend/app/api/v1/knowledge.py` | 修改 | 导入接口默认目录改读 `VAULT_PATH_KNOWLEDGE`，并限制在 `VAULT_ROOT` 下 |
| `backend/app/api/v1/admin/vault.py` | 新增 | status/audit/rollback（只读 + 回滚） |
| `backend/app/api/v1/growth/badge_packs.py` | 新增 | validate/publish/rollback/status |
| `backend/app/models/models.py` | 修改 | `Achievement.image_url`、`BadgePack` |
| `backend/app/main.py` | 修改 | 注册两个新路由 |
| `src/components/badges/*` | 修改 | `image_url` 优先，CSS 形状回落 |
| `deploy/tests/test_vault_sync.py` | 新增 | 本地 bare repo 集成测试 |
| `deploy/tests/test_badge_packs.py` | 新增 | 校验/发布/回滚 |
| `backend/tests/test_badge_pack_api.py` | 新增 | 接口与权限 |
| `docs/ops/联邦Vault成员规则说明书_v1.md` | 新增 | 成员手册 |
| `docs/ops/容器化P3B_验收报告.md` | 后续 | 实施完成后写 |

> R11：新增接口必须登记到 `backend/data/refactor_baseline/api_surface.json` 的允许增量清单；不改任何已有 343 个端点的路径/方法。

---

## 11. 阶段与人日

| 阶段 | 内容 | 人日 |
|---|---|---|
| P3B-0 | 合同冻结、七模块清单（`modules.yaml` 命名注册表）、4 个新库的 frontmatter 契约、仓库模板、共用校验器 + 单测 | 1.5 |
| P3B-1 | 同步器：fetch/校验/暂存/原子发布/审计/回滚 + 本地 bare repo 集成测试 | 1.0 |
| P3B-2 | 配置中心、compose `vault-sync`、backend 只读挂载、管理端状态接口 | 0.5 |
| P3B-3 | 离线 bundle 导出/导入 + 断网演练 | 0.5 |
| P3B-4 | 徽章 pack：模型/接口/存储/前端回落/契约 schema/参考 CLI/契约测试（生成器 UI 放独立仓） | 1.0 |
| P3B-5 | 端到端验收、13 张图与 6 条 dead outbox 修复、文档与归档 | 1.0 |
| **合计** |  | **5.5** |
| 缓冲 | 联调/返工 | 0.25 |
| **总计** |  | **5.75 人日** |

> v3.1 给 P3 的预算是 4.0 人日；本计划多出的 1.75 人日来自**徽章生成器接入**（新增范围）、**4 个新知识库的契约/验收**和 **P3A 遗留数据修复**。需要您批准这个增量。

---

## 12. 测试与门禁

### 12.1 单元/集成

- 校验器：路径逃逸、符号链接、超大文件、坏 frontmatter、重复 id、坏链接、密钥特征、status/目录不一致。
- 同步器：本地 bare repo 两次提交 → 发布；坏提交 → 拒绝且上一版可用；两源同模块 → 预检失败；强推 → 拒绝；删除超阈值 → 待审批；回滚 → 内容与审计一致。
- 离线：bundle 导出 → 删当前 → 导入 → 内容一致。
- 徽章：validate 不写库；publish 事务；重复 pack_id 拒绝；图片 404 回落；rollback 恢复上一包。

### 12.2 验收（对应 v3.1 §2.8）

1. 成员推送后 15 分钟内（或手动）系统可见新内容。
2. 成员 B 推坏文件，只拒绝 B，A 不受影响，上一版仍可用。
3. 两仓库声明同一模块，预检失败并给出明确提示。
4. 断网/GitHub 不可达，登录/答题/考试正常，知识库显示降级。
5. 回滚到 `last-good`，内容与审计一致。
6. 删除超阈值转人工，不自动生效。
7. 徽章包发布后前台显示新图；回滚后恢复旧图。
8. 13 张缺图不再 404；6 条 dead outbox 有结论（重放/归档/删除，均留审计）。
9. `daily` 的 quote/news/job 三棵子树能分别筛选，内容不串目录；回滚按整仓（三类一起），v1 不做单类回滚。
10. `xiaozhi/weekly/lecturer/security` 四个库同步后能在管理端看到版本/文件数/最后同步时间；业务未接入时不影响登录、答题、考试。

### 12.3 回归

- `deploy/tests/test_library_reconcile.py` 6/6。
- `deploy/tests/test_vault_sync.py`、`test_badge_packs.py` 全绿。
- `backend/tests/test_badge_pack_api.py` 全绿。
- `python scripts/gates/gate_all.py --quick` 不新增红灯。
- `git diff --check` 无输出；`bash -n deploy/ops.sh`、`py_compile` 通过。

---

## 13. 回滚

| 场景 | 动作 |
|---|---|
| 某模块内容坏了 | `ops.sh vault rollback <module>` |
| 徽章包坏了 | `ops.sh badge rollback <pack_id>` 或管理端 |
| 同步器本身坏了 | 停 cron，保留 `current`；`ops.sh vault status` 查最后成功 |
| 配置错了 | 恢复 `vault-sources.yaml` 上一版；不碰 releases |
| 数据修复出错 | DB 先 `sqlite3.backup()`，再按备份恢复；不覆盖唯一备份 |

---

## 14. 风险

| 风险 | 等级 | 处置 |
|---|---|---|
| 成员仓库被投毒/误提交密钥 | 高 | 只读 token、密钥扫描、人工审批、可吊销 |
| GitHub 不可达 | 中 | 离线 bundle / 校内镜像；核心链路不依赖 |
| 多源覆盖 | 高 | 唯一发布源预检；重复 module 直接失败 |
| 大批删除误发布 | 中 | 30%/50 文件阈值转人工 |
| 图片/大文件撑爆仓库 | 中 | 200 MB/20 MB 上限；超限拒绝 |
| 徽章 SVG 带脚本 | 中 | 清洗/禁用脚本；只接受白名单标签 |
| 版本对不上 | 中 | 发布清单三项对齐；缺一项标黄 |
| 新增接口破坏 R11 | 中 | 只做增量登记，不改旧端点 |

---

## 15. 已拍板与仍待确认

| # | 问题 | 结论 |
|---|---|---|
| Q1 | 七个正仓库放哪、成员怎么合入？ | **已确认放 `linxitie` 个人账号**，建 7 个私有空仓占位；以后要转组织再说，URL 自动重定向。成员**不直推 `main`**：推分支/fork 后开 PR，负责人合并。已有库按 §6.2 做一次性“导入 PR”，之后只作工作副本。 |
| Q2 | 服务器拉取用 HTTPS 还是 SSH？ | **已确认 HTTPS fine-grained token**（仅 `Contents: Read-only`，一仓一 token）。 |
| Q3 | 模块数量与名称怎么定？ | **固定 7 个**：`daily`（金句/新闻/招考合一）/ `xiaozhi` / `weekly` / `lecturer` / `security` / `moderation` / `knowledge`；中文名见 §3.6。`daily` 内部用 `kind` 分三类，不再拆三个库。ID 不可改，旧名只作别名吸收；成员不得私开新模块。 |
| Q4 | 徽章生成器谁做、接口样例有没有用？ | **主仓只做契约**：schema、5 个接口、参考 CLI、mock/契约测试；**生成器 UI 放成员独立仓**，建议一个正生成器仓、其他人提 PR。服务端不做图片渲染，只存 pack，资源可忽略。 |

> 仍未确认：`linxitie` 是个人账号还是已有 Organization；若已有 Organization，P3B-0 直接建在组织下更好。其余 Q1–Q4 已可开工。

---

## 16. 归档

- 权威：`docs/superpowers/plans/容器化P3B_联邦Vault与衍生软件_实施计划_v1.md`
- 副本：`solve_problems_files/容器化P3B_联邦Vault与衍生软件_v1_实施计划.md`
- 成员手册：`docs/ops/联邦Vault成员规则说明书_v1.md`
- 手册副本：`solve_problems_files/联邦Vault成员规则_v1_运维手册.md`
- 索引：`docs/README.md`、`solve_problems_files/README.md`
