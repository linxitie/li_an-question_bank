"""
公安联考题库系统 - FastAPI主应用入口（增强版）
  支持HTTP/HTTPS、WebSocket协议
  """
import os
import logging
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware as FastAPICORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import OperationalError

from .core.config import settings
from .core.config import ENV_SOURCE as _ENV_SOURCE, llm_configured as _llm_configured
from .core.redis_client import get_redis, close_redis
from .api.v1.platform import llm
from .api.v1.platform import xiaozhi as llm_xiaozhi
from .api.v1 import agent
from .api.v1 import knowledge
from .api.v1 import post
from .api.v1.catalog import questions, papers, question_actions, wrong_questions
from .api.v1.catalog import import_report
from .api.v1.catalog import content_gaps
from .api.v1.exam import exams, stats, practice, exam_records, quick_practice, smart_exam, review as review_api
from .api.v1.exam import point_review
from .api.v1.library import videos, media, image_media
from .api.v1.growth import goals
from .api.v1.identity import auth
from .api.v1.personal import collection, notes
from .api.v1.personal import decoration
from .api.v1.content import news, recruitment, calendar, kg
from .api.v1.content import recruitment_radar
from .api.v1.content import kg_growth_api
from .api.v1.platform import admin as admin_api
from .api.v1.platform import security as security_api
from .api.v1.platform import teacher as teacher_api
from .api.v1.platform import admin_approval
from .api.v1.platform import admin_quotes
from .api.v1.platform import admin_news
from .api.v1.platform import admin_review
from .api.v1.platform import admin_jobs
from .api.v1.platform import content_guard_admin
from .api.v1.community import quotes, forum, practice_admin, forum_moderation, knowledge_ops
from .api.v1.library import materials
from .api.v1.identity import auth_qrcode
from .api.v1.identity import devices
from .api.v1.platform import feedback, notifications
from .api.v1.platform import site as site_api
from .api.v1.growth import achievements, checkin, badge_packs
from .api.v1.platform import admin_badge, admin_vault
from .api.v1.growth import study_plan
from .api.v1.growth import profile
from .api.v1.growth import review
from .api.v1.growth import focus
from .api.v1.growth import weekly_report
from .api.v1.growth import plan_snapshot
from .api.v1.reward import coins
from .api.v1.growth import tasks
from .api.v1.growth import weekly_task_catalog
from .api.v1.growth import weekly_tasks_api
from .api.v1.reward import shop, admin_shop, coupons, admin_shop_options
from .api import media_assets as media_assets_api
from .api.v1.platform.websocket import router as websocket_router
from .api.v1.catalog.paper_generation import router as paper_router
from .api.v1.catalog.question_import import router as question_import_router
from .core.exceptions import register_exception_handlers, ExceptionHandlers, create_error_response
from .core.middleware import setup_middlewares, RequestLoggingMiddleware, RateLimitMiddleware, CircuitBreakerMiddleware
from .core.monitoring import metrics_collector, get_system_metrics, PerformanceMonitor

import sys
import io

# 强制标准输出/错误流使用 UTF-8 编码
# 注意：必须用 reconfigure()，不能新建 TextIOWrapper 替换 sys.stdout/sys.stderr。
# 新建 wrapper 时旧 wrapper 会被 GC，析构时会关闭其底层 binary buffer，
# 新 wrapper 指向的正是已关闭的流，导致后续任何写入抛
# "ValueError: I/O operation on closed file" 并在解释器退出时打印 "lost sys.stderr"。
# 该缺陷会使 pytest 套件在收集阶段即崩溃且无任何输出。
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, 'reconfigure'):
        try:
            _stream.reconfigure(encoding='utf-8', errors='replace')
        except (ValueError, OSError):
            # 流已被外部关闭或不支持重配置时保持原样，不能影响应用启动
            pass






from logging.handlers import RotatingFileHandler

# P1-1：LOG_FILE 所在目录可能不存在（首次部署的 ./logs/ 很常见）。
# RotatingFileHandler 在打开文件时直接抛 FileNotFoundError，会让 app 模块导入即崩，
# 表现为「服务起不来」。先建目录；任何文件日志失败都降级为纯 stdout，保证可启动。
_log_handlers = [logging.StreamHandler(sys.stdout)]  # 使用已设置的UTF-8编码的stdout
try:
    _log_dir = os.path.dirname(os.path.abspath(settings.LOG_FILE)) if settings.LOG_FILE else ''
    if _log_dir:
        os.makedirs(_log_dir, exist_ok=True)
    if settings.LOG_FILE:
        _log_handlers.insert(
            0,
            RotatingFileHandler(
                settings.LOG_FILE, maxBytes=10*1024*1024, backupCount=5, encoding='utf-8'
            ),
        )
except OSError as _log_err:  # 只读文件系统、权限不足等
    print(f"[logging] 文件日志不可用，已降级为 stdout：{_log_err}", file=sys.stderr)

logging.basicConfig(
    level=getattr(logging, settings.LOG_LEVEL),
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    handlers=_log_handlers
)

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("启动公安联考题库系统服务...")
    logger.info(f"服务地址: http://{settings.HOST}:{settings.PORT}")
    logger.info(f"API文档: http://{settings.HOST}:{settings.PORT}/docs")

    # P1 启动分阶段计时：只记录阶段边界，不做任何 IO，供 /readyz 与启动预算门禁读取。
    _boot_t0 = time.perf_counter()
    app.state.startup_ms = {}

    def _mark(stage: str) -> None:
        app.state.startup_ms[stage] = int((time.perf_counter() - _boot_t0) * 1000)

    # 初始化Redis连接
    try:
        await get_redis()
        logger.info("Redis连接初始化完成")
    except Exception as e:
        logger.warning(f"Redis连接初始化失败（二维码登录功能将不可用）: {e}")

    # 启动期数据库守卫（2026-10-25 事故复盘）：backend/.env 缺失时 SQLITE_PATH
    # 会回落到默认值，若该默认指向旧/空库，create_all 会照常建表，表现为
    # 「题目与账号凭空消失」。这里在建表前打印真实路径并在异常时 ERROR，
    # 建表后校验关键列与行数。DB_GUARD_STRICT=1 时异常直接拒绝启动。
    from .core.db_guard import preflight as db_preflight, verify as db_verify
    db_preflight(logger, settings.DB_TYPE, settings.SQLITE_PATH)

    # 自动创建数据库表
    from .core.database import engine, Base, SessionLocal
    from .models import models  # 确保所有模型被导入
    # 跨进程 DDL 锁：两实例并发冷启动时，create_all 的 checkfirst 会 TOCTOU
    # 撞出 table already exists 并整进程退出（2026-12-01 实测）。锁只覆盖建表+迁移。
    from .core import ddl_lock
    _ddl_locked = ddl_lock.acquire(
        settings.SQLITE_PATH,
        timeout_s=float(os.environ.get('DDL_LOCK_TIMEOUT_S', '180') or '180'),
    )
    try:
        Base.metadata.create_all(bind=engine)
    except OperationalError as _ddl_err:
        # 仍撞车（外部进程未走本锁）：等一秒再试，第二次 checkfirst 会看到已存在的表
        logger.warning(f"create_all 首次失败，1 秒后重试: {_ddl_err}")
        time.sleep(1.0)
        Base.metadata.create_all(bind=engine)
    # P1：schema 版本台账（记录哪段迁移代码已在本库执行过）
    try:
        from .core.schema_version import ensure_table as _ensure_schema_version
        _ensure_schema_version(engine)
    except Exception as e:
        logger.warning(f"schema_version 台账建表失败（迁移将按需要重跑）: {e}")
    # 存量库补列：create_all 不会 ALTER 已有表，模型新增字段必须在启动时自愈，
    # 否则 ORM 的 SELECT 会因 "no such column" 直接 500（资料/成就页曾因此不可用）。
    try:
        from .core.schema_heal import ensure_model_columns
        _added_columns = ensure_model_columns(engine)
        if _added_columns:
            logger.info("模型列自愈完成: %s", ", ".join(_added_columns))
    except Exception as e:
        logger.warning(f"模型列自愈失败（服务继续运行）: {e}")
    try:
        from .core.content_hub_schema import ensure_content_hub_schema
        ensure_content_hub_schema(engine)
        logger.info("内容中枢 Schema 就绪")
    except Exception as e:
        logger.warning(f"内容中枢 Schema 初始化失败: {e}")
    try:
        from .core.news_schema import ensure_news_schema
        ensure_news_schema(engine)
        logger.info("新闻 R2 Schema 就绪")
    except Exception as e:
        logger.warning(f"新闻 R2 Schema 初始化失败: {e}")
    try:
        from .core.content_guard_schema import ensure_content_guard_schema
        _cg_report = ensure_content_guard_schema(engine)
        logger.info(f"内容安全知识库 Schema 就绪: {_cg_report}")
    except Exception as e:
        logger.warning(f"内容安全知识库 Schema 初始化失败（审核降级为旧词库）: {e}")
    try:
        from .core.weekly_task_schema import ensure_weekly_task_schema
        _wt_report = ensure_weekly_task_schema(engine)
        logger.info(f"周任务设计分配 Schema 就绪: {_wt_report}")
    except Exception as e:
        logger.warning(f"周任务设计分配 Schema 初始化失败: {e}")
    logger.info("数据库表初始化完成")
    db_verify(engine, logger)
    _mark("db_schema")

    # F3 媒体资产表：无论 MEDIA_STORE_ENABLED 真假都幂等建表，
    # 保证关闭写入开关后 /media 读路由仍能服务已写 URL。
    try:
        from .foundation.media_schema import ensure_media_schema
        _raw_media = engine.raw_connection()
        try:
            _conn_media = getattr(_raw_media, "driver_connection", _raw_media)
            _media_created = ensure_media_schema(_conn_media)
        finally:
            _raw_media.close()
        if _media_created:
            logger.info(f"media_assets 表已创建: {_media_created}")
    except Exception as e:
        logger.warning(f"media_assets 建表失败（/media 读路由将不可用）: {e}")

    # F2 通信统一：多 worker 无中继直接拒绝启动（fail-fast，避免「有时收不到」）；
    # 中继本身不可用只降级为本地扇出，不影响业务读写。
    from .foundation.ws_relay import validate_worker_config, ws_relay
    validate_worker_config(int(os.environ.get('WEB_CONCURRENCY', '1') or '1'), settings.WS_RELAY)
    ws_relay.configure(settings.WS_RELAY, settings.REDIS_URL)
    await ws_relay.start(settings.WS_RELAY, settings.REDIS_URL)

    # WS 心跳巡检：超过阈值无消息的连接关闭（码 4008），客户端重连后全量重同步。
    from .api.v1.platform.websocket import ws_connection_manager
    import asyncio as _ws_asyncio
    ws_watchdog_task = _ws_asyncio.create_task(
        ws_connection_manager.watchdog(settings.WS_HEARTBEAT_TIMEOUT_SECONDS)
    )

    # F1 一致性内核：幂等建 7 张 foundation 表 + 启动投递器。
    # FOUNDATION_ENABLED=false 时整段跳过，行为与 F0 完全一致（回滚开关）。
    dispatcher_task = None
    if settings.FOUNDATION_ENABLED:
        try:
            import asyncio as _foundation_asyncio

            from .foundation.dispatcher import Dispatcher
            from .foundation.schema import ensure_schema
            from .services.event_handlers import build_handlers

            _raw = engine.raw_connection()
            try:
                _conn = getattr(_raw, "driver_connection", _raw)
                created = ensure_schema(_conn)
            finally:
                _raw.close()
            if created:
                logger.info(f"foundation 表已创建: {created}")
            _foundation_stop = _foundation_asyncio.Event()
            dispatcher_task = _foundation_asyncio.create_task(
                Dispatcher(SessionLocal, handlers=build_handlers()).run_forever(_foundation_stop)
            )
            logger.info("一致性内核投递器已启动")
        except Exception as e:
            logger.warning(f"一致性内核启动失败（服务继续运行）: {e}")

    # 初始化成就目录（幂等）
    try:
        from .services import achievement_service
        _db = SessionLocal()
        try:
            achievement_service.seed_achievements(_db)
        finally:
            _db.close()
    except Exception as e:
        logger.warning(f"成就目录初始化失败: {e}")

    # 自动检测并添加缺失列（create_all 不支持 ALTER TABLE）。
    # 2026-12-01 P1：597 行内联迁移已迁到 core/legacy_migrations.py，并由「源码签名」
    # 台账闸门控制 —— 代码未变则直接跳过（不再每次启动跑 26 个 ALTER 探测），
    # 代码变更则自动重跑一次。强制重跑：SCHEMA_FORCE_MIGRATE=1。
    try:
        from .core import legacy_migrations
        from .core.schema_version import mark_applied, should_run

        _mig_sig = legacy_migrations.SIGNATURE
        _mig_kind = "legacy_column_migrations"
        if should_run(engine, _mig_kind, _mig_sig):
            legacy_migrations.run_legacy_column_migrations(engine, SessionLocal)
            mark_applied(engine, _mig_kind, _mig_sig)
            logger.info("存量库列迁移已执行并登记签名 %s", _mig_sig[:8])
    except Exception as mig_err:
        logger.warning(f"自动迁移检查失败（可忽略）: {mig_err}")
    _mark("migrations")
    if _ddl_locked:
        ddl_lock.release()

    # 2026-12-01 P2：原「wrong_question_personal 斩题字段迁移」已删除。
    # 这 5 个列（is_cut / cut_time / auto_delete_time / correct_count / user_answer）
    # 都在 models.WrongQuestionPersonal 里声明（models.py:620-632），因此上面第 159 行的
    # ensure_model_columns(engine) 已经会为存量库补齐 —— 保留本块只是每次启动重做一次
    # PRAGMA 探测 + 5 次 ALTER 尝试，属重复实现。删除前已用「删列后重启自愈」实测验证。

    # 题型客观性修复：保留 question_type 独立题型（判断题/填空题/情境题不再被归一化合并）。
    # 2026-12-01 P2：这是一次性数据修复（4 条 UPDATE），改为源码签名闸门 —— 代码不变就跳过，
    # 不再每次启动都写库。实测本段仅 2.6 ms，改闸门不是为了省时间，而是让「启动期零写库」成立。
    # <migration:question-type-objective:begin>
    try:
        from sqlalchemy import text  # 本段已迁出旧块，text 需就地导入
        from .core.schema_version import mark_applied, should_run, source_signature

        _qt_sig = source_signature(
            __file__, "<migration:question-type-objective:begin>", "<migration:question-type-objective:end>"
        )
        if should_run(engine, "question_type_objective", _qt_sig):
            with engine.connect() as conn:
                # === question_detail_category 表（仅归一化该表，不影响主题型表） ===
                # 注意：'选择题'是歧义值（可能为单选也可能为多选），不可在此批量折叠为'单选题'，
                # 否则会把多选的选择题误判为单选；统一交由 repair_question_types.py 按关键词工程重检测。
                conn.execute(text("UPDATE question_detail_category SET question_type_detail='多选题' WHERE question_type_detail='不定项'"))
                conn.execute(text("UPDATE question_detail_category SET question_type_detail='论述题' WHERE question_type_detail IN ('填空题', '简答题', '案例分析题', '无')"))
                # 修复 is_objective 字段（客观题/主观题分类，含新增题型）
                conn.execute(text("UPDATE question_type SET is_objective=1 WHERE type_name IN ('单选题', '多选题', '判断题', '填空题')"))
                conn.execute(text("UPDATE question_type SET is_objective=0 WHERE type_name IN ('论述题', '写作题', '情境题')"))
                conn.commit()
            mark_applied(engine, "question_type_objective", _qt_sig)
            logger.info("题型客观性字段修复完成（保留独立题型：判断/填空/情境）")
    except Exception as e:
        logger.warning(f"题型客观性字段修复: {e}")
    # <migration:question-type-objective:end>

    # exam_record 表 exam_type 枚举值迁移：SIMULATION→SELF_TEST, PRACTICE→MOCK_EXAM
    # 修复模型定义枚举(Enum("SELF_TEST","MOCK_EXAM"))与历史数据(SIMULATION/PRACTICE)不一致问题
    # 2026-12-01 P2：同样改源码签名闸门（一次性数据修复，实测 0.3 ms，价值是不再每次启动写库）。
    # <migration:exam-record-enum:begin>
    try:
        from sqlalchemy import text as _sql_text
        from .core.schema_version import mark_applied, should_run, source_signature

        _er_sig = source_signature(
            __file__, "<migration:exam-record-enum:begin>", "<migration:exam-record-enum:end>"
        )
        if should_run(engine, "exam_record_enum", _er_sig):
            with engine.connect() as conn:
                # SQLite 的 Enum 实际存储为 TEXT，可直接 UPDATE
                conn.execute(_sql_text("UPDATE exam_record SET exam_type='SELF_TEST' WHERE exam_type='SIMULATION'"))
                conn.execute(_sql_text("UPDATE exam_record SET exam_type='MOCK_EXAM' WHERE exam_type='PRACTICE'"))
                conn.commit()
            mark_applied(engine, "exam_record_enum", _er_sig)
            logger.info("exam_record 枚举值迁移完成（SIMULATION→SELF_TEST, PRACTICE→MOCK_EXAM）")
    except Exception as e:
        logger.warning(f"exam_record 枚举值迁移: {e}")
    # <migration:exam-record-enum:end>

    # 申论金句种子数据初始化
    try:
        from .models.models import EssayQuote
        db_seed = SessionLocal()
        try:
            existing_count = db_seed.query(EssayQuote).count()
            if existing_count == 0:
                seed_quotes = [
                    EssayQuote(content="天下之事，不难于立法，而难于法之必行。", source="张居正", category="法治", author="张居正"),
                    EssayQuote(content="法者，天下之程式也，万事之仪表也。", source="管子", category="法治", author="管仲"),
                    EssayQuote(content="治国之道，必先富民。", source="管子", category="治国", author="管仲"),
                    EssayQuote(content="政之所兴在顺民心，政之所废在逆民心。", source="管子", category="民心", author="管仲"),
                    EssayQuote(content="苟日新，日日新，又日新。", source="大学", category="哲理", author="曾子"),
                    EssayQuote(content="天下为公，选贤与能，讲信修睦。", source="礼记", category="治国", author=""),
                    EssayQuote(content="民惟邦本，本固邦宁。", source="尚书", category="民心", author=""),
                    EssayQuote(content="德不孤，必有邻。", source="论语", category="品德", author="孔子"),
                    EssayQuote(content="己所不欲，勿施于人。", source="论语", category="品德", author="孔子"),
                    EssayQuote(content="穷则独善其身，达则兼济天下。", source="孟子", category="品德", author="孟子"),
                ]
                db_seed.add_all(seed_quotes)
                db_seed.commit()
                logger.info(f"申论金句种子数据初始化完成: {len(seed_quotes)} 条")
        finally:
            db_seed.close()
    except Exception as seed_err:
        logger.warning(f"金句种子数据初始化跳过: {seed_err}")

    # <migration:subject-recheck:begin>
    # 自动修复已有题目的子科目分类（将'无'重新检测分类）。
    # 2026-12-01 P1：这是一次性数据修复，原先每次启动全量重扫并把结果写回；
    # 改为源码签名闸门 —— 只有本段代码变化时才重跑一次（新导入的题目由导入链路自行分类）。
    try:
        from .core.schema_version import mark_applied, should_run, source_signature

        _sr_sig = source_signature(
            __file__, "<migration:subject-recheck:begin>", "<migration:subject-recheck:end>"
        )
        if should_run(engine, "subject_recheck", _sr_sig):
            from .api.v1.catalog.question_import import _detect_subcategory
            db = SessionLocal()
            try:
                from .models.models import QuestionBank
                uncategorized = db.query(QuestionBank).filter(
                    QuestionBank.xingce_subcategory == '无',
                    QuestionBank.shenlun_subcategory == '无',
                    QuestionBank.gongzhuan_subcategory == '无',
                    QuestionBank.status == 1
                ).all()
                if uncategorized:
                    fixed_count = 0
                    for q in uncategorized:
                        q.xingce_subcategory = _detect_subcategory(1, q.question_content or '', '') if q.subject_id == 1 else '无'
                        q.shenlun_subcategory = _detect_subcategory(2, q.question_content or '', '') if q.subject_id == 2 else '无'
                        q.gongzhuan_subcategory = _detect_subcategory(3, q.question_content or '', '') if q.subject_id == 3 else '无'
                        fixed_count += 1
                    db.commit()
                    logger.info(f"已为 {fixed_count} 道已有题目重新检测子科目分类")
            finally:
                db.close()
            mark_applied(engine, "subject_recheck", _sr_sig)
    except Exception as e:
        logger.warning(f"已有题目子科目修复跳过（可能表尚未创建）: {e}")
    # <migration:subject-recheck:end>

    os.makedirs(settings.UPLOAD_DIR, exist_ok=True)
    os.makedirs(os.path.dirname(settings.LOG_FILE), exist_ok=True)

    # 启动定时任务调度器（新闻/招考/考试日历爬取）
    try:
        import asyncio as _asyncio
        from .services.scheduler import init_scheduler, set_main_loop
        # 传递主事件循环引用，供调度器跨线程广播 WebSocket 同步事件
        set_main_loop(_asyncio.get_running_loop())
        init_scheduler()
        logger.info("定时任务调度器已启动")
    except Exception as e:
        logger.warning(f"定时任务调度器启动失败（服务继续运行）: {e}")

    # 执行种子数据初始化（模拟用户 + 默认配置）
    try:
        from scripts.admin.seed import run_seed
        run_seed()
    except Exception as e:
        logger.warning(f"种子数据初始化失败（服务继续运行）: {e}")

    # 事件消费者：F2b 开启 Outbox 后由 Dispatcher 接管，旧 Stream 消费者必须停用，
    # 否则同一事件会被判成就两次。仅当 Outbox 不可用时回退旧路径。
    consumer_task = None
    _outbox_mode = settings.FOUNDATION_ENABLED and settings.EVENT_OUTBOX_ENABLED
    if settings.EVENT_CONSUMER_ENABLED and not _outbox_mode:
        import asyncio as _consumer_asyncio
        from .services.event_consumer import consume_user_actions
        consumer_task = _consumer_asyncio.create_task(consume_user_actions())
        logger.info("事件消费者已启动")

    # 2026-11-18：商品图 BiRefNet 抠图模型后台预热（首次加载 ONNX 会话约 5~50s，
    # 放到后台线程，避免管理员第一次上传商品图时卡在半分钟以上）。pytest 下跳过。
    try:
        import sys as _sys

        if "pytest" not in _sys.modules:
            from .services import product_image as _product_image

            _product_image.warmup_background()
            logger.info("商品图抠像引擎: %s", _product_image.cutout_engine())
    except Exception as e:
        logger.warning(f"商品图抠像模型预热启动失败（不影响服务）: {e}")

    # P3：采集器是惰性的（首个事件才起线程），这里只打印开关状态，
    # 让运维在启动日志里能确认"到底有没有在记安全事件"。
    try:
        from .core import sec_events as _sec_events

        app.state.sec_events = _sec_events.stats()
        logger.info("安全事件采集: %s", app.state.sec_events)
    except Exception as e:
        logger.warning(f"安全事件采集初始化检查失败（不影响启动）: {e}")

    # P5：把 DB 里生效中的阻断动作装进内存。表为空/装载失败时退化为"不拦截"，
    # 绝不让安全动作的装载问题把整个服务卡在启动阶段。
    try:
        from .core import sec_enforce as _sec_enforce

        _enforce_stats = _sec_enforce.load_active(engine, force=True)
        app.state.sec_enforce = _enforce_stats
        logger.info("安全阻断执行器: %s", _enforce_stats)
    except Exception as e:
        logger.warning(f"安全阻断动作装载失败（本次不拦截）: {e}")

    _mark("ready")
    app.state.ready_at = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    _boot_cost = app.state.startup_ms
    logger.info("启动耗时(ms): %s", _boot_cost)

    yield

    logger.info("关闭公安联考题库系统服务...")
    if ws_watchdog_task is not None:
        import asyncio as _stop_ws_asyncio
        ws_watchdog_task.cancel()
        try:
            await ws_watchdog_task
        except _stop_ws_asyncio.CancelledError:
            logger.debug("WS 心跳巡检已停止")
        except Exception as e:
            logger.warning(f"WS 心跳巡检关闭异常: {e}")
    try:
        await ws_relay.stop()
    except Exception as e:
        logger.warning(f"WS 中继关闭异常: {e}")
    if dispatcher_task is not None:
        import asyncio as _stop_asyncio
        dispatcher_task.cancel()
        try:
            await dispatcher_task
        except _stop_asyncio.CancelledError:
            pass
        except Exception:
            pass
    if consumer_task is not None:
        import asyncio as _shutdown_asyncio
        consumer_task.cancel()
        try:
            await consumer_task
        except _shutdown_asyncio.CancelledError:
            pass
        except Exception:
            pass
    try:
        from .services.scheduler import shutdown_scheduler
        shutdown_scheduler()
    except Exception:
        pass
    # P3：退出前把内存队列里的事件尽量写完（最多 3 秒），
    # 只在有未落库事件时才等待，正常停机无额外延迟。
    try:
        from .core import sec_events as _sec_events

        _sec_events.shutdown()
        logger.info("安全事件采集已停止: %s", _sec_events.stats())
    except Exception:
        pass
    # 关闭Redis连接
    try:
        await close_redis()
    except Exception:
        pass

def _resolve_app_version() -> str:
    """应用版本号唯一来源 = 仓库根 VERSION 文件（前端由 vite 读同一个文件注入）。

    为什么不再各自硬编码：前端角标曾显示构建 SHA、后端显示启动时 git SHA，
    两串字面永不相同，用户只能读成「版本不一致」（2026-11-14 实拍 c4639296 · f88b771）。
    读不到文件时降级 0.0.0 —— 与前端同策略，绝不让版本号缺省成"unknown"互相比较。
    """
    try:
        repo_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        with open(os.path.join(repo_root, "VERSION"), "r", encoding="utf-8") as handle:
            value = handle.read().strip()
        return value or "0.0.0"
    except Exception:
        return "0.0.0"


_APP_VERSION = _resolve_app_version()

app = FastAPI(
    title="公安联考题库系统",
    description="""
## 公安联考题库系统 API

支持以下核心功能：

- **用户管理**: 学生、教师、管理员三种角色
- **题库管理**: 支持申论、行测、公安专业知识等题型
- **试卷管理**: 手动组卷、自动组卷、智能组卷
- **考试执行**: 实时监控、答题卡提交、自动评分
- **成绩分析**: 多维度分析、薄弱点识别、改进建议
- **视频资源**: 题目讲解视频上传与播放
- **大模型集成**: 智能问答、内容生成

## 协议支持

  - HTTP/HTTPS: 标准RESTful API
  - WebSocket: 实时通信、在线监考

  ## 认证方式

- JWT Bearer Token
- OAuth2.0 (支持密码模式、刷新令牌)
    """,
    version=_APP_VERSION,
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
    lifespan=lifespan
)

app.add_middleware(
    FastAPICORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

setup_middlewares(app)
register_exception_handlers(app)

app.mount("/uploads", StaticFiles(directory=settings.UPLOAD_DIR), name="uploads")
# 题目图片静态服务
import os as _os
_img_dir = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), 'static', 'questions')
_os.makedirs(_img_dir, exist_ok=True)
app.mount("/static/questions", StaticFiles(directory=_img_dir), name="question_images")
# 题组图片静态服务（申论「给定材料」等共享内容里的图）
# ★ J-1-2：与 /static/questions 物理隔离 —— 题目图在 {qid}/ 下，题组图在 {gid}/ 下，
#   两者互不覆盖。缺这个挂载会让 save_images_for_group 写出的图稳定 404（裂图）。
_grp_img_dir = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), 'static', 'question-groups')
_os.makedirs(_grp_img_dir, exist_ok=True)
app.mount("/static/question-groups", StaticFiles(directory=_grp_img_dir), name="question_group_images")
# 图片加载失败兜底占位图（前端 onerror 统一指向此处）
_images_dir = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), 'static', 'images')
_os.makedirs(_images_dir, exist_ok=True)
app.mount("/static/images", StaticFiles(directory=_images_dir), name="static_images")

app.include_router(auth.router)
app.include_router(questions.router)
app.include_router(paper_router, tags=["试卷管理"])  # paper_generation（含mode参数，优先注册）
app.include_router(papers.router, tags=["试卷管理-基础"])
app.include_router(question_import_router)
app.include_router(exams.router)
app.include_router(videos.router)
app.include_router(llm.router)
app.include_router(llm_xiaozhi.router)  # 小智工作台（流式 + Agent 工具调用，新增端点）
app.include_router(study_plan.router)
app.include_router(review.router)  # 错题遗忘曲线复习（模块4 P4，新增端点）
app.include_router(focus.router)  # 专注力记录与热力图（模块4 4-1，新增端点）
app.include_router(weekly_report.router)  # 学习周报（模块4 4-6，新增端点）
app.include_router(plan_snapshot.router)  # 方案版本快照与 diff（模块4 7-4，新增端点）
app.include_router(agent.router)
app.include_router(knowledge.router)
app.include_router(post.router)
app.include_router(decoration.router)
app.include_router(profile.router)
app.include_router(goals.router)
app.include_router(stats.router)
app.include_router(site_api.router)
app.include_router(exam_records.router, tags=["成绩记录"])
app.include_router(media.router)
# 论坛/反馈图片上传（POST /api/media/image）。
# 2026-11-02 修复：该行在 60ca515 合并时被冲突解决丢掉，导致 POST 落到
# media_assets_api 的 GET /api/media/{asset_id} 兜底路由上，返回 405。
# 注意：注册顺序必须在 media_assets 的 /{asset_id} 通配路由之前，保证先匹配到精确路径。
app.include_router(image_media.router)
app.include_router(media_assets_api.router)
app.include_router(media_assets_api.router_api)  # /api/media 别名
app.include_router(websocket_router)
app.include_router(news.router)
app.include_router(recruitment_radar.router)
app.include_router(recruitment.router)
app.include_router(calendar.router)
app.include_router(kg.router)
app.include_router(kg_growth_api.router, tags=["自生长知识图谱"])
app.include_router(practice.router)
app.include_router(quick_practice.router)
app.include_router(point_review.router)
app.include_router(import_report.router)
app.include_router(content_gaps.router)  # 内容缺口体检（v9 M7，新增端点）
app.include_router(review_api.router)
app.include_router(smart_exam.router)
app.include_router(question_actions.router)
app.include_router(forum.router)
app.include_router(wrong_questions.router)
app.include_router(notes.router)
app.include_router(collection.router)
app.include_router(quotes.router)
app.include_router(materials.router)
# 2026-11-04：徽章展示模块下线（/api/badges/* 六个端点随 badges.py 一并删除）
app.include_router(admin_api.router, tags=["管理员端"])
app.include_router(security_api.router, tags=["安全屏障"])
app.include_router(admin_approval.router, tags=["管理员端-试卷审批"])
app.include_router(admin_quotes.router, tags=["管理员端-金句"])
app.include_router(admin_news.router, tags=["管理员端-新闻"])
app.include_router(admin_review.router, tags=["管理员端-审核中心"])
app.include_router(admin_review.router_v1, tags=["管理员端-审核中心"])
app.include_router(admin_jobs.router, tags=["管理员端-招考"])
app.include_router(teacher_api.router, tags=["教师端"])
app.include_router(auth_qrcode.router, tags=["二维码登录"])
app.include_router(devices.router, tags=["设备管理"])
app.include_router(coins.router, tags=["金币"])
app.include_router(shop.router, tags=["金币商城"])
app.include_router(coupons.router, tags=["优惠券"])
app.include_router(tasks.router, tags=["任务中心"])
app.include_router(weekly_tasks_api.router, tags=["周任务"])
app.include_router(weekly_task_catalog.router, tags=["周任务设计"])
app.include_router(admin_shop.router, tags=["管理员端-金币商城"])
app.include_router(admin_shop_options.router, tags=["管理员端-商城选项"])
app.include_router(achievements.router, tags=["成就"])
app.include_router(badge_packs.router, tags=["徽章包"])
app.include_router(admin_badge.router)
app.include_router(admin_vault.router)
app.include_router(checkin.router, tags=["每日签到"])
app.include_router(feedback.router, tags=["意见反馈"])
app.include_router(feedback.admin_router, tags=["反馈管理"])
app.include_router(practice_admin.router)
app.include_router(practice_admin.admin_router)
app.include_router(practice_admin.teacher_router)
app.include_router(notifications.router)
app.include_router(forum_moderation.teacher_router)
app.include_router(forum_moderation.admin_router)
app.include_router(knowledge_ops.router)
app.include_router(content_guard_admin.router, tags=["管理员端-内容安全"])

def _resolve_app_revision() -> str:
    """读取当前代码的 git 短 SHA，供前端 /health 版本自检使用。

    为什么不用启动时间：只有同一个提交才应产生同一个值，时间戳会把
    「同版本的两次启动」误判成版本不一致。无 git 环境（容器/离线包）时降级 unknown。
    """
    try:
        import subprocess

        repo_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        result = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            timeout=3,
        )
        return result.stdout.strip() if result.returncode == 0 else "unknown"
    except Exception:
        return "unknown"


_APP_REVISION = _resolve_app_revision()
_APP_STARTED_AT = time.strftime("%Y-%m-%dT%H:%M:%S%z")


@app.get("/health", tags=["系统"])
async def health_check():
    """
    健康检查接口
    """
    return {
        "status": "healthy",
        "service": "公安联考题库系统",
        "version": _APP_VERSION,
        # 版本号（VERSION 文件）用于前后端一致性判定；revision 仅作排查细节，不参与报警
        "revision": _APP_REVISION,
        "started_at": _APP_STARTED_AT,
        # P0：大模型配置自检（只回布尔与来源名，绝不回显密钥）
        "llm_configured": _llm_configured(),
        "env_source": _ENV_SOURCE,
    }


@app.get("/readyz", tags=["系统"])
async def ready_check():
    """就绪探针（P1）：lifespan 走完才 ready。

    /health 是 liveness（进程活着即 200，可被静态 /healthz 反代命中）；
    /readyz 是 readiness（数据库迁移、FTS 校验、调度器都就绪后才 200）。
    启动预算门禁与编排探针读这个端点。
    """
    startup_ms = getattr(app.state, "startup_ms", None)
    if startup_ms is None:
        return JSONResponse(
            status_code=503,
            content={"status": "starting", "startup_ms": {}},
        )
    return {
        "status": "ready",
        "startup_ms": startup_ms,
        "ready_at": getattr(app.state, "ready_at", None),
    }


@app.get("/health/foundation", tags=["系统"])
async def foundation_health():
    """F1 一致性内核健康：outbox 积压/死信/投影延迟/最近对账（只读）。"""
    from .core.database import engine
    from .foundation.health import snapshot
    from .foundation.media_health import snapshot as media_snapshot
    from .foundation.ws_relay import ws_relay

    result = snapshot(engine, ws_relay.health())
    try:
        result["media"] = media_snapshot(engine)
    except Exception as exc:  # noqa: BLE001 - F3 健康不得影响 F1 健康返回
        result["media"] = {"status": "degraded", "detail": str(exc)}
    return result

@app.get("/metrics", tags=["系统"])
async def get_metrics():
    return metrics_collector.get_metrics_summary()

@app.get("/metrics/system", tags=["系统"])
async def get_system_metrics_endpoint():
    return get_system_metrics()

# ==================== 前端生产版本托管（SPA） ====================
# 说明：SPA 兜底 `/{full_path:path}` 必须注册在**所有路由之后**（见文件末尾），
# 否则会先匹配 `/metrics/*` 之类的系统端点。

@app.get("/metrics/endpoints", tags=["系统"])
async def get_endpoint_metrics(
    method: str = None,
    path: str = None
):
    """
    获取各端点性能指标

    - **method**: HTTP方法过滤（可选）
    - **path**: URL路径前缀过滤（可选）
    """
    return metrics_collector.get_endpoint_stats(method=method, path=path)

@app.post("/metrics/reset", tags=["系统"])
async def reset_metrics():
    """
    重置性能指标数据
    """
    metrics_collector.reset_metrics()
    return {"message": "指标已重置"}

@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    """
    全局异常处理
    """
    request_id = request.headers.get("X-Request-ID", "unknown")
    logger.error(f"全局异常 [Request-ID: {request_id}]: {str(exc)}", exc_info=True)

    return JSONResponse(
        status_code=500,
        content=create_error_response(
            status_code=500,
            message="系统内部错误，请稍后重试",
            code="INTERNAL_ERROR",
            request_id=request_id
        )
    )

@app.middleware("http")
async def metrics_middleware(request: Request, call_next):
    """
    性能监控中间件
    """
    with PerformanceMonitor.track_request(request.method, request.url.path):
        response = await call_next(request)
        return response


@app.middleware("http")
async def student_upload_readonly_guard(request: Request, call_next):
    """学生自己上传的试卷：管理端只读（用户口径，2026-11-28）。

    要求原文：「要求管理员端不能设置学生自己上传的试卷的开始/结束时间，并且不能更改
    任何信息，六个功能中只保留预览功能，即管理员端只能看到有学生上传了试卷并看内容，
    不能进行其他任何操作。」

    为什么放中间件：管理端能改一份卷的入口有 8+ 个（导题、补答案、改信息、考试开关、
    考试定时、上架下架、删原件、删资料，另有解析草稿/答案草稿/上传答案三个间接入口），
    逐个端点加守卫容易漏一个就破功。这里统一按路径拦写操作，GET（预览/列表）永远放行。
    批量接口（`/admin/batch*`）在各自处理器里逐条过滤（见 materials.py）。
    """
    try:
        # 快路径：只有"管理端改资料"的写请求才需要建会话查库
        if (request.method.upper() in ("POST", "PUT", "PATCH", "DELETE")
                and request.url.path.startswith("/api/materials/admin/")):
            from .services.material_permissions import guard_path
            from .core.database import SessionLocal

            _db = SessionLocal()
            try:
                reason = guard_path(_db, request.method, request.url.path)
            finally:
                _db.close()
        else:
            reason = None
    except Exception:          # 守卫本身出错不能把正常请求打死
        reason = None
    if reason:
        from fastapi.responses import JSONResponse

        return JSONResponse(status_code=403, content={
            "success": False, "detail": reason,
            "error": {"code": "FORBIDDEN", "message": reason, "details": {}},
        })
    return await call_next(request)

def create_app() -> FastAPI:
    return app


# ==================== 前端生产版本托管（SPA） ====================
# 2026-11-29（合并后修）：这段必须放在**所有路由之后**注册。
# 原来它写在 `/metrics/*` 之前，导致 SPA 的 `/{full_path:path}` 兜底先匹配，
# 构建过前端后 `GET /metrics/endpoints` 会返回 index.html 而不是 JSON
# （tests/test_api.py 里那条 strict xfail 记的就是这个真实缺陷）。
import os.path as _ospath

_dist = _ospath.join(
    _ospath.dirname(_ospath.dirname(_ospath.dirname(_ospath.abspath(__file__)))), 'dist')
if _ospath.exists(_dist):
    # 托管 JS/CSS 等静态资源
    _assets = _ospath.join(_dist, 'assets')
    if _ospath.exists(_assets):
        app.mount("/assets", StaticFiles(directory=_assets), name="spa_assets")

    from fastapi.responses import FileResponse as _FileResponse, JSONResponse as _JSONResponse
    _index_html = _ospath.join(_dist, 'index.html')

    @app.get("/{full_path:path}")
    async def spa_fallback(full_path: str):
        """所有非 API 路径返回前端 index.html，由 Vue Router 接管路由。
        /api/* 路径返回 404 JSON，避免前端解析 HTML 出错。"""
        if full_path.startswith("api/"):
            return _JSONResponse(status_code=404, content={"detail": "Not Found"})
        # dist 目录在、index.html 缺失时 FileResponse 会抛 FileNotFoundError 变 500
        # （本地"只跑后端没 build 前端"必然踩到）→ 明确回 404 + 提示。
        if not _ospath.isfile(_index_html):
            return _JSONResponse(
                status_code=404,
                content={"detail": "前端未构建：dist/index.html 不存在（先执行 npm run build）"},
            )
        file_path = _ospath.join(_dist, full_path)
        if full_path and _ospath.isfile(file_path):
            return _FileResponse(file_path)
        return _FileResponse(_index_html)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "app.main:app",
        host=settings.HOST,
        port=settings.PORT,
        # 关闭热重载：reload 模式下 worker 重启会 RST 所有已建立连接，
        # 导致前端 Vite 代理/WebSocket 报 ECONNRESET 并崩溃（详见 proxy.config.ts 注释）。
        # 需要热重载时请通过命令行显式 `uvicorn app.main:app --reload` 启动。
        reload=False,
        log_level=settings.LOG_LEVEL.lower(),
        ssl_certfile=None,
        ssl_keyfile=None
    )
