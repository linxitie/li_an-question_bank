-- 每日新闻2.0 Step5 回滚：删除个人金句表
-- 警告：会删除用户已保存的个人金句，只能在新功能未上线或已确认无数据时执行。
DROP INDEX IF EXISTS idx_news_id_quote_clip;
DROP INDEX IF EXISTS idx_user_id_quote_clip;
DROP TABLE IF EXISTS user_quote_clip;
