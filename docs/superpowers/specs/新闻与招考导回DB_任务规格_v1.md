# 新闻与招考导回 DB — 任务规格 v1

> 日期：2026-12-12 ｜ 状态：**已立项，待排期实施** ｜ 来源：P2 验收报告 §9 待办 3
> 依据：`docs/superpowers/specs/P2连接系统_改动清单与diff_v1.md` §4-1（本次 P2 只做金句导回）

## 1. 背景与问题

P2 已完成内容仓同步链路：`vault_sync.py pull` → `git pull --rebase` → 金句导回 DB → push。

但导回 DB **只覆盖了金句**（`vault_import_service.py`，仅 upsert `essay_quote`）。新闻、招考两类目前是**单向**的：

| 方向 | 金句 | 新闻 | 招考 |
|---|---|---|---|
| DB → Vault（导出写盘） | ✅ | ✅ `news_obsidian_export.py` | ✅ `recruitment_obsidian_export.py` |
| Vault → DB（导回） | ✅ | ❌ **缺口** | ❌ **缺口** |

**后果**：人工在 GitHub/Obsidian 里修改新闻或招考的 md 卡片后，`git pull` 能把文件拉下来，但改动不会写回数据库，前端展示的仍是 DB 旧数据——人工编辑等于白改。

## 2. 目标

为新闻、招考各实现一个导回服务，接入 `vault_sync.py pull` 阶段，使三类内容都具备双向同步能力。

## 3. 有利条件（实测）

1. **文件名即主键**：
   - 新闻卡片名 `news_{news_id:06d}.md`（`news_obsidian_export.py:20`）
   - 招考卡片名 `job_{recruitment_id:06d}.md`（`recruitment_obsidian_export.py:15`）
   - 导回时从文件名正则解析出主键即可定位 DB 记录，**不需要金句那种内容哈希去重**，幂等简单。
2. **frontmatter 有状态字段**：新闻 `status: {review_status}`、招考 `status: {parse_status}`，可映射回 `review_status` / `parse_status`。
2. 现有写盘格式稳定（frontmatter + 正文），解析边界清晰（`---` 包裹的头部）。

## 4. 范围

### 2.1 在范围内

- 新增 `backend/app/services/news_vault_import_service.py`：扫描 `news/01-待审核/`，解析卡片 → upsert `NewsArticle`
- 新增 `backend/app/services/recruitment_vault_import_service.py`：扫描 `recruitment/01-待审核/`，upsert `RecruitmentInfo`
- 修改 `backend/scripts/vault_sync.py`：`pull_apply()` 中依次调用三个导回（金句→新闻→招考），任一失败 best-effort 记日志不中断
- 增加 CLI 开关 `--no-import-news` / `--no-import-jobs`（便于单独关闭某类）
- 更新 P2 验收报告与运维手册，移除"导回仅金句"的边界说明

### 2.2 不在范围内

- 改导出服务（DB → Vault）的写盘格式
- 改审核 API、Vault 目录结构、前端
- 图片资源处理（新闻图片仍外置，导回只处理 md 正文）
- 站内告警（本任务确认保持日志告警，见 §5）

## 5. 技术方案要点

1. **主键解析**：文件名正则 `^news_(\d{6})\.md$` / `^job_(\d{6})\.md$` → 解析出 `news_id` / `recruitment_id`；解析失败的卡片跳过并记 warning，不猜测。
2. **字段映射**（从 frontmatter 读，只导回"人工可编辑"字段，不覆盖系统字段）：
   - 新闻：`title` / `summary` / `category` / `ai_summary`、`review_status`（status 字段）
   - 招考：`title` / `organization` / `requirements` / `content`、`parse_status`
   - **不写回**：`ai_*`、`*_hash`、`read_count`、`view_count`、时间戳、AI 状态——这些是系统字段，人工编辑不应覆盖
3. **幂等**：按主键查记录，正文/字段无变化则跳过；有变化才 update，避免每 5 分钟刷全表（金句导回 `updated=476` 是幂等更新的先例，但新闻/招考量级与频率不同，需评估写入压力）。
   - 建议加 content_hash 比对，仅变化时写库，降低 WAL 压力。
2. **审核联动**：卡片的 `status` 若在 Vault 被改为 `published`/`rejected`，是否允许直接改 DB 的 `review_status`？**建议不允许**——审核必须走 API 留痕（`*_review_log`），导回只同步正文字段与元数据，状态变更强制走原审核 API。此项需在实现时明确拒绝 frontmatter 里的 status 直接改库，防止绕过审核留痕。
3. **文件锁复用**：沿用 `vault_sync.py` 现有 `.git/vault_sync.lock`，三类导回在同一把锁内串行，不新增锁。
4. **失败隔离**：新闻/招考导回失败不能拖垮金句导回——三类各自 try/except，单类失败只记日志、不影响其他类与 push。

## 6. 验收标准

- [ ] `vault_sync.py pull` 后，人工在 GitHub 改的新闻/招考 md 内容能反映到 DB 对应记录
- 导回按主键幂等：连续跑两次，第二次 0 更新
- 状态字段（`review_status` / `parse_status`）**不被导回覆盖**（保留 DB 为状态真源，避免绕过审核流）
- 文件名无法解析出主键的卡片：跳过并写日志，不报错中断
- 导回失败不阻断 git pull/push（best-effort，与金句导回一致）
- 有单元测试覆盖：正常 upsert / 幂等 / 非法文件名 / 状态字段保护
- `vault_sync doctor` 扩展显示全部三类的导回健康状况

## 7. 风险与约束

1. **状态真源冲突**：DB 的 `review_status`/`parse_status` 是审核流产出，Vault 的 frontmatter `status` 是导出快照。若允许反向覆盖会绕过审核留痕——**任务规格明确禁止反向写状态字段**。
2. **首次导回的影响面**：现有 Vault 里历史卡片可能与实际 DB 状态有偏差，首次全量导回前需 dry-run 报告差异条数，人工确认后才 `--apply`。
3. **图片**：新闻卡片引用 `uploads/news_images/*`（226 MB），这些图片外置不入库；导回时**不处理图片**，仅文本字段。
4. **招考拒绝卡片缺口**：已知 `sync_job_review` 对 17 条 rejected 未落盘（P2 验收报告记录），导回任务应顺带核查但不强求修复。
5. **红线**：不改 API 路径（R11）、不动 `.vtj/`/`题库/`/`backend/app/static/`；commit/push 需逐项批准（R13）。

## 8. 实施建议

- 新增 `backend/app/services/news_vault_import.py`、`recruitment_vault_import.py`，各自提供 `import_news(db, vault, apply)` / `import_jobs(db, vault, apply)`
- 在 `vault_sync.py:import_quotes_to_db` 旁新增两个对称函数，`pull_apply` 里按"金句→新闻→招考"顺序调用，各自 best-effort
- 参考 `vault_import_service.py` 的 report 结构（`scanned/inserted/updated/error`），不重复造轮子
- dry-run 先行：`--no-import` 参数已支持只拉不导；建议新增 `--dry-import` 只报告不写

## 9. 关联决策（2026-12-12）

- **站内告警接收人**：本轮明确**保持现状**——同步冲突/失败只写 `li-an-content-vault/99-系统/sync.log`，不接入站内通知。若后续要加，需先指定接收人 user_id 或角色。
