-- 2026-11-30 招考收藏 + 考试日历截止提醒
-- 说明：迁移脚本 apply.py 使用白名单，本文件需手工执行（见工作日志）。

CREATE TABLE IF NOT EXISTS recruitment_favorite (
    fav_id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id BIGINT NOT NULL REFERENCES sys_user(user_id),
    job_id INTEGER NOT NULL REFERENCES recruitment_info(recruitment_id),
    create_time DATETIME
);
CREATE INDEX IF NOT EXISTS idx_user_recruitment_fav ON recruitment_favorite(user_id);
CREATE INDEX IF NOT EXISTS idx_recruitment_fav_job ON recruitment_favorite(job_id);
CREATE UNIQUE INDEX IF NOT EXISTS uq_user_recruitment_fav ON recruitment_favorite(user_id, job_id);

CREATE TABLE IF NOT EXISTS exam_reminder (
    reminder_id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id BIGINT NOT NULL REFERENCES sys_user(user_id),
    exam_id INTEGER NOT NULL REFERENCES exam_calendar(event_id),
    node_type VARCHAR(30) NOT NULL DEFAULT 'registration_end',
    remind_at DATETIME NOT NULL,
    sent_at DATETIME,
    channel VARCHAR(20) DEFAULT 'notification',
    status VARCHAR(20) DEFAULT 'pending',
    created_at DATETIME
);
CREATE INDEX IF NOT EXISTS idx_exam_reminder_due ON exam_reminder(remind_at, status);
CREATE UNIQUE INDEX IF NOT EXISTS uq_exam_reminder ON exam_reminder(user_id, exam_id, node_type, remind_at);
