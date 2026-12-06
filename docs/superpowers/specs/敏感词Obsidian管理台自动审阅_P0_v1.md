# 敏感词 Obsidian 管理台自动审阅（P0）v1

> 日期：2026-12-06  
> 状态：**已实施并已重启验证**（2026-12-06，`/health` 200）  
> 范围：把管理台待审提案/判定导出到用户 Obsidian，并在勾选后自动导入；**不含**论坛新词自动发现。

## 1. 目标与边界

P0 解决两件事：

1. 管理台的待审提案/判定自动出现在用户的 Obsidian 里（不用去仓库 `docs/knowledge-vault` 找）。
2. 用户在 Obsidian 勾选「通过 / 拒绝 / 确认违规 / 误判」后，后端自动导入，不用再点管理台「导入审阅」。

P0 **不做**：

- 不自动从论坛文本提取新敏感词（这是 P1，需要候选词生成器）。
- 不自动勾选/自动通过；保留人工审核，防止恶意用户污染词库。
- 不把通过后的词自动写回 YAML（跨设备词表同步是 P0.5，后续可加）。

## 2. 配置

`backend/.env`：

    CONTENT_GUARD_VAULT=D:\个人知识库\AI舆情审核知识库\AI舆情审核知识库\管理台待审
    CONTENT_GUARD_AUTO_IMPORT=true
    CONTENT_GUARD_AUTO_IMPORT_MINUTES=3

- `CONTENT_GUARD_VAULT`：待审队列在 Obsidian 里的目录；为空时回退到仓库 `docs/knowledge-vault/敏感词治理`。
- `CONTENT_GUARD_AUTO_IMPORT`：是否自动导入勾选结果。
- `CONTENT_GUARD_AUTO_IMPORT_MINUTES`：自动导入间隔（分钟，1–59）。

## 3. 实现

| 文件 | 改动 |
|---|---|
| `backend/app/core/config.py` | 新增三个配置项 |
| `backend/app/services/content_guard/obsidian.py` | `default_vault` 读 settings；新增 `export_review_queue`（只导出待审队列）与 `auto_sync`（导出 + 自动导入） |
| `backend/app/services/scheduler.py` | 新增 `obsidian_review_auto_sync` 任务，按配置间隔执行 |
| `backend/tests/test_content_guard.py` | 新增“队列只导出待审文件 / 勾选后自动落词 / settings 路径”测试 |

流程：

    管理台待审提案/判定
            ↓ export_review_queue（每 3 分钟）
    Obsidian「管理台待审/00-待审队列」
            ↓ 人工勾选「通过 / 拒绝」
    auto_sync → import_reviews
            ↓
    cg_proposal 状态更新 / cg_term 落库
            ↓
    论坛新帖、新评论、重新编辑内容打码

## 4. 实测

- 首次同步导出 **218 个待审提案 + 27 个待审判定 = 246 个文件** 到：
  `D:\个人知识库\AI舆情审核知识库\AI舆情审核知识库\管理台待审`
- 自动导入扫描 245 个文件，`processed=0`、`skipped=245`（尚未勾选，符合预期）。
- 单元测试：`tests/test_content_guard.py` **24 passed**。
- 手动勾选后自动落词由 `test_export_review_queue_only_and_auto_import` 覆盖。

## 5. 使用

1. Obsidian 打开内层 vault：`D:\个人知识库\AI舆情审核知识库\AI舆情审核知识库`。
2. 找到 `管理台待审/00-待审队列`。
3. 打开一个提案/判定文件，只勾选一项（不要同时勾两项）。
4. 保存；最多 3 分钟自动导入。
5. 处理完的文件自动移到 `管理台待审/07-归档/YYYY-MM`。

## 6. 注意与回滚

- 审核队列文件是**生成物**，建议在 vault 的 `.gitignore` 里忽略 `管理台待审/`；需要跨设备审核时再取消忽略。
- 自动导入只对**本机数据库**生效；跨设备词表同步仍需词表 YAML/快照（P0.5）。
- 关闭自动导入：`CONTENT_GUARD_AUTO_IMPORT=false`，重启后端；手动导入按钮仍可用。
- 回滚代码：还原上述四个文件；删除 `管理台待审` 不影响数据库。
