-- 收藏卡指标：阅读时长与笔记数（2026-11-29）
-- 说明：仅新增列，不重建表；默认 0，旧数据由 migrate_favorite_card_metrics.py 回填。

ALTER TABLE news_read ADD COLUMN reading_seconds INTEGER NOT NULL DEFAULT 0;
ALTER TABLE favorite_question ADD COLUMN reading_seconds INTEGER NOT NULL DEFAULT 0;
ALTER TABLE favorite_question ADD COLUMN note_count INTEGER NOT NULL DEFAULT 0;
ALTER TABLE news_favorite ADD COLUMN reading_seconds INTEGER NOT NULL DEFAULT 0;
ALTER TABLE news_favorite ADD COLUMN note_count INTEGER NOT NULL DEFAULT 0;
