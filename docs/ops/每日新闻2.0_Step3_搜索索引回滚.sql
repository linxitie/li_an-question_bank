-- 每日新闻2.0 Step3 回滚：只删除新搜索索引，不影响新闻数据
DROP TRIGGER IF EXISTS news_fts_2_0_au;
DROP TRIGGER IF EXISTS news_fts_2_0_ad;
DROP TRIGGER IF EXISTS news_fts_2_0_ai;
DROP TABLE IF EXISTS news_fts_2_0;
