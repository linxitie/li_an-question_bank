-- 考试日历个人收藏表
--
-- 背景：考试日历（exam_calendar）此前无任何用户收藏能力，
-- 用户无法标记关注的考试，截止提醒任务也缺少数据源。
-- 本表参照 news_favorite / quote_favorite 的结构，
-- 以 (user_id, exam_id) 唯一约束防止重复收藏。
--
-- 说明：exam_id 对应 exam_calendar.event_id（Integer）。
-- 重复执行安全（IF NOT EXISTS）。

CREATE TABLE IF NOT EXISTS exam_favorite (
    fav_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     BIGINT NOT NULL REFERENCES sys_user(user_id),
    exam_id     INTEGER NOT NULL REFERENCES exam_calendar(event_id),
    create_time DATETIME,  -- 由 ORM 层 default=datetime.now 填充（与 news_favorite 一致）
    UNIQUE (user_id, exam_id)
);

CREATE INDEX IF NOT EXISTS idx_user_exam_fav ON exam_favorite(user_id);
CREATE INDEX IF NOT EXISTS idx_exam_fav_exam ON exam_favorite(exam_id);
