-- 每日新闻2.0 Step1 回滚
-- 仅删除本次新增的新闻2.0字段和索引，不触碰历史正文、摘要或审核状态。
-- 执行前先确认没有其他新功能依赖这些字段。

DROP INDEX IF EXISTS idx_news_region;
DROP INDEX IF EXISTS idx_news_business_category;
ALTER TABLE news_article DROP COLUMN read_count;
ALTER TABLE news_article DROP COLUMN region_level;
ALTER TABLE news_article DROP COLUMN region;
ALTER TABLE news_article DROP COLUMN business_category;
