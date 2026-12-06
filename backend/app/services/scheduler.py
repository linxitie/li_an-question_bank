"""
APScheduler 定时任务管理
每日 24:00（北京时间）触发新闻、招考、考试日历爬取
"""

import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from .exam_reminder_service import REMIND_HOUR

logger = logging.getLogger(__name__)

# 北京时间时区
CST = timezone(timedelta(hours=8))

scheduler = BackgroundScheduler(
    timezone=CST,
    # 电脑睡眠/休眠后允许补跑最近一次任务；coalesce 防止多次补跑叠加。
    job_defaults={
        "misfire_grace_time": None,
        "coalesce": True,
        "max_instances": 1,
    },
)

# ========== 主事件循环引用（供跨线程 WebSocket 广播） ==========
# scheduler 运行在独立线程，WebSocket 对象绑定在 FastAPI 主事件循环，
# 跨线程广播必须通过 run_coroutine_threadsafe 提交到主循环。
_main_loop = None


def set_main_loop(loop):
    """由 main.py 的 lifespan 调用，传入主事件循环引用"""
    global _main_loop
    _main_loop = loop


def _broadcast_sync(message: str = "sync", data: Optional[dict] = None):
    """数据更新后广播同步事件，通知前端刷新（跨线程安全）

    Args:
        message: 面向用户/前端的简短说明（如「题目更新」）
        data: 可选的结构化补充信息（如 {"scope","subject_id","count"}）。
              只应包含统计信息，禁止放入题目正文等敏感内容。
              为 None 时保持既有行为（仅带 message），向后兼容。
    """
    _dispatch_sync(None, message, data)


def _broadcast_personal_sync(user_id: int, message: str = "sync", data: Optional[dict] = None):
    """定向广播同步事件给**单个用户**的所有连接（跨线程安全）

    与 `_broadcast_sync` 的区别：练习记录、目标进度这类数据是**私有**的，
    用 `broadcast_all` 会让全部在线用户都收到事件并各自重拉数据 ——
    既浪费带宽，也会通过「谁在练习」的刷新行为泄露他人的活跃信号。

    Args:
        user_id: 目标用户 id
        message: 面向前端的简短说明
        data: 可选的结构化补充信息，只应含统计量（如 {"scope","count"}），
              禁止放入题目正文等敏感内容。
    """
    _dispatch_sync(user_id, message, data)


def _dispatch_sync(user_id: Optional[int], message: str, data: Optional[dict]):
    """广播同步事件的共同实现

    Args:
        user_id: 为 None 时广播给所有人；为 int 时只发给该用户
    """
    try:
        from ..foundation.ws_relay import ws_relay

        payload_data = {"message": message}
        if data:
            payload_data.update(data)
        # v2：scope 由 data.scope 给出（缺省 global），便于前端按作用域去重；
        # 发送经 ws_relay，多 worker 时可跨进程送达。
        ws_relay.emit(
            "sync",
            data=payload_data,
            scope=payload_data.get("scope") or "global",
            user_ids=None if user_id is None else [user_id],
        )
    except Exception as e:
        # 广播失败绝不影响主业务流程（如题目导入、练习记录），仅记录告警
        logger.warning(f"广播同步事件失败: {e}")


def init_scheduler():
    """初始化并启动定时任务调度器"""
    from .difficulty import update_all_difficulties
    from .exam_scraper import scrape_all_exams
    from .news_collector import collect_all_sources

    # 包装：爬取完成后广播同步事件（通知前端刷新）
    def _export_news(db):
        from pathlib import Path

        from ..core.config import settings
        from .news_obsidian_export import export_news_board

        try:
            report = export_news_board(db, Path(settings.VAULT_PATH_NEWS), dry_run=False)
            logger.info("新闻 Obsidian 导出: %s", report)
        except Exception:
            logger.exception("新闻 Obsidian 导出失败")

    def _export_quotes(db):
        from .obsidian_export import export_all

        try:
            report = export_all(db, None, dry_run=False)
            logger.info("金句 Obsidian 导出: %s", report)
        except Exception:
            logger.exception("金句 Obsidian 导出失败")

    def _export_jobs(db):
        from pathlib import Path

        from ..core.config import settings
        from .recruitment_obsidian_export import export_jobs

        try:
            report = export_jobs(db, Path(settings.VAULT_PATH_JOB), dry_run=False)
            logger.info("招考 Obsidian 导出: %s", report)
        except Exception:
            logger.exception("招考 Obsidian 导出失败")

    def _news_with_broadcast():
        from ..core.database import SessionLocal

        db = SessionLocal()
        try:
            collect_all_sources(db, limit=5, dry_run=False)
            _export_news(db)
        finally:
            db.close()
        _broadcast_sync("新闻更新")

    def _quotes_with_broadcast():
        from ..core.database import SessionLocal
        from .quote_external_collector import collect_external_quotes

        db = SessionLocal()
        try:
            reports = collect_external_quotes(db, dry_run=False, max_articles=5)
            logger.info(
                "金句外部来源采集完成: %s",
                [
                    {
                        "source": report["source"],
                        "links": report["links"],
                        "inserted": report["inserted"],
                        "duplicates": report["duplicates"],
                        "errors": len(report["errors"]),
                    }
                    for report in reports
                ],
            )
            _export_quotes(db)
        except Exception:
            logger.exception("金句外部来源采集失败")
        finally:
            db.close()
        _broadcast_sync("金句更新")

    def _news_summary_with_broadcast():
        from ..core.database import SessionLocal
        from .news_summary_queue import run_summary_queue

        db = SessionLocal()
        try:
            report = run_summary_queue(db, limit=5, dry_run=False)
            logger.info(
                "新闻摘要队列: total=%s processed=%s failed=%s",
                report.get("total"),
                report.get("processed"),
                report.get("failed"),
            )
        except Exception:
            logger.exception("新闻摘要 worker 失败")
        finally:
            db.close()
        _broadcast_sync("新闻摘要更新")

    def _recruitment_with_broadcast():
        from ..core.database import SessionLocal
        from .recruitment_source_collector import collect_all_recruitment_sources

        db = SessionLocal()
        try:
            # limit 由 RECRUITMENT_COLLECT_LIMIT 配置决定（默认 20，原硬编码 5）
            reports = collect_all_recruitment_sources(db, dry_run=False)
            logger.info(
                "招考来源采集完成: %s",
                [
                    {
                        "source": report["source"],
                        "links": report["links"],
                        "inserted": report["inserted"],
                        "errors": len(report["errors"]),
                    }
                    for report in reports
                ],
            )
            _export_jobs(db)
        except Exception:
            logger.exception("招考来源采集失败")
        finally:
            db.close()
        _broadcast_sync("招考信息更新")

    def _job_reminders_with_broadcast():
        from ..core.database import SessionLocal
        from .recruitment_reminder_service import dispatch_job_reminders

        db = SessionLocal()
        try:
            report = dispatch_job_reminders(db)
            logger.info("招考提醒派发: %s", report)
        except Exception:
            logger.exception("招考提醒派发失败")
        finally:
            db.close()
        _broadcast_sync("招考提醒")

    def _exam_reminders_with_broadcast():
        from ..core.database import SessionLocal
        from .exam_reminder_service import run_exam_reminders

        db = SessionLocal()
        try:
            report = run_exam_reminders(db)
            logger.info("考试日历截止提醒: %s", report)
        except Exception:
            logger.exception("考试日历截止提醒失败")
        finally:
            db.close()

    def _exams_with_broadcast():
        scrape_all_exams()
        _broadcast_sync("考试日历更新")

    # 每日 08:00 / 18:00（北京时间）采集白名单新闻
    scheduler.add_job(
        _news_with_broadcast,
        trigger=CronTrigger(hour="8,18", minute=0, timezone=CST),
        id="collect_news_8_18",
        name="每日新闻采集 08:00/18:00",
        replace_existing=True,
    )
    # 每日 08:00 / 18:00 采集金句外部来源
    scheduler.add_job(
        _quotes_with_broadcast,
        trigger=CronTrigger(hour="8,18", minute=0, timezone=CST),
        id="collect_quotes_8_18",
        name="每日金句采集 08:00/18:00",
        replace_existing=True,
    )
    # 摘要 worker 与抓取完全分离：每分钟处理一小批 processing/pending 新闻。
    scheduler.add_job(
        _news_summary_with_broadcast,
        trigger=IntervalTrigger(minutes=1),
        id="news_summary_worker",
        name="新闻 AI 摘要队列 worker",
        replace_existing=True,
        coalesce=True,
        max_instances=1,
    )
    scheduler.add_job(
        _recruitment_with_broadcast,
        trigger=CronTrigger(hour="8,18", minute=0, timezone=CST),
        id="scrape_recruitment",
        name="招考官方来源采集 08:00/18:00",
        replace_existing=True,
    )
    scheduler.add_job(
        _job_reminders_with_broadcast,
        trigger=CronTrigger(hour="*", minute=5, timezone=CST),
        id="dispatch_job_reminders",
        name="招考截止提醒派发",
        replace_existing=True,
    )
    scheduler.add_job(
        _exam_reminders_with_broadcast,
        trigger=CronTrigger(hour=REMIND_HOUR, minute=0, timezone=CST),
        id="exam_deadline_reminders",
        name="考试日历收藏截止提醒 08:00",
        replace_existing=True,
        coalesce=True,
        max_instances=1,
    )
    scheduler.add_job(
        _exams_with_broadcast,
        trigger=CronTrigger(hour=0, minute=0, timezone=CST),
        id="scrape_exams",
        name="考试日历爬取+清理",
        replace_existing=True,
    )

    # 2026-11-18：知识图谱 Obsidian 自生长库每日刷新（07:10，避开 07:00 金句采集）
    def _refresh_kg_vault():
        try:
            from app.services import kg_vault_export

            result = kg_vault_export.export_vault()
            logger.info(
                "知识图谱 Obsidian 刷新完成: users=%s notes=%s",
                result.get("users"), result.get("notes"),
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("知识图谱 Obsidian 刷新失败: %s", exc)

    scheduler.add_job(
        _refresh_kg_vault,
        trigger=CronTrigger(hour=7, minute=10, timezone=CST),
        id="refresh_kg_vault",
        name="知识图谱 Obsidian 每日刷新 07:10",
        replace_existing=True,
    )

    # 每日 02:00（北京时间）执行 IRT 难度更新（在爬取完成后，避开高峰期）
    scheduler.add_job(
        update_all_difficulties,
        trigger=CronTrigger(hour=2, minute=0, timezone=CST),
        id="update_difficulties",
        name="每日IRT难度更新",
        replace_existing=True,
    )

    # 每日 03:30（北京时间）内容安全知识库自维护：
    # 红队找盲区 → 跨层对账 → 导出 Obsidian 待审队列。
    # 离线链路，任何一步失败都只告警，不影响实时审核。
    def _content_guard_maintenance():
        from ..core.database import SessionLocal
        from .content_guard import obsidian, reconcile, redteam

        db = SessionLocal()
        try:
            redteam.run(db, limit=50)
            reconcile.run(db)
            obsidian.export_all(db)
            db.commit()
            logger.info("内容安全知识库自维护完成")
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            logger.warning(f"内容安全知识库自维护失败: {exc}")
        finally:
            db.close()

    scheduler.add_job(
        _content_guard_maintenance,
        trigger=CronTrigger(hour=3, minute=30, timezone=CST),
        id="content_guard_maintenance",
        name="敏感词知识库自维护（红队/对账/投影）",
        replace_existing=True,
    )

    # 每日 03:00（北京时间）清回收站里超过 7 天的资料（D81，2026-11-26）。
    # 之前只有"懒清理"——用户打开回收站时才顺带清，不进回收站就永远不清，
    # 与"删除后保留 7 天、到期自动清理"的口径不符。
    def _material_recycle_purge():
        from ..api.v1.library.materials import _purge_expired_recycle_all
        from ..core.database import SessionLocal

        db = SessionLocal()
        try:
            n = _purge_expired_recycle_all(db)
            logger.info(f"回收站到期清理完成：删除 {n} 条")
        except Exception as exc:  # noqa: BLE001 - 定时任务失败不影响主流程
            db.rollback()
            logger.warning(f"回收站到期清理失败: {exc}")
        finally:
            db.close()

    scheduler.add_job(
        _material_recycle_purge,
        trigger=CronTrigger(hour=3, minute=0, timezone=CST),
        id="material_recycle_purge",
        name="回收站到期清理（保留 7 天）",
        replace_existing=True,
    )

    # 每日 03:10（北京时间）金币到期清零（2026-11-04 M1）
    # 金币有效期 12 个月滚动清零：把 expire_at 已过的批次剩余额度扣掉并写 EXPIRE 流水。
    def _expire_coins():
        from ..core.database import SessionLocal
        from .coin_ledger import expire_due

        db = SessionLocal()
        try:
            report = expire_due(db)
            logger.info(f"金币到期清零完成: {report}")
        except Exception as exc:  # noqa: BLE001 - 定时任务失败不影响主流程
            db.rollback()
            logger.warning(f"金币到期清零失败: {exc}")
        finally:
            db.close()

    scheduler.add_job(
        _expire_coins,
        trigger=CronTrigger(hour=3, minute=10, timezone=CST),
        id="expire_coins",
        name="金币到期清零（12 个月滚动）",
        replace_existing=True,
    )

    # 每周一 00:05（北京时间）重建周任务置顶池（2026-11-05 M2）
    def _rebuild_weekly_pool():
        from ..core.database import SessionLocal
        from .weekly_tasks import ensure_week_pool

        db = SessionLocal()
        try:
            rows = ensure_week_pool(db)
            logger.info(f"周任务置顶池重建完成: {len(rows)} 条")
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            logger.warning(f"周任务置顶池重建失败: {exc}")
        finally:
            db.close()

    scheduler.add_job(
        _rebuild_weekly_pool,
        trigger=CronTrigger(day_of_week="mon", hour=0, minute=5, timezone=CST),
        id="rebuild_weekly_pool",
        name="周任务置顶池（每周一 00:05）",
        replace_existing=True,
    )

    # 每日 03:20（北京时间）把过期的未完成周任务置为已失效
    def _expire_weekly_tasks():
        from datetime import datetime as _dt

        from ..core.database import SessionLocal
        from ..models.models import Task, UserTaskProgress
        from .weekly_tasks import week_key

        db = SessionLocal()
        try:
            week = week_key()
            rows = (
                db.query(UserTaskProgress, Task)
                .join(Task, Task.task_id == UserTaskProgress.task_id)
                .filter(
                    Task.t_type == "weekly",
                    UserTaskProgress.period_key != week,
                    UserTaskProgress.claimed == 0,
                    UserTaskProgress.expired == 0,
                )
                .all()
            )
            for prog, _task in rows:
                prog.expired = 1
            db.commit()
            if rows:
                logger.info(f"周任务失效处理: {len(rows)} 条")
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            logger.warning(f"周任务失效处理失败: {exc}")
        finally:
            db.close()

    scheduler.add_job(
        _expire_weekly_tasks,
        trigger=CronTrigger(hour=3, minute=20, timezone=CST),
        id="expire_weekly_tasks",
        name="周任务失效处理（每日 03:20）",
        replace_existing=True,
    )

    # 每 10 分钟取消到期置顶（2026-11-10）
    def _expire_forum_pins():
        from ..core.database import SessionLocal
        from .forum_pin import expire_due

        db = SessionLocal()
        try:
            expire_due(db)
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            logger.warning(f"过期置顶清理失败: {exc}")
        finally:
            db.close()

    scheduler.add_job(
        _expire_forum_pins,
        trigger=IntervalTrigger(minutes=10),
        id="expire_forum_pins",
        name="过期置顶自动取消（每 10 分钟）",
        replace_existing=True,
    )

    # 每日 03:30（北京时间）自生长知识图谱热度衰减（2026-11-05 M3）
    def _decay_kg():
        from ..core.database import SessionLocal
        from .kg_growth import decay

        db = SessionLocal()
        try:
            report = decay(db)
            logger.info(f"知识图谱衰减完成: {report}")
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            logger.warning(f"知识图谱衰减失败: {exc}")
        finally:
            db.close()

    # 每日 03:40（北京时间）摘除已过期的头像框（2026-11-05）
    def _expire_decorations():
        from ..core.database import SessionLocal
        from .decoration_expiry import expire_all

        db = SessionLocal()
        try:
            report = expire_all(db)
            if report["removed"]:
                logger.info("头像框到期处理: %s", report)
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            logger.warning("头像框到期处理失败: %s", exc)
        finally:
            db.close()

    scheduler.add_job(
        _expire_decorations,
        trigger=CronTrigger(hour=3, minute=40, timezone=CST),
        id="expire_decorations",
        name="头像框到期摘除（每日 03:40）",
        replace_existing=True,
    )

    scheduler.add_job(
        _decay_kg,
        trigger=CronTrigger(hour=3, minute=30, timezone=CST),
        id="decay_kg_heat",
        name="知识图谱热度衰减（每日 03:30）",
        replace_existing=True,
    )

    # 2026-11-09：Obsidian 词表自动同步（每 10 分钟，文件变化才导入）
    def _sync_vault_lexicons():
        from ..core.database import SessionLocal
        from .content_guard.vault_sync import sync_if_changed

        db = SessionLocal()
        try:
            report = sync_if_changed(db)
            if report.get("changed"):
                logger.info("Obsidian 词表同步: %s", report)
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            logger.warning("Obsidian 词表同步失败: %s", exc)
        finally:
            db.close()

    scheduler.add_job(
        _sync_vault_lexicons,
        trigger=CronTrigger(minute="*/10", timezone=CST),
        id="sync_vault_lexicons",
        name="Obsidian 敏感词表同步（每 10 分钟）",
        replace_existing=True,
    )

    # 2026-12-06：管理台待审队列 ↔ 用户 Obsidian（P0）
    # 导出待审提案/判定到 CONTENT_GUARD_VAULT；若开启自动导入，
    # 把 Obsidian 里勾选「通过/拒绝」的文件回写数据库，省掉手动点导入。
    def _auto_sync_obsidian_reviews():
        from ..core.config import settings
        if not getattr(settings, "CONTENT_GUARD_AUTO_IMPORT", False):
            return
        if not str(getattr(settings, "CONTENT_GUARD_VAULT", "") or "").strip():
            logger.warning("CONTENT_GUARD_AUTO_IMPORT 已开启，但 CONTENT_GUARD_VAULT 未配置")
            return
        from ..core.database import SessionLocal
        from .content_guard import obsidian

        db = SessionLocal()
        try:
            report = obsidian.auto_sync(db)
            exported = report.get("export") or {}
            imported = report.get("import") or {}
            if exported.get("written") or imported.get("processed"):
                logger.info("Obsidian 待审自动同步: %s", report)
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            logger.warning("Obsidian 待审自动同步失败: %s", exc)
        finally:
            db.close()

    from ..core.config import settings as _cg_settings

    _cg_minutes = int(getattr(_cg_settings, "CONTENT_GUARD_AUTO_IMPORT_MINUTES", 3) or 3)
    _cg_minutes = max(1, min(59, _cg_minutes))
    scheduler.add_job(
        _auto_sync_obsidian_reviews,
        trigger=CronTrigger(minute=f"*/{_cg_minutes}", timezone=CST),
        id="obsidian_review_auto_sync",
        name="Obsidian 待审自动同步（导出+导入）",
        replace_existing=True,
    )

    # P3 安全事件：规则影子运行（每 10 分钟）
    # 只读事件表 → 写 sec_alert，不做任何拦截。规则进入 shadow 阶段后，
    # fp_rate 就来自这里的命中数；没有这段，"规则生效"永远只是文档上的话。
    def _sec_rules_shadow():
        from ..core.database import engine
        from ..core import sec_events
        from .security_rules import evaluate, persist

        try:
            # 先把内存队列里尚未落库的事件刷出去：采集是 2 s 批量写，
            # 不刷就会漏掉扫描前最后 2 s 的攻击，短窗口规则（5 分钟）尤其敏感。
            sec_events.flush(timeout_s=5.0)
            # P4：追加运行时三项扫描器（资源/出站熵/提示注入），实测 <1 s，
            # 所以跟着 10 分钟节拍跑；文件级五项另有每日 03:45 的全量任务。
            result = evaluate(engine, days=1, scan="light")
            n = persist(engine, result)
            if n:
                logger.info("安全规则影子运行: %d 条告警（评估 %d 规则）",
                            n, result.get("rules_executable", 0))
            if result.get("errors"):
                logger.warning("安全规则执行报错: %s", result["errors"])
        except Exception as exc:  # noqa: BLE001 - 影子运行失败不影响业务
            logger.warning("安全规则影子运行失败: %s", exc)

    scheduler.add_job(
        _sec_rules_shadow,
        trigger=CronTrigger(minute="*/10", timezone=CST),
        id="sec_rules_shadow",
        name="安全检测规则影子运行（每 10 分钟）",
        replace_existing=True,
    )

    # P4 安全扫描器：文件级五项（上传可执行/硬编码密钥/依赖/完整性/静态缺陷）
    # 每日 03:45 全量跑一次。放凌晨是因为完整性巡检要遍历 app/data/static/src/.vtj，
    # 实测 7~8 秒（有文件数上限保护），不适合放进 10 分钟节拍。
    def _sec_scan_full():
        from ..core.database import engine
        from .security_rules import evaluate, persist

        try:
            result = evaluate(engine, days=1, scan="all")
            n = persist(engine, result)
            logger.info("安全扫描器全量运行: %d 条告警（%d 项扫描器）",
                        n, len(result.get("scan", {}).get("scanners_ran") or []))
            if result.get("errors"):
                logger.warning("安全扫描器报错: %s", result["errors"])
        except Exception as exc:  # noqa: BLE001
            logger.warning("安全扫描器全量运行失败: %s", exc)

    scheduler.add_job(
        _sec_scan_full,
        trigger=CronTrigger(hour=3, minute=45, timezone=CST),
        id="sec_scan_full",
        name="安全扫描器全量巡检（每日 03:45）",
        replace_existing=True,
    )

    # P3 安全事件：历史数据分档清理（每日 03:15）
    # 接口 14 天 / 登录 180 天 / 审计 365 天。不做这件事，事件表会无限增长，
    # 半年后又会变成一个新的"启动/查询变慢"来源。
    def _sec_events_retention():
        from ..core.database import engine
        from .security_rules import retention

        try:
            deleted = retention(engine)
            if any(deleted.values()):
                logger.info("安全事件分档清理: %s", deleted)
        except Exception as exc:  # noqa: BLE001
            logger.warning("安全事件分档清理失败: %s", exc)

    scheduler.add_job(
        _sec_events_retention,
        trigger=CronTrigger(hour=3, minute=15, timezone=CST),
        id="sec_events_retention",
        name="安全事件分档清理（接口14天/登录180天/审计365天）",
        replace_existing=True,
    )

    # P5 阻断执行器节拍（每 60 秒）：过期清理 + 告警→动作。
    # off 模式（默认）下两件事都是空转，开销可以忽略；开启后这也是
    # "跨进程看到 CLI/API 动作变化"的唯一通道（内存态按 DB 重载）。
    def _sec_enforce_tick():
        from ..core.database import engine
        from ..core import sec_enforce
        from .sec_policy import propose_from_alerts

        try:
            expired = sec_enforce.expire_due(engine)
            if expired:
                logger.info("安全动作到期: %d 条", expired)
            # 无条件按 DB 重载内存态：这是跨进程（CLI / 另一实例）看到动作
            # 变化的唯一通道，代价是一条 SELECT，与模式无关。
            sec_enforce.load_active(engine, force=True)
            when = sec_enforce.current_mode()
            if when == "off":
                return
            result = propose_from_alerts(engine)
            if result.get("applied") or result.get("pending") or result.get("observed"):
                logger.info("安全阻断策略: %s", {k: result[k] for k in
                            ("mode", "applied", "pending", "observed", "skipped")})
            if result.get("paused"):
                logger.warning("安全阻断策略已熔断，转人工处理")
            if result.get("errors"):
                logger.warning("安全阻断策略报错: %s", result["errors"])
        except Exception as exc:  # noqa: BLE001 - 安全动作失败不影响业务
            logger.warning("安全阻断节拍失败: %s", exc)

    scheduler.add_job(
        _sec_enforce_tick,
        trigger=IntervalTrigger(seconds=60),
        id="sec_enforce_tick",
        name="安全阻断执行器节拍（60秒）",
        replace_existing=True,
        coalesce=True,
        max_instances=1,
    )

    # 模块4 v2：每日 20:00 站内提醒——今日任务未完成的用户
    def _remind_unfinished_tasks():
        from datetime import datetime as _dt

        from ..core.database import SessionLocal
        from ..models.models import StudyGoal, UserNotify

        db = SessionLocal()
        try:
            today = _dt.now().strftime("%Y-%m-%d")
            rows = (
                db.query(StudyGoal)
                .filter(
                    StudyGoal.status == 1,
                    StudyGoal.task_date == today,
                    StudyGoal.is_completed == 0,
                )
                .all()
            )
            users = {}
            for r in rows:
                users.setdefault(r.user_id, 0)
                users[r.user_id] += 1
            for uid, n in users.items():
                existing = (
                    db.query(UserNotify)
                    .filter(
                        UserNotify.user_id == uid,
                        UserNotify.notify_type == "task_remind",
                        UserNotify.create_time
                        >= _dt.now().replace(hour=0, minute=0, second=0, microsecond=0),
                    )
                    .first()
                )
                if existing:
                    continue  # 当日已提醒过，不重复打扰
                db.add(
                    UserNotify(
                        user_id=uid,
                        content=f"今天还有 {n} 个学习任务未完成，快去完成并领取金币吧！",
                        notify_type="task_remind",
                    )
                )
            db.commit()
        except Exception as _e:
            import logging

            logging.getLogger(__name__).warning("每日任务提醒失败: %s", _e)
        finally:
            db.close()

    scheduler.add_job(
        _remind_unfinished_tasks,
        trigger=CronTrigger(hour=20, minute=0, timezone=CST),
        id="task_remind",
        name="每日任务未完成提醒",
        replace_existing=True,
    )

    # 每日 03:00 清理过期斩题记录
    def cleanup_expired_zhanti():
        """清理过期的斩题记录（auto_delete_time < now 的记录物理删除）"""
        from ..core.database import SessionLocal
        from ..models.models import WrongQuestionPersonal

        db = SessionLocal()
        try:
            expired = (
                db.query(WrongQuestionPersonal)
                .filter(
                    WrongQuestionPersonal.is_cut == 1,
                    WrongQuestionPersonal.auto_delete_time < datetime.now(),
                )
                .all()
            )
            for wq in expired:
                db.delete(wq)
            db.commit()
            if expired:
                logger.info(f"已清理 {len(expired)} 条过期斩题记录")
        except Exception as e:
            logger.error(f"清理斩题记录失败: {e}")
            db.rollback()
        finally:
            db.close()

    scheduler.add_job(
        cleanup_expired_zhanti,
        trigger=CronTrigger(hour=3, minute=0, timezone=CST),
        id="cleanup_zhanti",
        name="每日清理过期斩题",
        replace_existing=True,
    )

    # 每日 04:00 清理超期暂存图（F-2 配套：导入确认后暂存扁平图不再即时删除，
    # 改为按时间延迟回收，避免重复导入同一文档时 text_cache 命中而图已删）
    def cleanup_stale_staged():
        from ..services.question_ingest.images import cleanup_stale_staged_images

        cleanup_stale_staged_images(max_age_days=7)

    scheduler.add_job(
        cleanup_stale_staged,
        trigger=CronTrigger(hour=4, minute=0, timezone=CST),
        id="cleanup_staged_images",
        name="每日清理超期暂存图",
        replace_existing=True,
    )

    # 每周日 20:30 复盘提醒（长期陪伴：统计本周完成 + 提示复盘调整下周计划）
    def _weekly_review_remind():
        from datetime import datetime as _dt
        from datetime import timedelta as _td

        from ..core.database import SessionLocal
        from ..models.models import StudyGoal, UserNotify

        db = SessionLocal()
        try:
            now = _dt.now()
            monday = (now - _td(days=now.weekday())).replace(
                hour=0, minute=0, second=0, microsecond=0
            )
            week_key = monday.strftime("%Y-%m-%d")
            users_with_tasks = (
                db.query(StudyGoal.user_id)
                .filter(StudyGoal.status == 1, StudyGoal.task_date >= week_key)
                .distinct()
                .all()
            )
            for (uid,) in users_with_tasks:
                done = (
                    db.query(StudyGoal)
                    .filter(
                        StudyGoal.user_id == uid,
                        StudyGoal.status == 1,
                        StudyGoal.task_date >= week_key,
                        StudyGoal.is_completed == 1,
                    )
                    .count()
                )
                total = (
                    db.query(StudyGoal)
                    .filter(
                        StudyGoal.user_id == uid,
                        StudyGoal.status == 1,
                        StudyGoal.task_date >= week_key,
                    )
                    .count()
                )
                existing = (
                    db.query(UserNotify)
                    .filter(
                        UserNotify.user_id == uid,
                        UserNotify.notify_type == "weekly_review",
                        UserNotify.create_time >= monday,
                    )
                    .first()
                )
                if existing:
                    continue
                db.add(
                    UserNotify(
                        user_id=uid,
                        content=f"【本周复盘】本周共 {total} 个任务，完成 {done} 个。周日花 30 分钟总结薄弱点，可让联考小智帮你调整下周计划。",
                        notify_type="weekly_review",
                    )
                )
            db.commit()
        except Exception as _e:
            import logging

            logging.getLogger(__name__).warning("每周复盘提醒失败: %s", _e)
        finally:
            db.close()

    scheduler.add_job(
        _weekly_review_remind,
        trigger=CronTrigger(day_of_week="sun", hour=20, minute=30, timezone=CST),
        id="weekly_review",
        name="每周复盘提醒",
        replace_existing=True,
    )

    # 每日 03:30 论坛回收站审计（只统计与写审计日志，不自动删除）
    def audit_forum_recycle():
        from ..core.database import SessionLocal
        from ..services.forum_audit import run_forum_recycle_audit

        db = SessionLocal()
        try:
            stats = run_forum_recycle_audit(db)
            logger.info(f"论坛回收站审计完成: {stats}")
        except Exception as exc:  # noqa: BLE001
            logger.error(f"论坛回收站审计失败: {exc}")
            db.rollback()
        finally:
            db.close()

    scheduler.add_job(
        audit_forum_recycle,
        trigger=CronTrigger(hour=3, minute=30, timezone=CST),
        id="audit_forum_recycle",
        name="每日论坛回收站审计",
        replace_existing=True,
    )

    def purge_forum_recycle():
        """回收站保留 30 天，超期物理删除（帖子 + 其评论）。"""
        from ..core.database import SessionLocal
        from .forum_recycle import purge_expired

        db = SessionLocal()
        try:
            result = purge_expired(db)
            logger.info("论坛回收站到期清理完成: %s", result)
        except Exception as exc:  # noqa: BLE001
            logger.error("论坛回收站到期清理失败: %s", exc)
            db.rollback()
        finally:
            db.close()

    scheduler.add_job(
        purge_forum_recycle,
        trigger=CronTrigger(hour=3, minute=40, timezone=CST),
        id="purge_forum_recycle",
        name="论坛回收站 30 天到期清理",
        replace_existing=True,
    )

    # M3：艾宾浩斯复习提醒（08:30 主提醒；17:30 只对"逾期≥3 天"的用户二次提醒）
    def _remind_review_due(bump_overdue: bool = False):
        from ..core.database import SessionLocal
        from .review_scheduler import remind_all

        db = SessionLocal()
        try:
            result = remind_all(db)
            if bump_overdue:
                logger.info("复习提醒（逾期升级）: %s", result)
            else:
                logger.info("复习提醒: %s", result)
        except Exception as e:  # noqa: BLE001
            db.rollback()
            logger.warning("复习提醒任务失败: %s", e)
        finally:
            db.close()

    scheduler.add_job(
        _remind_review_due,
        trigger=CronTrigger(hour=8, minute=30, timezone=CST),
        id="review_remind_morning",
        name="复习提醒（每日 08:30）",
        replace_existing=True,
    )
    scheduler.add_job(
        lambda: _remind_review_due(bump_overdue=True),
        trigger=CronTrigger(hour=17, minute=30, timezone=CST),
        id="review_remind_evening",
        name="复习强提醒-逾期升级（每日 17:30）",
        replace_existing=True,
    )

    scheduler.start()
    logger.info("定时任务调度器已启动（每日 24:00 CST）")

    # 启动时立即执行一次（延迟 30 秒，等数据库就绪）
    def _initial_run():
        # 按耗时从短到长串行执行：金句/招考/考试先跑完并入库，
        # 新闻采集（v2 collect_all_sources 串行爬 50+ 源、单源超时 20s）放到最后，
        # 避免它拖住其它数据更新。仍保持串行，防止与其它任务并发写库导致 locked。
        # 每个子任务独立 try/except：单个失败不影响其余任务继续执行。
        logger.info("执行首次全量爬取...")
        steps = [
            ("考试日历提醒", _exam_reminders_with_broadcast),
            ("金句采集", _quotes_with_broadcast),
            ("招考采集", _recruitment_with_broadcast),
            ("考试日历", scrape_all_exams),
            ("新闻采集", _news_with_broadcast),
        ]
        for name, step in steps:
            try:
                logger.info("首次全量爬取 - %s 开始", name)
                step()
                logger.info("首次全量爬取 - %s 完成", name)
            except Exception:
                logger.exception(
                    "首次全量爬取 - %s 失败（服务继续运行，不影响其余任务）", name
                )
        logger.info("首次全量爬取完成")

    scheduler.add_job(
        _initial_run,
        trigger="date",
        run_date=datetime.now(CST) + timedelta(seconds=30),
        id="initial_scrape",
        name="首次全量爬取",
    )


def shutdown_scheduler():
    """关闭调度器"""
    if scheduler.running:
        scheduler.shutdown(wait=False)
        logger.info("定时任务调度器已关闭")
