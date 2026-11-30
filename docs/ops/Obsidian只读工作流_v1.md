# Obsidian 只读知识库工作流 v1

> 方案 A：管理员端是唯一审核/发布入口；Obsidian 是只读知识库与归档投影。

## 数据流

```text
自动抓取
  → 数据库
  → AI 摘要 worker
  → 管理员端审核中心
  → 学生端发布
  → 单向导出/移动 Obsidian
```

Obsidian **不会**再回写审核状态。

## 三个独立 Vault

```text
每日金句知识库
backend/content_hub_vault
招考信息知识库
```

另有一个只读汇总：

```text
系统总览知识库
```

## 管理员端审核后的文件位置

### 新闻

```text
01-待审核/YYYY-MM-DD/news_XXXXXX.md
02-已发布/YYYY-MM-DD/news_XXXXXX.md
03-已拒绝/YYYY-MM-DD/news_XXXXXX.md
```

### 金句

```text
01-待审核/q_XXXXXX.md
02-已发布/q_XXXXXX.md
03-已拒绝/q_XXXXXX.md
```

### 招考

```text
01-待审核/job_XXXXXX.md
02-已发布/job_XXXXXX.md
03-已拒绝/job_XXXXXX.md
```

## 已移除的旧入口

```text
backend/app/services/news_obsidian_sync.py
backend/app/services/obsidian_sync.py 的审核回写函数
backend/scripts/news/sync_review.py
backend/scripts/content_hub/sync_review.py
```

保留：

```text
backend/app/services/obsidian_sync.py 仅保留 parse_note()
```

## 历史对账

只处理生命周期目录：

```powershell
cd D:\砺安题库\li_an-question_bank\backend

.\.venv\Scripts\python.exe -m scripts.tasks.reconcile_obsidian_reviews
.\.venv\Scripts\python.exe -m scripts.tasks.reconcile_obsidian_reviews --apply
```

脚本只移动/清理 Obsidian 文件，不修改数据库。

## 当前已知缺口

```text
新闻缺失卡片：95
招考缺失卡片：15
```

缺失卡片不代表内容丢失；它们在数据库中仍存在，只是此前没有导出 Markdown。后续可补导出。

## 运维注意

- 不要在 Obsidian 中用勾选框审核；
- 审核统一到管理员端 `/admin/review`；
- Obsidian 文件可改名/移动，但不会再影响数据库状态；
- 所有状态以数据库为准。
