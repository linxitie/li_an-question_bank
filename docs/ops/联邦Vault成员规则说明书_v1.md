# 联邦 Vault 成员规则说明书 v1（大白话版）

> 给谁看：写知识库的成员、管仓库的负责人、做徽章生成器的同学、运维。
> 一句话：**你在自己电脑上写，推到 GitHub；服务器只拉“正仓库”，验完货再上架；谁都不能直接改生产。**
> 配套计划：`docs/superpowers/plans/容器化P3B_联邦Vault与衍生软件_实施计划_v1.md`

---

## 0. 先记住三句话

1. **GitHub 就是一个带“时光机”的共享文件夹**：谁改了什么、什么时候改的，都留记录，还能退回去。
2. **服务器不会直接读你的电脑**：它只认“正仓库”的 `main` 分支，每 15 分钟拉一次，验货通过才换展柜。
3. **生产目录是只读展柜**：你只能通过“正仓库 + 合并 + 同步”影响它，不能上去直接改文件。

---

## 1. 一张图看懂

```text
你的电脑                          GitHub                      学校服务器
┌──────────────┐   git push   ┌──────────────────┐  每15分钟  ┌────────────────────┐
│ Obsidian     │ ───────────► │ 正仓库（7 选 1）  │ ─────────► │ 拉取 → 验货 → 暂存   │
│ 砺安题库-…   │              │ liankao-vault-…  │            │ → 原子换展柜        │
└──────────────┘              └──────────────────┘            └─────────┬──────────┘
                                                                        │ 只读
                                                                        ▼
                                                              题库系统（展示/问答/任务/审核）
```

- **正仓库**：一个模块只有一个。别人想写，提 PR 进来，不另起炉灶。
- **验货**：查文件名、frontmatter、链接、图片、大小、有没有密钥；不合格整批拒绝，上一版继续用。
- **换展柜**：用软链接一次性切过去，不会出现“展柜里一半新一半旧”。

---

## 2. 你负责哪个库？

| 模块 | 中文名 | 正仓库（已确认放 `linxitie`） | 你写什么 |
|---|---|---|---|
| `daily` | 每日资讯（金句/新闻/招考） | `linxitie/liankao-vault-daily` | 金句、新闻、招考公告；用 `kind` 分三类 |
| `xiaozhi` | 联考小智知识库 | `linxitie/liankao-vault-xiaozhi` | 问答条目、报名条件、常见问题 |
| `weekly` | 周任务知识库 | `linxitie/liankao-vault-weekly` | 周任务、模板、截止时间 |
| `lecturer` | AI讲师知识库 | `linxitie/liankao-vault-lecturer` | 讲稿、课件、素材 |
| `security` | AI自动化网络安全保障 | `linxitie/liankao-vault-security` | 制度、预案、检查表；**不写日志和密钥** |
| `moderation` | 舆情审核 | `linxitie/liankao-vault-moderation` | 政策条款、敏感词表 |
| `knowledge` | 考点知识 | `linxitie/liankao-vault-knowledge` | 法条、报考、考点、错题经验 |

> 你只写自己负责的库；跨库内容先问模块负责人，不要复制到两个库。

**金句/新闻/招考不再分三个库**：都写进 `daily`，用 `kind: quote|news|job` 区分，目录分别是 `vault/quote/`、`vault/news/`、`vault/job/`。

**名字以注册表为准**：七个 id（`daily/xiaozhi/weekly/lecturer/security/moderation/knowledge`）和中文名已经定死，当前表见 P3B 计划 §3.6（P3B-0 会落成 `deploy/vault/modules.yaml`）。你本地 Obsidian 库显示名叫“每日一句”没关系，但仓库名、frontmatter 的 `module:`、目录必须用注册表里的 id；旧叫法只作迁移别名，不要私开新模块，也不要把金句/新闻/招考再拆成三个库。

---

## 3. 起名规则（照抄就行）

### 3.1 仓库名

```text
liankao-vault-daily        # 金句/新闻/招考三合一
liankao-vault-xiaozhi      # 联考小智知识库
liankao-vault-weekly       # 周任务知识库
liankao-vault-lecturer     # AI讲师知识库
liankao-vault-security     # AI自动化网络安全保障
liankao-vault-moderation   # 舆情审核
liankao-vault-knowledge    # 考点知识
```

全小写、连字符；不要用中文、空格、下划线。`quote/news/job` 不再是仓库名，只是 `daily` 里的 `kind`。

### 3.2 Obsidian 库名

打开 Obsidian 时选仓库里的 **`vault/` 文件夹**，库显示名写成：

```text
砺安题库-每日资讯
砺安题库-联考小智
砺安题库-周任务
砺安题库-AI讲师
砺安题库-AI安全
砺安题库-舆情审核
砺安题库-考点知识
```

`daily` 一个库管三类内容，不要再建“每日金句/每日新闻/招考信息”三个库。

### 3.3 文件名

| 写什么 | 怎么起名 | 例子 |
|---|---|---|
| 金句 | `日期-短标题-四位序号.md` | `20261210-坚持-0001.md` |
| 新闻 | `日期-短标题-四位序号.md` | `20261210-公安联考报名-0001.md` |
| 招考 | `日期-短标题-四位序号.md` | `20261210-省考公告-0001.md` |
| 小智问答 | `问答-短标题.md` | `问答-报名条件.md` |
| 周任务 | `YYYY-W周-短标题.md` | `2026-W50-资料分析.md` |
| 讲师讲稿 | `课次-短标题.md` | `L03-图形推理.md` |
| 安全制度 | `SEC-两位域-三位序号.md` | `SEC-02-001.md` |
| 政策条款 | `P-两位域-三位序号.md` | `P-07-003.md` |
| 考点/知识 | `类别-短标题.md` | `exam_point-图形推理.md` |
| 图片 | 正文名 + `-img-01.png` | `20261210-省考公告-0001-img-01.png` |
| 索引 | `index.md` / `Dashboard.md` | 不写业务正文 |

不要用：空格、`# % & { } < > * ? / \ |`、点开头、超过 120 个字、中文全角空格。

### 3.4 目录

`daily`（金句/新闻/招考共用一个仓库，三棵子树分开）：

```text
vault/
├── quote/           # 金句
├── news/            # 新闻
├── job/             # 招考
├── 00-收件箱/       # 草稿
├── 01-待审核/       # 写完了，等人看
├── 02-已发布/       # 系统可以展示
├── 03-已拒绝/       # 不要了
├── 04-归档/         # 历史
└── 99-系统/         # 索引、说明
```

其余六个库：

```text
xiaozhi/    vault/{qa,policy,faq}               # 问答、报名条件、常见问题
weekly/     vault/{tasks,templates}             # 周任务、模板
lecturer/   vault/{lessons,assets}              # 讲稿、课件素材
security/   vault/{policy,playbook,checklist}   # 制度、预案、检查表
moderation/ vault/AI舆情审核知识库/{政策库,模型与规则/词表,收件箱/提案,产出/变更集}
knowledge/  vault/{law,recruit,exam_point,wrong}
```

---

## 4. 建 GitHub 仓库（负责人做一次）

### 4.1 用模板建，不要手抄

1. 打开 `https://github.com/linxitie/liankao-vault-template`。
2. 点 **Use this template** → **Create a new repository**。
3. 仓库名填 `liankao-vault-<模块>`。
4. 选 **Private**（知识库默认不公开）。
5. 建完后，把 `vault.source.yaml` 里的 `module`、`owner` 改成实际值。

> **先占位也可以**：七个仓库可以先建成私有空仓，只放 `vault.source.yaml` 和空 `vault/`，不要求成员当天搬完。仓库先放 `linxitie` 个人账号也行；以后整体转到 GitHub Organization，GitHub 会自动重定向旧地址，成员不用改 remote。

### 4.2 必有的文件

```text
vault.source.yaml          # 告诉系统：我是哪个模块、内容在哪个目录
README.md                  # 谁负责、怎么写、出问题找谁
.github/workflows/vault-check.yml   # 每次 push 自动验货
vault/                     # 真正的 Obsidian 库
```

`vault.source.yaml` 长这样：

```yaml
module: daily          # 六个非 daily 模块换成 xiaozhi/weekly/lecturer/security/moderation/knowledge
kind: quote            # 只有 daily 要填：quote | news | job
owner: linxitie
branch: main
content_root: vault
schema_version: 1
publish_mode: auto
max_total_mb: 200
max_file_mb: 20
```

> 一个 `daily` 仓只认一个 `vault.source.yaml`，`kind` 是“这个仓主要写哪类”；同一仓里仍可放另外两类，系统按每篇 frontmatter 的 `kind` 分拣。

### 4.3 保护 `main`

在 GitHub 仓库 **Settings → Branches**：

- 不允许直接 push 到 `main`（至少要求 PR）。
- 要求 `vault-check` 通过才能合并。
- 不允许 force push。

> 免费私有仓库的保护能力有限；如果开不了，至少做到“写的人不提 PR，负责人合并”，并在群里说清楚。

### 4.4 给服务器一把“只读钥匙”

服务器要能拉私有仓库，但**不能改**。两种方式，默认用第一种：

| 方式 | 怎么做 | 注意 |
|---|---|---|
| HTTPS token（默认） | GitHub → Settings → Developer settings → Fine-grained tokens → 只勾这个仓库、`Contents: Read-only` | 一仓一 token；过期就换；只给运维 |
| SSH deploy key | 仓库 Settings → Deploy keys → Add，只读 | 学校出网封 22 端口时不好用 |

token 由管理员放在服务器 `/srv/liankao/secrets/vault-<module>.token`（容器内映射为 `/run/secrets/vault-<module>.token`），权限 600、属主 `1000:1000`；**不要**发群里、不要写进仓库、不要写进文档。

---

## 5. 把库拉到电脑，用 Obsidian 打开

### 5.1 第一次

```bash
git clone https://github.com/linxitie/liankao-vault-daily.git
cd liankao-vault-daily
```

> 其他库把 `daily` 换成 `xiaozhi`、`weekly`、`lecturer`、`security`、`moderation`、`knowledge`。

### 5.2 用 Obsidian 打开

1. 打开 Obsidian → 左下角 **打开其他库**。
2. 选 **打开文件夹作为库**。
3. 选仓库里的 **`vault/`** 文件夹（不是仓库根）。
4. 库名改成 `砺安题库-每日资讯`（其他库按 §3.2 的七个名字）。

### 5.3 建议设置

- 附件目录：`attachments`（当前笔记同级的 `attachments/`）。
- 新笔记默认位置：`00-收件箱`。
- 关掉“自动创建不存在的笔记”之外的奇怪插件；插件配置放 `vault/.obsidian/`，只提交 `app.json`、`community-plugins.json`，不提交 `workspace.json`、`cache`。

### 5.4 我已经有一个自己的库，怎么办？

**不用推倒重来，也别把你的库直接当生产源。** 按下面做一次“搬家”，之后它只是工作副本：

1. 先别改内容，告诉负责人：你有哪些模块、多少篇、最后改的时间、有没有别人给你的更新包。
2. 负责人从正仓库开一个 `import/你的名字/日期` 分支，把你的 `vault/` 内容拷进去，跑校验，列出重名/坏链接/缺 frontmatter 的地方。
3. 你和负责人一起处理冲突：同一个 `id` 以正仓库为准；同一篇不同名先列出来人工选；旧文件夹名登记成别名。
4. 合并后，用正仓库重新 clone 一份（或给现有目录加 `upstream` 后 `git pull --rebase`），以后每天只从正仓库拉更新。
5. 你原来的个人仓库改成只读归档，不再往里写；需要留历史就留着，不需要就 archive。

> 如果你不会 Git：把整个库打成 zip 给负责人，仍然走“导入分支 + 校验 + 合并”，**不要**让负责人直接覆盖生产目录。

---

## 6. 写一篇笔记（模板）

文件放到 `vault/01-待审核/20261210-公安联考报名-0001.md`：

```markdown
---
id: daily-job-20261210-0001
module: daily
kind: job
title: "2026 年公安联考报名时间"
status: pending
owner: linxitie
created: 2026-12-10
updated: 2026-12-10
region: 全国
agency: 公安部
deadline: 2026-12-20
tags: [招考, 公安联考]
---

# 2026 年公安联考报名时间

正文用 Markdown 写。图片放同级 `attachments/`：

![[20261210-公安联考报名-0001-img-01.png]]
```

### 6.1 必填字段

| 字段 | 说明 |
|---|---|
| `id` | 全局唯一，发布后不改；建议“模块-日期-序号”（daily 再带类别，如 `daily-news-...`） |
| `module` | 必须和仓库声明一致（七选一） |
| `kind` | **只有 `daily` 必填**：`quote` / `news` / `job`，且必须和所在子树一致 |
| `title` | 标题 |
| `status` | `draft` / `pending` / `published` / `rejected` / `archived` |
| `owner` | 你的 GitHub 用户名 |
| `created` / `updated` | 日期 |
| `tags` | 至少 1 个 |

各模块再加：

- 金句：`source`、`quote_date`
- 新闻：`source_url`、`published_at`、`region`
- 招考：`region`、`agency`、`deadline`
- 小智：`question`、`audience`、`answer_type`
- 周任务：`week`、`start_date`、`due_date`
- 讲师：`lesson_no`、`duration_min`、`slide_deck`
- 安全：`control_id`、`severity`、`check_freq`
- 审核：`policy_id`、`domain`、`severity`、`scope`
- 考点：`category`、`subject`

### 6.2 状态和目录必须对上

| `status` | 放在哪个目录 |
|---|---|
| `draft` | `00-收件箱` |
| `pending` | `01-待审核` |
| `published` | `02-已发布` |
| `rejected` | `03-已拒绝` |
| `archived` | `04-归档` |

对不上会被整批拒绝。**不要**让系统帮你自动搬；自己把文件移到对应目录再提交。

---

## 7. 每天怎么干活（五步）

```bash
# 1. 先拉最新，别在旧版本上写
git pull --rebase

# 2. 写笔记 / 改笔记（Obsidian 里操作）

# 3. 本地先验一遍（和服务器同一套规则）
python scripts/check_vault.py --root vault

# 4. 提交
git add vault
git commit -m "docs(daily/job): 新增 20261210 招考 1 条"

# 5. 推上去
git push
```

- 你是普通成员：不要直接推 `main`，开分支 → 提 PR → 等负责人合并。
- 你是模块负责人：也建议走 PR，至少让 CI 跑一遍。
- 推送被拒绝：先 `git pull --rebase`，解决冲突再推；**永远不要 `git push --force`**。

### 7.1 PR 怎么写

标题：`docs(<module>): 新增/修改 <一句话>`
内容：

```text
改了什么：
为什么改：
怎么验的：python scripts/check_vault.py --root vault 通过
涉及文件：
```

---

## 8. 服务器怎么收到

### 8.1 自动

- 服务器每 15 分钟跑一次同步。
- 流程：拉取 → 验货 → 暂存 → 原子切换 → 写审计。
- 验货不过：**整批拒绝**，上一版继续用；错误写进 `audit.jsonl`。

### 8.2 手动

```bash
deploy/ops.sh vault sync daily
deploy/ops.sh vault status daily
```

### 8.3 看结果

```bash
deploy/ops.sh vault status daily
```

会显示：最后成功的 commit、时间、文件数、当前版本、上一版。其他库把 `daily` 换成 `xiaozhi` 等模块 id。

### 8.4 坏了怎么退

```bash
deploy/ops.sh vault rollback daily          # 回到上一版
deploy/ops.sh vault rollback daily <sha>    # 回到指定版本
```

回滚只切“展柜”，不删历史版本。`daily` 回滚是三类一起回；只坏一类时，先修那一类文件再整体发，不做“单类回滚”（v1 不支持的明确边界）。

### 8.5 服务器上不了 GitHub 怎么办

用离线包：

```bash
# 你的电脑
deploy/ops.sh vault export daily
# 把 daily-bundle.tar.gz 发给运维，运维执行
deploy/ops.sh vault import daily-bundle.tar.gz
```

离线包也要验货，规则一模一样。

---

## 9. 徽章生成器怎么接

### 9.1 它是干什么的

徽章生成器是**独立软件**，在你自己电脑上跑：

1. 从题库系统拉“现有成就目录”。
2. 本地编辑徽章样式、生成预览图。
3. 导出 `badge-pack.json` + `previews/`。
4. 打成 zip，交给管理员导入。
5. 发坏了，下架该版本。

它**不直接连数据库**，也不往生产目录写文件。

**代码放哪**：生成器放你自己的 GitHub 仓库（或小组共用一个“正生成器仓”），**不要**放进题库主仓。主仓只提供 `badge-pack` 的 schema、接口、参考 CLI 和 mock 样例；你的生成器按契约调接口即可。服务端只存成品，不做图片渲染，不占你的服务器 GPU/CPU。

### 9.2 连接设置

在生成器里填：

| 项 | 值 |
|---|---|
| 服务器地址 | `https://你的域名` 或 `http://服务器IP:8080` |
| 登录 | 用管理员账号登录网页；导入接口走登录态，不需要额外令牌 |
| 操作人 | 你的名字/工号，写进审计 |

不要把令牌写进代码、配置文件、Git 仓库。

### 9.3 拉目录，拿到“对号”

先登录，拿到成就目录：

```http
GET /api/achievements
Authorization: Bearer <登录令牌>
```

每个成就里有 `achievement_id`、`name`、`category`、`condition_code`、`badge_tier`、`style_params`。

**出图要对的是 `condition_code`，不是 `achievement_id`。** 把 `badge_key` 直接填成 `condition_code`，系统就按这个键把图挂到成就上。

### 9.4 导出包

zip 里只要两样东西：

```
pack.json
assets/first_exam.png
```

`pack.json` 长这样：

```json
{
  "schema_version": 1,
  "pack_id": "badge-pack-20261210-01",
  "version": "1.0.0",
  "name": "2026 冬季徽章",
  "owner": "linxitie",
  "published_at": "2026-12-10T20:00:00+08:00",
  "badges": [
    {
      "badge_key": "first_exam",
      "name": "首次开考",
      "tier": "bronze",
      "image": "assets/first_exam.png"
    }
  ]
}
```

规矩：

- `pack_id` 只能小写字母、数字、点、下划线、短横线，2–64 位；`version` 必须是 `1.0.0` 这种三段式。同一个 `pack_id + version` 不能重复导入。
- `badge_key` 填成就的 `condition_code`，1–64 位，同包内不能重复。
- `tier` 只能是 `bronze / silver / gold / platinum / diamond`。
- 图片放 `assets/` 下，只收 PNG/WebP，单张 ≤ 10 MB；整个 zip ≤ 200 MB、≤ 1000 个文件。
- 建议 512×512、透明底；没做图的成就继续用原来的 CSS 形状/emoji，不会坏。

### 9.5 导入 → 下架 → 回退

```http
POST /api/admin/badge-packs/import
GET  /api/admin/badge-packs
POST /api/admin/badge-packs/{pack_id}/{version}/revoke
```

顺序和规矩：

1. `import` 用管理员登录态上传 zip（multipart 字段名 `file`）。服务端当场校验字段、路径、图片和重复版本；有错直接 400，整包不落库。
2. 校验通过就写 `badge_pack` 表并发布，前台立刻按 `badge_key` 显示新图。
3. 发坏了，`revoke` 下架该版本；前台自动回退到上一个已发布版本，没有图就回退 CSS/emoji。
4. 不允许覆盖同版本重发；改图请升 `version` 重新导入。

### 9.6 本地管理建议

- 生成器自己的工作目录：`badge-work/<pack_id>/`。
- 每次导入前把成品打成 zip 留底：`badge-pack-20261210-01.zip`。
- 导入记录写进生成器的“变更说明”，和 `pack_id + version` 对上。
- 下架不是删除，历史版本还在，方便回查。

---

## 10. 三本账怎么对齐

一次“完整发布”要有三样东西：

| 账本 | 看什么 | 在哪看 |
|---|---|---|
| 系统 | 代码 commit | `git rev-parse --short HEAD` |
| 知识库 | 每个模块的 commit | `ops.sh vault status <module>` |
| 徽章 | 当前 pack_id | 管理端“知识库中心 → 徽章包” |

统一发布清单：`/srv/liankao/releases/current.json`

```json
{
  "system_commit": "5cdb6118",
  "vaults": {"daily": "abc1234", "xiaozhi": "def5678"},
  "badge_pack": "badge-pack-20261210-01",
  "updated_at": "2026-12-10T20:00:00+08:00"
}
```

### 发布前检查（负责人）

- [ ] 系统代码测试通过，`gate_all --quick` 没有新增红灯
- [ ] 每个改过的知识库 `ops.sh vault status` 是 success（`daily` 看一次就包含三类）
- [ ] 四个新库即使还没业务接入，也至少 `status` 一次，确认版本可见
- [ ] 徽章 zip 已导入，管理端列表能看到新版本
- [ ] `ops.sh release status` 三项都有值
- [ ] 回滚命令知道怎么敲

### 日常节奏

| 频率 | 做什么 |
|---|---|
| 每天 | 成员写、推；服务器 15 分钟自动同步 |
| 每周 | 负责人看一次 `audit.jsonl` 和失败记录 |
| 每月 | 做一次回滚演练（挑一个库，回上一版再切回来） |
| 每次发布 | 更新 `current.json`，在群里发“系统/知识库/徽章”三个版本号 |

---

## 11. 十条红线

1. **不要**直接改服务器 `/srv/liankao` 里的文件；只改仓库。
2. **不要**把 token、密码、私钥提交到 Git。
3. **不要** `git push --force`，不要改写已发布的历史。
4. **不要**两个仓库同时声明同一个 `module`。
5. **不要**把可执行文件、压缩包、符号链接放进 Vault。
6. **不要**让单文件超过 20 MB、仓库超过 200 MB。
7. **不要**删超过 30% 或 50 个文件还指望自动发布（会转人工）。
8. **不要**在 `02-已发布` 里大改内容；要改先回 `01-待审核`。
9. **不要**让徽章生成器直连数据库或写生产目录。
10. **不要**绕过管理端直接往 `badge-packs` 目录塞文件；导入接口会整包校验。

---

## 12. 出问题怎么办

| 现象 | 先看什么 | 怎么办 |
|---|---|---|
| Obsidian 里出现 `conflict` 文件 | 两个人改了同一篇 | 留正确内容，删冲突文件，重新提交 |
| push 被拒绝 | 远端有新提交 | `git pull --rebase`，解决冲突再推；不要 force |
| CI 红了 | Actions 日志 | 按报错改文件；本地先跑 `check_vault.py` |
| 系统没更新 | `ops.sh vault status <module>` | 看最后成功时间、audit 错误；token 是否过期 |
| 图片不显示 | 路径、大小写、扩展名 | 用相对路径 `attachments/xxx.png`；不要绝对路径 |
| 整批被拒绝 | `audit.jsonl` 的文件级错误 | 一次改一个错，重新提交；上一版仍在用 |
| 两个仓库抢一个模块 | 预检报“duplicate module” | 只留一个正仓库；另一个改 `manual_approve` 或归档 |
| 徽章导入失败 | 接口 400 的 `detail` | 按错误改 `pack.json`、图片、重复版本 |
| 徽章图不显示 | 浏览器 Network 里的 `/api/badge-packs/assets/...` | 200 才正常；没图或已下架会回退 CSS/emoji |
| 回滚后还是新的 | 浏览器缓存 | 硬刷新；确认 `current` 软链接指向 |

---

## 13. 命令小抄

```bash
# 本地
git pull --rebase
python scripts/check_vault.py --root vault
git add vault && git commit -m "docs(daily/job): ..."
git push

# 服务器
deploy/ops.sh vault sync daily
deploy/ops.sh vault status daily
deploy/ops.sh vault rollback daily
deploy/ops.sh vault export daily
deploy/ops.sh vault import daily-bundle.tar.gz

# 发布
deploy/ops.sh release status
python -m deploy.vault.badge_cli validate badge-work/<pack_id>
# 徽章导入/下架走管理端“徽章包”页，不再单独敲命令
```

---

## 14. 找谁

| 事 | 找谁 |
|---|---|
| 仓库权限、token | 运维/模块负责人 |
| 内容对不对 | 模块负责人 |
| 同步报错 | 运维（带 `audit.jsonl` 最后一行） |
| 徽章包格式 | 徽章生成器开发者 |
| 系统版本/发布 | 项目负责人 |

---

> 记住：**你只管写好自己的库；能不能上架，由规则说了算。** 规则清楚，大家就不用互相等。
