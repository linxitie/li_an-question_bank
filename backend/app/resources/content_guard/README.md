# 便携敏感词快照

本目录的 lexicon_snapshot.json 是当前设备 cg_* 词库的只读快照，用于让其他设备在没有 backend/data/example_db.sqlite 的情况下，启动时也能获得同一套敏感词。

- 快照来源：backend/data/example_db.sqlite（本机实际库）
- 当前数量：271 词条 / 47 同音变体 / 11 政策
- 导入入口：app.services.content_guard.snapshot.import_snapshot
- 启动链路：ensure_content_guard_schema → seed_defaults → import_snapshot
- 导入策略：只补缺失，不覆盖已有 normalized 词条/变体；导入后由 seed_defaults 统一 bump/reload DFA。

## 更新快照

在本机词库变更并通过人工审核后，重新从 example_db.sqlite 导出同结构 JSON，覆盖本文件并提交。不要直接手改 JSON。
