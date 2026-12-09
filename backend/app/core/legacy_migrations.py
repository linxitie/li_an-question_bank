"""存量库列迁移（2026-12-01 P1：从 main.py lifespan 内联代码迁出）。

为什么迁出：原先这 597 行在每次启动都执行 —— 26 个 ALTER 探测 + 21 次
inspector.get_columns + quote_favorite 整表重建 + 系统默认配置种子，属于
「启动即迁移」。迁出后由 core/schema_version.py 的「源码签名」台账控制：
代码未变 → 直接跳过；代码变更 → 自动重跑一次；SCHEMA_FORCE_MIGRATE=1 强制重跑。

约束：本函数必须保持幂等 —— 每个分支在执行前都检查列/表是否存在。
"""
from __future__ import annotations

import logging

from sqlalchemy.engine import Engine

from .schema_version import file_signature

logger = logging.getLogger(__name__)

# 迁移代码（含下方辅助函数）整体签名：改任何一行 → 下次启动自动重跑一次。
SIGNATURE = file_signature(__file__)


def _ensure_exam_record_scoring_columns(engine, inspector) -> list[str]:
    """D5-b（2026-11-16）：给存量库补 `exam_record` 的 4 个评分字段并按口径 A 回填。

    为什么必须进启动自愈：`exam_record` 是本批唯一**没有**自愈分支的核心表，
    而 `Base.metadata.create_all` 只建新表、不补旧表列 —— 老库缺这 4 列时，
    任何考试查询都会 500（实测 `no such column: exam_record.is_scored`）。
    补列后立刻回填：4 列的默认值都是 0，若不回填，老库里"已交卷"的记录会被
    读成"未评分"（`agent_router` 用 `ExamRecord.is_scored == 1` 做统计会漏掉它们）。

    只加列 + 只改"从未算过"（`question_total = 0`）的行，可重复执行。
    返回本次新加的列名（测试与日志用）；`inspector` 参数保留以便调用方传入，
    实际列检查用新建的 inspector，避免 ALTER 后被旧缓存误导。
    """
    from sqlalchemy import inspect as _inspect, text as _text

    insp = _inspect(engine)
    if 'exam_record' not in insp.get_table_names():
        return []
    cols = [c['name'] for c in insp.get_columns('exam_record')]
    added: list[str] = []
    for _col, _type in (("is_scored", "INTEGER DEFAULT 0"),
                        ("manual_pending_count", "INTEGER DEFAULT 0"),
                        ("answered_count", "INTEGER DEFAULT 0"),
                        ("question_total", "INTEGER DEFAULT 0")):
        if _col not in cols:
            with engine.connect() as conn:
                conn.execute(_text(f"ALTER TABLE exam_record ADD COLUMN {_col} {_type}"))
                conn.commit()
            added.append(_col)
            logger.info(f"自动迁移: exam_record 添加列 {_col}")

    if added:
        from .services.exam_scoring import backfill_stale_records
        n = backfill_stale_records(engine)
        logger.info(f"自动迁移: exam_record 补列 {added}，按口径 A 回填 {n} 行历史记录")
    return added



def run_legacy_column_migrations(engine: Engine, session_factory) -> None:
    """执行全部存量库列迁移。幂等；异常由调用方兜底（启动不因迁移失败而中断）。"""
    # 自动检测并添加缺失列（解决create_all不支持ALTER TABLE的问题）
    try:
        from sqlalchemy import inspect, text
        inspector = inspect(engine)

        # 金币购 M1（2026-11-04）：商品分层与成本监控字段
        if 'shop_products' in inspector.get_table_names():
            shop_cols = [c['name'] for c in inspector.get_columns('shop_products')]
            for col_name, col_type in [
                ('tier', "VARCHAR(16) DEFAULT 'small'"),
                ('cost_estimate', 'NUMERIC(10, 2)'),
                ('shelf_priority', "VARCHAR(2) DEFAULT 'P3'"),
                ('min_stock_alert', 'INTEGER DEFAULT 5'),
            ]:
                if col_name not in shop_cols:
                    with engine.connect() as conn:
                        conn.execute(text(
                            f"ALTER TABLE shop_products ADD COLUMN {col_name} {col_type}"
                        ))
                        conn.commit()
                        logger.info(f"自动迁移: shop_products 添加列 {col_name}")

        # 金币购 M1.5（2026-11-05）：兑换单的交付物字段
        if 'coin_exchanges' in inspector.get_table_names():
            ex_cols = [c['name'] for c in inspector.get_columns('coin_exchanges')]
            for col_name, col_type in [
                ('delivered_code', 'VARCHAR(128)'),
                ('delivered_at', 'DATETIME'),
                ('shipped_at', 'DATETIME'),
            ]:
                if col_name not in ex_cols:
                    with engine.connect() as conn:
                        conn.execute(text(
                            f"ALTER TABLE coin_exchanges ADD COLUMN {col_name} {col_type}"
                        ))
                        conn.commit()
                        logger.info(f"自动迁移: coin_exchanges 添加列 {col_name}")

        # 周任务 M2（2026-11-05）：任务系数/分类/券，进度状态机字段
        if 'badge_task' in inspector.get_table_names():
            task_cols = [c['name'] for c in inspector.get_columns('badge_task')]
            for col_name, col_type in [
                ('difficulty_factor', 'NUMERIC(4, 2) DEFAULT 1.0'),
                ('scarcity_factor', 'NUMERIC(4, 2) DEFAULT 1.0'),
                ('category', "VARCHAR(8) DEFAULT 'A'"),
                ('coupon_code', 'VARCHAR(64)'),
                ('pin_eligible', 'INTEGER DEFAULT 0'),
                ('metric_param', 'INTEGER'),
                ('personalized_for', 'BIGINT'),
            ]:
                if col_name not in task_cols:
                    with engine.connect() as conn:
                        conn.execute(text(
                            f"ALTER TABLE badge_task ADD COLUMN {col_name} {col_type}"
                        ))
                        conn.commit()
                        logger.info(f"自动迁移: badge_task 添加列 {col_name}")

        if 'user_task_progress' in inspector.get_table_names():
            prog_cols = [c['name'] for c in inspector.get_columns('user_task_progress')]
            for col_name, col_type in [
                ('pending_verify', 'INTEGER DEFAULT 0'),
                ('expired', 'INTEGER DEFAULT 0'),
                ('revoked', 'INTEGER DEFAULT 0'),
            ]:
                if col_name not in prog_cols:
                    with engine.connect() as conn:
                        conn.execute(text(
                            f"ALTER TABLE user_task_progress ADD COLUMN {col_name} {col_type}"
                        ))
                        conn.commit()
                        logger.info(f"自动迁移: user_task_progress 添加列 {col_name}")

        if 'weekly_task_pool' in inspector.get_table_names():
            pool_cols = [c['name'] for c in inspector.get_columns('weekly_task_pool')]
            if 'source' not in pool_cols:
                with engine.connect() as conn:
                    conn.execute(text(
                        "ALTER TABLE weekly_task_pool ADD COLUMN source VARCHAR(8) DEFAULT 'auto'"
                    ))
                    conn.commit()
                    logger.info("自动迁移: weekly_task_pool 添加列 source")

        # 检查 sys_user 表（学生端「我的」模块新增字段）
        if 'sys_user' in inspector.get_table_names():
            user_cols = [c['name'] for c in inspector.get_columns('sys_user')]
            for col_name, col_type in [
                ('growth_points', 'INTEGER DEFAULT 0'),
                ('settings', 'JSON'),
                ('accuracy80_streak', 'INTEGER DEFAULT 0'),
                ('perfect_streak', 'INTEGER DEFAULT 0'),
                ('avatar_frame', 'VARCHAR(50)'),
                # 徽章生成器计数字段
                ('ai_qa_total', 'INTEGER DEFAULT 0'),
                ('news_read_total', 'INTEGER DEFAULT 0'),
                ('news_read_today', 'INTEGER DEFAULT 0'),
                ('news_read_date', 'DATE'),
                ('recruit_read_total', 'INTEGER DEFAULT 0'),
                ('recruit_read_today', 'INTEGER DEFAULT 0'),
                ('recruit_read_date', 'DATE'),
                ('ai_qa_count', 'INTEGER DEFAULT 0'),
                ('news_read_count', 'INTEGER DEFAULT 0'),
                ('recruit_read_count', 'INTEGER DEFAULT 0'),
                # 管理员端用户合并：软删除
                ('is_deleted', 'INTEGER DEFAULT 0'),
                ('deleted_at', 'DATETIME'),
                ('deleted_by', 'BIGINT'),
                ('delete_reason', 'VARCHAR(255)'),
            ]:
                if col_name not in user_cols:
                    with engine.connect() as conn:
                        conn.execute(text(f"ALTER TABLE sys_user ADD COLUMN {col_name} {col_type}"))
                        conn.commit()
                    logger.info(f"自动迁移: sys_user 添加列 {col_name}")
            with engine.connect() as conn:
                conn.execute(text("CREATE INDEX IF NOT EXISTS idx_is_deleted ON sys_user(is_deleted)"))
                conn.commit()

        # 检查 achievement 表（徽章体系：隐藏成就 + 视觉参数 + 五档升级）
        if 'achievement' in inspector.get_table_names():
            ach_cols = [c['name'] for c in inspector.get_columns('achievement')]
            for col_name, col_type in [
                ('is_hidden', 'INTEGER DEFAULT 0'),
                ('style_params', 'JSON'),
                ('tier_times', 'JSON'),
            ]:
                if col_name not in ach_cols:
                    with engine.connect() as conn:
                        conn.execute(text(f"ALTER TABLE achievement ADD COLUMN {col_name} {col_type}"))
                        conn.commit()
                    logger.info(f"自动迁移: achievement 添加列 {col_name}")

        # 检查 user_achievement 表（徽章档位）
        if 'user_achievement' in inspector.get_table_names():
            ua_cols = [c['name'] for c in inspector.get_columns('user_achievement')]
            if 'tier' not in ua_cols:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE user_achievement ADD COLUMN tier INTEGER DEFAULT 1"))
                    conn.commit()
                logger.info("自动迁移: user_achievement 添加列 tier")

        # 检查 achievement_badge 表（徽章图关联，P1 徽章生成器接入）
        if 'achievement_badge' not in inspector.get_table_names():
            with engine.connect() as conn:
                conn.execute(text("""
                    CREATE TABLE IF NOT EXISTS achievement_badge (
                      id INTEGER PRIMARY KEY AUTOINCREMENT,
                      achievement_id INTEGER NOT NULL REFERENCES achievement(achievement_id),
                      tier INTEGER NOT NULL DEFAULT 1,
                      media_asset_id VARCHAR(32) NOT NULL REFERENCES media_assets(asset_id),
                      generator_snapshot_id VARCHAR(64),
                      badge_version INTEGER NOT NULL DEFAULT 1,
                      source VARCHAR(16) NOT NULL DEFAULT 'workbench',
                      status VARCHAR(16) NOT NULL DEFAULT 'active',
                      created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                      updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                      UNIQUE (achievement_id, tier)
                    )"""))
                conn.commit()
            logger.info("自动迁移: 创建 achievement_badge 表")

        # 检查 exam_calendar 表
        if 'exam_calendar' in inspector.get_table_names():
            exam_cols = [c['name'] for c in inspector.get_columns('exam_calendar')]
            for col_name, col_type in [('url', 'VARCHAR(500)'), ('description', 'TEXT')]:
                if col_name not in exam_cols:
                    with engine.connect() as conn:
                        conn.execute(text(f"ALTER TABLE exam_calendar ADD COLUMN {col_name} {col_type}"))
                        conn.commit()
                    logger.info(f"自动迁移: exam_calendar 添加列 {col_name}")

        # 检查 recruitment_info 表
        if 'recruitment_info' in inspector.get_table_names():
            rec_cols = [c['name'] for c in inspector.get_columns('recruitment_info')]
            for col_name, col_type in [('url', 'VARCHAR(500)'), ('publish_date', 'VARCHAR(20)')]:
                if col_name not in rec_cols:
                    with engine.connect() as conn:
                        conn.execute(text(f"ALTER TABLE recruitment_info ADD COLUMN {col_name} {col_type}"))
                        conn.commit()
                    logger.info(f"自动迁移: recruitment_info 添加列 {col_name}")

        # 检查 news_article 表
        if 'news_article' in inspector.get_table_names():
            news_cols = [c['name'] for c in inspector.get_columns('news_article')]
            for col_name, col_type in [('content', 'TEXT')]:
                if col_name not in news_cols:
                    with engine.connect() as conn:
                        conn.execute(text(f"ALTER TABLE news_article ADD COLUMN {col_name} {col_type}"))
                        conn.commit()
                    logger.info(f"自动迁移: news_article 添加列 {col_name}")
        # 检查 practice_record 表
        if 'practice_record' in inspector.get_table_names():
            prac_cols = [c['name'] for c in inspector.get_columns('practice_record')]
            for col_name, col_type in [
                ('subject_id', 'INTEGER'),
                ('type_id', 'INTEGER'),
                ('practice_date', 'DATE'),
            ]:
                if col_name not in prac_cols:
                    with engine.connect() as conn:
                        conn.execute(text(f"ALTER TABLE practice_record ADD COLUMN {col_name} {col_type}"))
                        conn.commit()
                    logger.info(f"自动迁移: practice_record 添加列 {col_name}")

        # 检查 question_bank 表（P1/P3b：题型人工复核标记）
        # need_review：导入时题型判定置信度不足的题目置 1，教师端「题目管理」可按此筛选复核。
        if 'question_bank' in inspector.get_table_names():
            qb_cols = [c['name'] for c in inspector.get_columns('question_bank')]
            if 'need_review' not in qb_cols:
                with engine.connect() as conn:
                    conn.execute(text(
                        "ALTER TABLE question_bank ADD COLUMN need_review INTEGER DEFAULT 0"))
                    conn.commit()
                logger.info("自动迁移: question_bank 添加列 need_review")

        # 检查 exam_paper 表(试卷管理完善:新增 publish_target 字段)
        if 'exam_paper' in inspector.get_table_names():
            paper_cols = [c['name'] for c in inspector.get_columns('exam_paper')]
            if 'publish_target' not in paper_cols:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE exam_paper ADD COLUMN publish_target VARCHAR(20)"))
                    conn.commit()
                logger.info("自动迁移: exam_paper 添加列 publish_target")
            # P2（2026-11-09）：考试开关 + 定时窗口（与资料上架独立；判定按时间窗计算）
            for _col, _type in (("exam_open", "INTEGER DEFAULT 1"),
                                ("exam_open_at", "DATETIME"),
                                ("exam_close_at", "DATETIME")):
                if _col not in paper_cols:
                    with engine.connect() as conn:
                        conn.execute(text(
                            f"ALTER TABLE exam_paper ADD COLUMN {_col} {_type}"))
                        conn.commit()
                    logger.info(f"自动迁移: exam_paper 添加列 {_col}")

        # 检查 exam_record 表（口径 A 的 4 个字段；D5-b 2026-11-16 补自愈分支）
        if 'exam_record' in inspector.get_table_names():
            _ensure_exam_record_scoring_columns(engine, inspector)

        # 检查 forum_post 表(论坛模块完善 + P1 个性化字段)
        if 'forum_post' in inspector.get_table_names():
            forum_cols = [c['name'] for c in inspector.get_columns('forum_post')]
            forum_new_cols = [
                ('attachments', 'JSON'),
                ('title_color', "VARCHAR(16) DEFAULT 'default'"),
                ('is_locked', 'INTEGER DEFAULT 0'),
                ('question_id', 'BIGINT'),
                ('feedback_id', 'BIGINT'),
                ('last_activity_time', 'DATETIME'),
                ('deleted_by', 'BIGINT'),
                ('deleted_reason', 'VARCHAR(200)'),
                ('deleted_at', 'DATETIME'),
                # P3 可见范围（2026-10-26）
                ('visibility', "VARCHAR(16) DEFAULT 'ALL'"),
                ('visible_classes', 'JSON'),
                # 富文本（2026-11-03）：历史数据一律 TEXT，渲染走纯文本+表情包路径，行为不变
                ('content_format', "VARCHAR(8) DEFAULT 'TEXT'"),
                # AI 标题标记（2026-11-03 第 3 轮）：1 = 标题由大模型生成
                ('ai_title', 'INTEGER DEFAULT 0'),
                # AI 标题开关（2026-11-04 v4）：默认允许，关闭后不调用大模型
                ('ai_title_enabled', 'INTEGER DEFAULT 1'),
                # 置顶时长（2026-11-10）：NULL=永久；到点由调度任务自动取消置顶
                ('pin_until', 'DATETIME'),
            ]
            with engine.connect() as conn:
                for col_name, col_type in forum_new_cols:
                    if col_name not in forum_cols:
                        conn.execute(text(
                            f"ALTER TABLE forum_post ADD COLUMN {col_name} {col_type}"
                        ))
                        logger.info(f"自动迁移: forum_post 添加列 {col_name}")
                conn.commit()

        # 检查 forum_comment 表(P1 评论区扩展)
        if 'forum_comment' in inspector.get_table_names():
            comment_cols = [c['name'] for c in inspector.get_columns('forum_comment')]
            comment_new_cols = [
                ('is_pinned', 'INTEGER DEFAULT 0'),
                ('reply_to_user_id', 'BIGINT'),
                ('attachments', 'JSON'),
                ('deleted_by', 'BIGINT'),
                ('deleted_reason', 'VARCHAR(200)'),
                ('deleted_at', 'DATETIME'),
                # 富文本（2026-11-03）：同 forum_post.content_format
                ('content_format', "VARCHAR(8) DEFAULT 'TEXT'"),
            ]
            with engine.connect() as conn:
                for col_name, col_type in comment_new_cols:
                    if col_name not in comment_cols:
                        conn.execute(text(
                            f"ALTER TABLE forum_comment ADD COLUMN {col_name} {col_type}"
                        ))
                        logger.info(f"自动迁移: forum_comment 添加列 {col_name}")
                conn.commit()

        # 检查 forum_draft 表（v4 2026-11-04：记住发帖人的 AI 标题开关）
        if 'forum_draft' in inspector.get_table_names():
            draft_cols = [c['name'] for c in inspector.get_columns('forum_draft')]
            if 'ai_title_enabled' not in draft_cols:
                with engine.connect() as conn:
                    conn.execute(text(
                        "ALTER TABLE forum_draft ADD COLUMN ai_title_enabled INTEGER DEFAULT 1"
                    ))
                    conn.commit()
                    logger.info("自动迁移: forum_draft 添加列 ai_title_enabled")

        # 检查 forum_like 表(点赞表情:新增 reaction_code 字段)
        if 'forum_like' in inspector.get_table_names():
            like_cols = [c['name'] for c in inspector.get_columns('forum_like')]
            if 'reaction_code' not in like_cols:
                with engine.connect() as conn:
                    conn.execute(text(
                        "ALTER TABLE forum_like ADD COLUMN reaction_code VARCHAR(16) DEFAULT 'like'"
                    ))
                    conn.commit()
                logger.info("自动迁移: forum_like 添加列 reaction_code")

        # 检查 user_feedback 表(反馈工单化: P0 新增字段)
        if 'user_feedback' in inspector.get_table_names():
            fb_cols = [c['name'] for c in inspector.get_columns('user_feedback')]
            fb_new_cols = [
                ('ticket_no', 'VARCHAR(24)'),
                ('feedback_type', 'VARCHAR(32)'),
                ('question_id', 'BIGINT'),
                ('practice_record_id', 'BIGINT'),
                ('attachments', 'JSON'),
                ('priority', "VARCHAR(10) DEFAULT 'normal'"),
                ('handler_id', 'BIGINT'),
                ('claimed_at', 'DATETIME'),
                ('first_response_at', 'DATETIME'),
                ('resolved_at', 'DATETIME'),
                ('source', "VARCHAR(20) DEFAULT 'form'"),
                ('forum_post_id', 'BIGINT'),
                ('subject_id', 'INTEGER'),
                ('merged_into', 'BIGINT'),
            ]
            with engine.connect() as conn:
                for col_name, col_type in fb_new_cols:
                    if col_name not in fb_cols:
                        conn.execute(text(
                            f"ALTER TABLE user_feedback ADD COLUMN {col_name} {col_type}"
                        ))
                        logger.info(f"自动迁移: user_feedback 添加列 {col_name}")
                conn.execute(text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS idx_feedback_ticket_unique "
                    "ON user_feedback(ticket_no)"
                ))
                conn.commit()

        # 检查 knowledge_point 表(快速练习三级分类:新增 sub_category_id 字段)
        if 'knowledge_point' in inspector.get_table_names():
            kp_cols = [c['name'] for c in inspector.get_columns('knowledge_point')]
            if 'sub_category_id' not in kp_cols:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE knowledge_point ADD COLUMN sub_category_id INTEGER REFERENCES sub_categories(id)"))
                    conn.commit()
                logger.info("自动迁移: knowledge_point 添加列 sub_category_id")

        # 检查 question_bank 表(归一化子科目:新增 sub_category_id 字段)
        # 根因: 模型 question_bank.sub_category_id 存在但历史库缺该列，
        #       任何 ORM 实体查询(题库列表 /api/questions、快速练习)都会
        #       "no such column: question_bank.sub_category_id" → 500。
        # 回填规则: 按 subject_id 取对应文本列(xingce/shenlun/gongzhuan_subcategory)
        #       与 sub_categories.name 精确匹配；匹配不到保持 NULL（未分类），
        #       不回填「无」等占位值。
        if 'question_bank' in inspector.get_table_names():
            qb_cols = [c['name'] for c in inspector.get_columns('question_bank')]
            if 'sub_category_id' not in qb_cols:
                with engine.connect() as conn:
                    conn.execute(text(
                        "ALTER TABLE question_bank "
                        "ADD COLUMN sub_category_id INTEGER REFERENCES sub_categories(id)"
                    ))
                    conn.commit()
                logger.info("自动迁移: question_bank 添加列 sub_category_id")
                with engine.connect() as conn:
                    res = conn.execute(text("""
                        UPDATE question_bank
                           SET sub_category_id = (
                               SELECT sc.id FROM sub_categories sc
                                WHERE sc.subject_id = question_bank.subject_id
                                  AND sc.name = CASE question_bank.subject_id
                                                   WHEN 1 THEN question_bank.xingce_subcategory
                                                   WHEN 2 THEN question_bank.shenlun_subcategory
                                                   WHEN 3 THEN question_bank.gongzhuan_subcategory
                                               END
                           )
                         WHERE sub_category_id IS NULL
                    """))
                    conn.commit()
                    logger.info(
                        "自动迁移: question_bank.sub_category_id 回填 %s 行",
                        res.rowcount,
                    )

        # 检查 study_material 表(备考资料:新增 content_hash 去重字段)
        # 根因: 模型定义了 content_hash 但历史数据库表缺该列，导致 admin_list 的 count() 查询
        #       触发 "no such column: study_material.content_hash" → 500 错误
        if 'study_material' in inspector.get_table_names():
            sm_cols = [c['name'] for c in inspector.get_columns('study_material')]
            if 'content_hash' not in sm_cols:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE study_material ADD COLUMN content_hash VARCHAR(64)"))
                    conn.commit()
                logger.info("自动迁移: study_material 添加列 content_hash")
            # C4（2026-11-08）：试卷人读编号（如 GZ-2019-BJ-T），与 exam_paper.paper_code 同值即成对
            if 'paper_code' not in sm_cols:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE study_material ADD COLUMN paper_code VARCHAR(50)"))
                    conn.execute(text(
                        "CREATE INDEX IF NOT EXISTS idx_material_paper_code "
                        "ON study_material(paper_code)"))
                    conn.commit()
                logger.info("自动迁移: study_material 添加列 paper_code + idx_material_paper_code")
            # C2b（2026-11-08）：管理员手工订正的试卷元数据（JSON 文本）
            if 'paper_meta' not in sm_cols:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE study_material ADD COLUMN paper_meta TEXT"))
                    conn.commit()
                logger.info("自动迁移: study_material 添加列 paper_meta")
            # C1（2026-11-08）：讲义大纲（字数/章节）
            if 'doc_meta' not in sm_cols:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE study_material ADD COLUMN doc_meta TEXT"))
                    conn.commit()
                logger.info("自动迁移: study_material 添加列 doc_meta")
            # ID 方案 A（2026-11-08）：列表排序时间（恢复时刷新为 now → 置顶）
            # 与 create_time 分开存：上传时间保持真实，排序键可被"恢复"改写。
            if 'list_time' not in sm_cols:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE study_material ADD COLUMN list_time DATETIME"))
                    conn.execute(text(
                        "CREATE INDEX IF NOT EXISTS idx_material_list_time "
                        "ON study_material(list_time)"))
                    conn.commit()
                logger.info("自动迁移: study_material 添加列 list_time + idx_material_list_time")
                with engine.connect() as conn:
                    # 回填：有 create_time 用它，否则用 update_time，再否则给一个固定历史基准，
                    # 保证"排序键非空"，避免 NULL 又被排到最后（问题①的成因）。
                    n = conn.execute(text(
                        "UPDATE study_material SET list_time = "
                        "COALESCE(create_time, update_time, '2026-10-28 21:26:44') "
                        "WHERE list_time IS NULL")).rowcount
                    conn.commit()
                logger.info(f"自动迁移: study_material.list_time 回填 {n} 行")
            # L1（2026-11-08）：投放位 exam/library/both —— 把"审批"与"去向"拆开。
            # 回填口径：试卷类一律 both（= 与改造前行为完全一致，学生既能看资料也能考），
            # 其余类型 library（它们本来就不进考试页）。
            if 'placement' not in sm_cols:
                with engine.connect() as conn:
                    conn.execute(text(
                        "ALTER TABLE study_material ADD COLUMN placement VARCHAR(10) "
                        "DEFAULT 'library'"))
                    conn.execute(text(
                        "CREATE INDEX IF NOT EXISTS idx_material_placement "
                        "ON study_material(placement)"))
                    conn.commit()
                with engine.connect() as conn:
                    n1 = conn.execute(text(
                        "UPDATE study_material SET placement = 'both' "
                        "WHERE type = 'paper'")).rowcount
                    n2 = conn.execute(text(
                        "UPDATE study_material SET placement = 'library' "
                        "WHERE placement IS NULL")).rowcount
                    conn.commit()
                logger.info(f"自动迁移: study_material 添加列 placement + idx_material_placement"
                            f"（试卷置 both {n1} 行，其余置 library {n2} 行）")

            # 专属资料库（2026-11-25）：visibility 是非空列，schema_heal 只补可空列，
            # 旧库缺列会让管理端资料列表 count() 直接 500。必须走正式迁移：
            # 默认 public 保持存量语义不变，并补模型声明的 visibility / (owner_id, visibility) 索引。
            # （2026-12-09 修复：本块原在 study_material 守卫之外，空库会 UnboundLocalError(sm_cols)。）
            if 'visibility' not in sm_cols:
                with engine.connect() as conn:
                    conn.execute(text(
                        "ALTER TABLE study_material ADD COLUMN visibility VARCHAR(16) "
                        "NOT NULL DEFAULT 'public'"))
                    conn.execute(text(
                        "CREATE INDEX IF NOT EXISTS ix_study_material_visibility "
                        "ON study_material(visibility)"))
                    if 'owner_id' in sm_cols:
                        conn.execute(text(
                            "CREATE INDEX IF NOT EXISTS idx_owner_visibility "
                            "ON study_material(owner_id, visibility)"))
                    conn.commit()
                logger.info("自动迁移: study_material 添加列 visibility + 索引")

        # 检查 study_goal 表(金币购:四维加权奖励字段)
        if 'study_goal' in inspector.get_table_names():
            sg_cols = [c['name'] for c in inspector.get_columns('study_goal')]
            for col_name, col_type in [
                ('subject_mode', 'INTEGER DEFAULT 0'),
                ('expected_minutes', 'INTEGER DEFAULT 0'),
                ('base_reward', 'INTEGER DEFAULT 20'),
                ('reward_coins', 'INTEGER DEFAULT 0'),
                ('difficulty_factor', 'FLOAT DEFAULT 1.0'),
                ('quality_score', 'FLOAT DEFAULT 0.0'),
                ('persistence_score', 'FLOAT DEFAULT 0.0'),
                ('improvement_score', 'FLOAT DEFAULT 0.0'),
                ('baseline_accuracy', 'FLOAT DEFAULT 0.0'),
                ('baseline_count', 'INTEGER DEFAULT 0'),
                # 学习计划（模块4）：AI 生成的计划归属字段
                ('plan_id', 'INTEGER'),
                ('sort_order', 'INTEGER DEFAULT 0'),
                ('plan_meta', 'TEXT'),
                # 模块4 v2 每日任务闭环
                ('task_date', 'VARCHAR(10)'),
                ('coin_reward', 'INTEGER DEFAULT 0'),
                ('coin_claimed', 'INTEGER DEFAULT 0'),
            ]:
                if col_name not in sg_cols:
                    with engine.connect() as conn:
                        conn.execute(text(f"ALTER TABLE study_goal ADD COLUMN {col_name} {col_type}"))
                        conn.commit()
                    logger.info(f"自动迁移: study_goal 添加列 {col_name}")

            # 模块4 v2：存量计划任务回填 task_date（按创建日 + 每4个滚动一天），金币统一 10
            with engine.connect() as conn:
                backfilled = conn.execute(text(
                    "UPDATE study_goal SET task_date = date(create_time, '+' || CAST(sort_order / 4 AS INTEGER) || ' days'), "
                    "coin_reward = COALESCE(coin_reward, 0) "
                    "WHERE plan_id IS NOT NULL AND task_date IS NULL"
                )).rowcount
                if backfilled:
                    logger.info(f"自动迁移: study_goal 回填 {backfilled} 条存量任务的 task_date")
                conn.commit()

        # 检查并修复双编码JSON options（99条历史数据）
        if 'question_bank' in inspector.get_table_names():
            try:
                import json as _json
                with engine.connect() as conn:
                    rows = conn.execute(text(
                        "SELECT question_id, options FROM question_bank WHERE options LIKE '\"[%' AND status=1"
                    )).fetchall()
                    fixed = 0
                    for r in rows:
                        qid, opts = r[0], r[1]
                        if isinstance(opts, str):
                            try:
                                parsed = _json.loads(opts)
                                if isinstance(parsed, str):
                                    parsed = _json.loads(parsed)
                                if isinstance(parsed, list):
                                    conn.execute(text(
                                        "UPDATE question_bank SET options = :opts WHERE question_id = :qid"
                                    ), {"opts": _json.dumps(parsed, ensure_ascii=False), "qid": qid})
                                    fixed += 1
                            except Exception:
                                pass
                    if fixed > 0:
                        conn.commit()
                        logger.info(f"自动修复: 已修复 {fixed} 条双编码JSON options")
            except Exception as e:
                logger.warning(f"双编码JSON options修复跳过: {e}")

        # === 三端分离架构：SysUser 新增字段 ===
        if 'sys_user' in inspector.get_table_names():
            user_cols = [c['name'] for c in inspector.get_columns('sys_user')]
            for col_name, col_type, col_default in [
                ('is_disabled', 'INTEGER', '0'),
                ('disabled_reason', 'VARCHAR(255)', None),
                ('last_login_ip', 'VARCHAR(45)', None),
                ('password_reset_token', 'VARCHAR(255)', None),
                ('password_reset_expire', 'DATETIME', None),
                ('created_by', 'BIGINT', None),
                ('school_id', 'INTEGER', None),
                ('device_sessions', 'JSON', None),
                ('nickname', 'VARCHAR(50)', None),
                ('signature', 'VARCHAR(200)', None),
            ]:
                if col_name not in user_cols:
                    default_clause = f"DEFAULT {col_default}" if col_default else ""
                    with engine.connect() as conn:
                        conn.execute(text(f"ALTER TABLE sys_user ADD COLUMN {col_name} {col_type} {default_clause}"))
                        conn.commit()
                    logger.info(f"自动迁移: sys_user 添加列 {col_name}")

        # === 每日金句收藏：quote_favorite 表结构迁移（新增 obsidian_source + quote_id 可空） ===
        # SQLite 不支持 ALTER COLUMN 修改 NOT NULL，需整表重建
        if 'quote_favorite' in inspector.get_table_names():
            qf_cols = [c['name'] for c in inspector.get_columns('quote_favorite')]
            qf_nullable = {c['name']: c.get('nullable', True) for c in inspector.get_columns('quote_favorite')}
            quote_id_notnull = qf_nullable.get('quote_id', True) is False
            if 'obsidian_source' not in qf_cols or quote_id_notnull:
                with engine.connect() as conn:
                    conn.execute(text("""
                        CREATE TABLE quote_favorite_new (
                            fav_id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
                            user_id BIGINT NOT NULL,
                            quote_id INTEGER,
                            obsidian_source VARCHAR(200),
                            create_time DATETIME,
                            CONSTRAINT uq_user_quote_fav UNIQUE (user_id, quote_id),
                            CONSTRAINT uq_user_obsidian_fav UNIQUE (user_id, obsidian_source),
                            FOREIGN KEY(user_id) REFERENCES sys_user (user_id),
                            FOREIGN KEY(quote_id) REFERENCES essay_quote (quote_id)
                        )
                    """))
                    conn.execute(text("""
                        INSERT INTO quote_favorite_new (fav_id, user_id, quote_id, create_time)
                        SELECT fav_id, user_id, quote_id, create_time FROM quote_favorite
                    """))
                    conn.execute(text("DROP TABLE quote_favorite"))
                    conn.execute(text("ALTER TABLE quote_favorite_new RENAME TO quote_favorite"))
                    conn.execute(text("CREATE INDEX idx_user_id_quotefavorite ON quote_favorite (user_id)"))
                    conn.commit()
                logger.info("自动迁移: quote_favorite 表重建（新增 obsidian_source + quote_id 可空）")

        # === 三端分离架构：新增 sys_config 默认配置 ===
        try:
            from ..models.models import SysConfig
            db_sess = session_factory()
            try:
                default_configs = [
                    ('site_name', '砺安题库', '站点名称', 'STRING'),
                    ('site_logo', '/static/logo.png', '站点Logo', 'STRING'),
                    ('max_login_attempts', '5', '最大登录尝试次数', 'NUMBER'),
                    ('exam_auto_submit_minutes', '120', '考试自动提交时间(分钟)', 'NUMBER'),
                    ('maintenance_mode', 'false', '维护模式', 'BOOLEAN'),
                    ('register_open', 'true', '是否开放注册', 'BOOLEAN'),
                    ('password_min_length', '6', '密码最小长度', 'NUMBER'),
                    ('announcement_default_visible', 'all', '公告默认可见角色', 'STRING'),
                ]
                for key, val, desc, ctype in default_configs:
                    existing = db_sess.query(SysConfig).filter(SysConfig.config_key == key).first()
                    if not existing:
                        db_sess.add(SysConfig(config_key=key, config_value=val, config_desc=desc, config_type=ctype))
                db_sess.commit()
                logger.info("系统默认配置初始化完成")
            finally:
                db_sess.close()
        except Exception as e:
            logger.warning(f"默认配置初始化跳过: {e}")

    except Exception as mig_err:
        # 不在这里吞异常：调用方只有成功返回后才登记签名。否则「迁移半途失败」
        # 会被误记为「已执行」，下次启动直接跳过（真实事故形态）。
        logger.warning(f"自动迁移执行失败: {mig_err}")
        raise
