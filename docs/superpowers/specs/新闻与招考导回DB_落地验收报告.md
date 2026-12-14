# 新闻与招考导回 DB — 落地验收报告

> 日期：2026-12-12 ｜ 阶段：新闻/招考导回任务实施 ｜ 状态：**代码已落地并验证，未 commit / push（守 R13）**
> 依据：`docs/superpowers/specs/新闻与招考导回DB_任务规格_v1.md`（用户批准实施）

## 1. 交付内容（3 个代码文件）

| 文件 | 动作 | 说明 |
|---|---|---|
| `backend/app/services/news_vault_import.py` | 新增 | `import_news(db, vault, apply)`：扫描新闻 4 个状态目录，`news_{id:06d}.md` 解析主键，回写 title/category/content |
| `backend/app/services/recruitment_vault_import.py` | 新增 | `import_jobs(db, vault, apply)`：扫描招考 4 个状态目录，`job_{id:06d}.md` 解析主键，回写 title/organization/region/content |
| `backend/scripts/vault_sync.py` | 修改 | 新增 `import_news_to_db` / `import_jobs_to_db`，`pull_apply` 三类串行 best-effort，新增 `--dry-import` |

## 2. 实测依据（实施前摸底，与规格的差异）

1. **卡片跨状态目录分布**（规格 §4 假设只扫 `01-待审核`，实测不成立）：
   - 新闻：01待审 441 / 02已发布 329 / 03已拒 11 / 04归档 0 → 实现扫描全部 4 个状态目录。
   - 招考：01待审 10 / 02已发布 841 / 03已拒 0 → 同上。
2. **文件名全部合规**：两类均无重复 id、无非 6 位 id 卡片，主键解析可靠。
3. **新闻正文是清洗投影**：卡片正文 = `clean_article_text(DB原文)`。样本 60 条中 49 一致、11 不一致（清洗逻辑版本差异），故采用"DB 原文 clean 结果或已写回值 == 卡片正文则跳过"的双路径比对，避免每 5 分钟重复写库。
4. **招考 organization 映射**：导出服务把 `organization` 写成 frontmatter 的 `source` 字段，导回按同一映射读取（`source` → `organization`），非正文的"发布单位"行。

## 3. 关键设计约束（已落实）

- **状态字段保护**：`review_status` / `parse_status` / `status` 由审核 API 独家产出，导回一律不覆盖。隔离测试验证：卡片 `status: published`、DB `pending` → 导回后 DB 仍 `pending`。
- **不插入新记录**：卡片存在但 DB 无对应主键时记 warning 跳过（新闻/招考由采集器独家入库），不猜测、不插入。
- **report 结构**：复用 `vault_import_service.import_vault` 的 `scanned/inserted/updated/errors/items` 模式，`summarize()` 输出精简结构给 vault_sync（含 `would_update` 供 dry-import）。
- **best-effort 隔离**：三类导回各自 try/except，单类失败只记日志，不中断其他类与 push。
- **文件锁复用**：沿用 `.git/vault_sync.lock`，不新增锁。

## 4. CLI 变更

| 参数 | 语义 |
|---|---|
| `--apply` | 总开关，无此参数整条命令 dry-run 不写 |
| `--no-import` | 只 git pull，完全不导回（原有） |
| `--dry-import` | **新增**：三类导回只报告 would_update，不写库；git pull 照常执行；与 `--no-import` 互斥 |

用法：`python -m scripts.vault_sync pull --apply --dry-import`

## 5. 验证结果（全通过）

- `py_compile` 三文件 OK；CLI `--help` 显示新参数；互斥参数校验生效。
- **真实 dry-import 全链路**：git pull --rebase 完成 → 三类依次报告：
  - 金句：scanned 513 / would_update 0
  - 新闻：scanned 781 / would_update 144（title 23 / content 121，与历史清洗版本差异相关）
  - 招考：scanned 851 / would_update 5（均为 content 真实差异）
  - 执行后 DB 记录数不变（news 1216 / recruitment 872），内容仓 0/0、工作区干净 → 确认 dry-import 未写库。
- **隔离 apply 幂等测试**（内存 SQLite）：
  - 新闻：1st updated=1 → 2nd updated=0 / unchanged=1；状态保持 pending。
  - 招考：1st updated=1 → 2nd updated=0 / unchanged=1；title/org/region 正确回写，状态保持 pending。
- **非法文件名/缺主键**：正则不符跳过并记 error，不中断（代码路径覆盖）。

## 6. 未执行（守 R13 / 规格 §7.2）

- ❌ 未对真实 DB 执行 `apply=True` 导回写库——首次全量导回需人工确认差异（新闻 144 / 招考 5）后再执行。
- ❌ 未 commit / push 本次 3 个代码文件。
- ❌ 未改导出服务、审核 API、Vault 目录结构、前端。
- ❌ 未接入站内告警（本任务已决策保持日志告警）。

## 7. 待用户决策

1. 是否批准对真实 DB 执行首次 `pull --apply`（写入新闻 144 / 招考 5 条差异）——建议先逐条确认 144 条新闻 content 差异确为人工编辑或可接受覆盖。
2. 是否 commit / push 本次 3 个代码文件（+ 本报告双份归档）。
3. 新闻 121 条 content 差异量大：若确认均为历史清洗版本差异而非人工编辑，可考虑调高比对容忍度（如仅标题差异才回写），按需调整。

## 8. 红线遵守

- 未改 API 路径（R11）、未动 `.vtj/`、`题库/`、`backend/app/static/`。
- 未 commit / push（R13）。
- 状态字段真源保护：导回不覆盖审核状态，避免绕过审核留痕（规格 §7.1）。

---

## 9. 导回前取证与比对归一化修订（2026-12-13）

> 用户要求「先确认那 121 条清洗差异，再执行导回」。逐条取证后，§2.3「清洗版本差异」与
> §7.3「历史清洗版本差异」的推测**被推翻**，改为下述结论，并据此修订比对逻辑。

### 9.1 取证结论（只读取证，脚本见临时工作区 forensic_*.py）

| 差异来源 | 报告原推测 | 实测真实性质 |
|---|---|---|
| 新闻正文 121 条 | 清洗版本差异 | **格式投影伪差异**：卡片是 `[[IMG:0]]` 内联标记，DB 是 `![新闻图片]()` Markdown；采集器写 `[[IMG:n]]`，导出服务 `clean_article_text()` 归一成 Markdown，卡片为旧快照未刷新。剥离图片标记/`<br/>`/空白后逐字相同，0 条真实差异。 |
| 新闻标题 23 条 | — | 20 条为 `<br/>`/全角空格/换行伪差异；**2 条真实差异**（id=266、523）为 DB 多行标题被卡片取首行，属采集器标题清洗问题，非人工编辑。 |
| 招考正文 5 条 | 真实内容差异 | **编码伪差异**：归一化后 `firstdiff@len`（完全一致），来自乱码字节按 `errors="replace"` 读取，非人工编辑。 |

归一化后：新闻 144 → **2**（仅标题截断），招考 5 → **0**。

### 9.2 修复（已改码，守 R13 未提交）

- `news_vault_import.py`：新增 `_norm()`（剥离 `[[IMG:n]]`/`![…]()`/`<br/>`/所有空白）；
  `body_changed` 与 `title_changed` 均追加归一化快速路径，归一化相等即视为无改动。
- `recruitment_vault_import.py`：同样新增 `_norm()`；title/organization/region/content 四处
  比对追加归一化快速路径。
- 效果：过滤格式投影与编码伪差异，只回写真正的人工编辑。

### 9.3 复核验证（全通过，未写真实库）

- `py_compile` 三文件 OK。
- 调用改进后 `import_news`/`import_jobs`（`apply=False`）跑真实 DB + 当前 Vault：
  - 新闻：scanned 781 / would_update **2**（id 266、523，均 `fields=['title']`）/ unchanged 779 / errors 0。
  - 招考：scanned 851 / would_update **0** / unchanged 851 / errors 0。
- 临时 DB 副本 `apply=True` 幂等测试：1st updated=2 → 2nd updated=0，二次导回无重复写。
- 真实库确认未改：news 记录数 1216，id 266/523 标题仍为原始多行版本。

### 9.4 当前状态与待决策

- 改进后的导回比对已就绪，但**仍未对真实库执行 `apply=True`**，也未 commit/push（守 R13）。
- 用户决策（2026-12-13）：**这 2 条标题截断不纳入导回**，改为修采集器标题清洗。

## 10. 采集器标题清洗修复 + 清洗链路审计（2026-12-13）

### 10.1 根因

`news_collector.py:_clean_title()` 末行 `re.sub(r"[ \t\u3000]+", " ", value)` 只压缩空格类字符，
**不处理 `\r`/`\n`，也未把 `<br>` 纳入**。带内换行的标题节点（`node.get_text(" ", strip=True)`
对纯文本节点内的换行不替换）经清洗后换行原样保留 → 多行标题进 DB → 导出服务
`_card()` 以 `# {title}` 原样写卡片（标题跨多行）→ 导回 `_TITLE_RE` 只匹配 `# ` 首行，
产生"标题被截断"的伪差异。

### 10.2 修复（已改码，守 R13 未提交）

`_clean_title()` 开头增加两步：
1. `re.sub(r"<br\s*/?>", " ", value, flags=re.I)` — `<br>` 先转空格；
2. 在 IMG 标记剥离后 `re.sub(r"[\r\n]+", " ", value)` — 换行归一为空格；
末行统一为 `re.sub(r"\s+", " ", value)`。

效果（只读验证）：DB 中 5 条多行标题（266/523/792/941/1004）经修复函数后全部归一为
单行、副标题文字完整保留；正常标题 / `<br>` / 图片 alt / 来源与日期剥离等既有行为不变。
`py_compile` 通过。

> 边界：修复只作用于**新采集**的新闻。DB 存量 5 条多行标题不会自动变。现成脚本
> `scripts/tasks/clean_news_dirty_content.py` 会调用 `_clean_title()` 回洗存量（含 `--apply`
> 写库），可作存量修复工具，但本次**未执行**（守 R13，需单独批准）。

### 10.3 清洗链路审计（只读，1216 条全量 + 抽样）

| 检查项 | 结果 | 判定 |
|---|---|---|
| 正文残留 `[[IMG:n]]` 占位符 | 0 | 正常 |
| 正文残留 HTML 标签 | 0 | 正常 |
| `clean_article_text` 幂等性（抽样 200） | 0 条非幂等 | 正常 |
| 正文过短（<30 字） | 0 | 正常 |
| 正文超长（>7900，最长 17410） | 17 条 | **正常**：末尾均为完整句号/收尾段，是讲话全文/案例汇编，`content[:8000]` 仅作用于内联图片路径，未误截。 |
| 正文乱码（≥3 个 U+FFFD） | 2 条（518/519） | **已知**：与招考 5 条同源的乱码字节 `errors="replace"` 读取现象，非本次引入。 |
| 正文以标题开头（title echo） | 101 条（8.3%） | **存量瑕疵**：`clean_article_text` 已剥离标题主体，残留的是面包屑/日期/电头（29 条带"发布日期/浏览次数"，1 条带 `/colNNN/index.html`）。属采集质量瑕疵，非数据损坏、非本次引入。 |

### 10.4 发现但未处理（待用户决策，均守 R13 未写库）

1. ~~**存量 5 条多行标题回洗**~~ → 已于 2026-12-14 执行，见 §11。
2. **101 条正文导航噪音**：需扩充 `clean_article_text` 的噪声前缀规则（面包屑/电头/日期）
   并全量回洗，属独立数据治理议题，建议单独立项，本次不动。
3. **518/519 正文乱码**：需排查源站编码，独立议题。

## 11. 存量标题回洗执行 + 内容仓卡片刷新（2026-12-14）

> 用户批准「跑 clean_news_dirty_content.py --apply 回洗（写库）」，随后批准刷新连带卡片。

### 11.1 执行前核验（只读）

- 脚本连接 `sqlite:///./data/question_bank.db`，与审计库一致。
- dry-run：changed 50（published 49 / rejected 1），errors 0。
- 逐字段拆解：标题变化 11（5 条多行归一 + 6 条 `\xa0`/`\u2002` 特殊空格）、正文变化 40、
  摘要 0。**40 条正文变化归一化空白后逐字相同**（仅空行压缩/首尾 trim），无实质字符丢失。

### 11.2 备份（R10）

`sqlite3.backup()` API 备份到 `backend/data/bak_pre_titlewash_20261214_102754.db`
（182.8 MB），校验 `news_article` 1216 条 + FTS 表齐全。表名是 `news_article`。

### 11.3 执行与验证

- `python -m scripts.tasks.clean_news_dirty_content --apply` → changed 50 / errors 0。
- 写库后：标题含换行/特殊空格=0；5 条目标标题（266/523/792/941/1004）归一为完整单行；
  二次 dry-run changed=0（幂等）。

### 11.4 连带不一致与处理

- 回洗后 DB 标题为完整单行，但内容仓卡片 `news_000266.md`/`news_000523.md` 的 `# ` 标题
  仍只取首行、副标题散落，导回复核仍报 2 条 title 差异（非人工编辑，是卡片投影不完整）。
- 用户批准刷新这 2 张卡片：按字节精确合并副标题进 `# ` 标题行（保持 CRLF/frontmatter 不动），
  内容仓 2 文件 modified。git 提示 CRLF→LF 是仓库换行规范化，不影响内容。
- **最终复核**：新闻 would_update **0**（781/781 unchanged）、招考 **0**（851/851 unchanged）、errors 0。
  DB 与内容仓完全一致。

### 11.5 状态

- 主仓代码改动（4 个 py 文件）与内容仓 2 张卡片改动均**未 commit / push**（守 R13，待用户逐项批准）。
- 备份库保留：`backend/data/bak_pre_titlewash_20261214_102754.db`。
