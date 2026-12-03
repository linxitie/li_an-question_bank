"""R2 新闻 Schema Guard：新表、扩列、分类种子与 FTS5 trigram。"""

from __future__ import annotations

import logging
import os
from time import perf_counter

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

from .database import Base
from .news_sources import NEWS_SOURCES

logger = logging.getLogger(__name__)

NEWS_COLUMNS = (
    ("category_code", "TEXT"),
    ("business_category", "TEXT"),
    ("region", "TEXT"),
    ("region_level", "TEXT"),
    ("read_count", "INTEGER NOT NULL DEFAULT 0"),
    ("content_hash", "TEXT"),
    ("review_status", "TEXT NOT NULL DEFAULT 'published'"),
    ("event_date", "DATE"),
    ("region_code", "TEXT"),
    ("source_id", "INTEGER REFERENCES content_source(source_id)"),
    ("deleted_at", "DATETIME"),
    ("ai_summary", "TEXT"),
    ("ai_exam_points", "TEXT"),
    ("ai_entities", "TEXT"),
    ("ai_risk_flags", "TEXT"),
    ("ai_status", "TEXT DEFAULT 'pending'"),
    ("ai_confidence", "REAL"),
    ("ai_run_at", "DATETIME"),
    ("summary_status", "TEXT NOT NULL DEFAULT 'pending'"),
    ("summary_error", "TEXT"),
    ("summary_updated_at", "DATETIME"),
)

CATEGORY_SEED = (
    ("theory", "理论", 10),
    ("party_history", "党史", 20),
    ("police_news", "公安报", 30),
    ("current_politics", "时政", 40),
    ("policy", "政策", 50),
    ("heroes", "英模事迹", 60),
    ("local_recruitment", "地方招警", 70),
)

CATEGORY_ALIASES = {
    "理论": "theory",
    "党史": "party_history",
    "公安报": "police_news",
    "公安要闻": "police_news",
    "时政": "current_politics",
    "政策": "policy",
    "英模事迹": "heroes",
    "招警": "local_recruitment",
    "地方招警": "local_recruitment",
}


FTS_SPECS = (
    {
        "table": "news_fts",
        "create": (
            "CREATE VIRTUAL TABLE IF NOT EXISTS news_fts USING fts5("
            "news_id UNINDEXED, title, summary, content, tokenize='trigram')"
        ),
        "triggers": (
            "CREATE TRIGGER IF NOT EXISTS news_fts_ai AFTER INSERT ON news_article BEGIN "
            "INSERT INTO news_fts(news_id, title, summary, content) "
            "VALUES (new.news_id, new.title, COALESCE(new.summary, ''), COALESCE(new.content, '')); "
            "END",
            "CREATE TRIGGER IF NOT EXISTS news_fts_ad AFTER DELETE ON news_article BEGIN "
            "DELETE FROM news_fts WHERE news_id = old.news_id; END",
            "CREATE TRIGGER IF NOT EXISTS news_fts_au AFTER UPDATE ON news_article BEGIN "
            "DELETE FROM news_fts WHERE news_id = old.news_id; "
            "INSERT INTO news_fts(news_id, title, summary, content) "
            "VALUES (new.news_id, new.title, COALESCE(new.summary, ''), COALESCE(new.content, '')); "
            "END",
        ),
        "insert": "INSERT INTO news_fts(news_id, title, summary, content) ",
        "select": (
            "SELECT news_id, title, COALESCE(summary, ''), COALESCE(content, '') FROM news_article"
        ),
    },
    # 2.0 搜索索引：覆盖来源、AI 摘要、申论考点、业务分类和地域。
    # 使用独立表，避免破坏旧版 news_fts；两张表都走「首次 / 漂移 / 强制」才重建。
    {
        "table": "news_fts_2_0",
        "create": (
            "CREATE VIRTUAL TABLE IF NOT EXISTS news_fts_2_0 USING fts5("
            "news_id UNINDEXED, title, source, summary, ai_summary, "
            "ai_exam_points, business_category, region, content, tokenize='trigram')"
        ),
        "triggers": (
            "CREATE TRIGGER IF NOT EXISTS news_fts_2_0_ai AFTER INSERT ON news_article BEGIN "
            "INSERT INTO news_fts_2_0(news_id, title, source, summary, ai_summary, "
            "ai_exam_points, business_category, region, content) "
            "VALUES (new.news_id, new.title, COALESCE(new.source, ''), COALESCE(new.summary, ''), "
            "COALESCE(new.ai_summary, ''), COALESCE(new.ai_exam_points, ''), "
            "COALESCE(new.business_category, ''), COALESCE(new.region, ''), COALESCE(new.content, '')); "
            "END",
            "CREATE TRIGGER IF NOT EXISTS news_fts_2_0_ad AFTER DELETE ON news_article BEGIN "
            "DELETE FROM news_fts_2_0 WHERE news_id = old.news_id; END",
            "CREATE TRIGGER IF NOT EXISTS news_fts_2_0_au AFTER UPDATE ON news_article BEGIN "
            "DELETE FROM news_fts_2_0 WHERE news_id = old.news_id; "
            "INSERT INTO news_fts_2_0(news_id, title, source, summary, ai_summary, "
            "ai_exam_points, business_category, region, content) "
            "VALUES (new.news_id, new.title, COALESCE(new.source, ''), COALESCE(new.summary, ''), "
            "COALESCE(new.ai_summary, ''), COALESCE(new.ai_exam_points, ''), "
            "COALESCE(new.business_category, ''), COALESCE(new.region, ''), COALESCE(new.content, '')); "
            "END",
        ),
        "insert": (
            "INSERT INTO news_fts_2_0(news_id, title, source, summary, ai_summary, "
            "ai_exam_points, business_category, region, content) "
        ),
        "select": (
            "SELECT news_id, title, COALESCE(source, ''), COALESCE(summary, ''), "
            "COALESCE(ai_summary, ''), COALESCE(ai_exam_points, ''), "
            "COALESCE(business_category, ''), COALESCE(region, ''), COALESCE(content, '') "
            "FROM news_article"
        ),
    },
)


def _fts_table_exists(conn, table: str) -> bool:
    return conn.execute(
        text("SELECT 1 FROM sqlite_master WHERE type='table' AND name = :name"),
        {"name": table},
    ).first() is not None


def _news_fts_drifted(conn, table: str) -> bool:
    """行数不等于新闻行数即视为漂移（触发器丢失/历史中断/FTS 重建失败）。

    为什么数 docsize 而不是数 FTS 表本身：FTS5 的 COUNT(*) 不走行数缓存，
    会遍历整棵 trigram 倒排索引 —— 本库 4 486 篇文章 / 5.2M 字符实测单次约 0.55s，
    两张表就是 1.1s 白花在启动路径上（2026-12-01 实测）。
    `_docsize` 是 FTS5 的影子表，每篇文档一行，COUNT 是廉价的。
    """
    try:
        articles = conn.execute(text("SELECT COUNT(*) FROM news_article")).scalar() or 0
        shadow = f"{table}_docsize"
        use_shadow = _fts_table_exists(conn, shadow)
        counted = shadow if use_shadow else table
        indexed = conn.execute(text(f"SELECT COUNT(*) FROM {counted}")).scalar() or 0
    except Exception:  # 表缺失或 FTS5 不可用
        return True
    return int(articles) != int(indexed)


def _rebuild_fts(conn, spec: dict) -> None:
    started = perf_counter()
    conn.execute(text(f"DELETE FROM {spec['table']}"))
    deleted = perf_counter()
    conn.execute(text(spec["insert"] + spec["select"]))
    logger.info(
        "news FTS 全量重建 %s: 清空 %.2fs + 回填 %.2fs",
        spec["table"],
        deleted - started,
        perf_counter() - deleted,
    )


def _ensure_fts(conn, spec: dict, *, force: bool) -> str:
    """建表/建触发器（幂等），并只在「首次 / 强制 / 漂移」时回填。

    为什么不能每次启动都重建：trigram 分词下 5M 字符的回填实测约 10s/张，
    两张表就是 20s 起步，直接把启动拖到分钟级（2026-11-12 实测 63s）。
    触发器 news_fts_ai/ad/au 已能保证增量同步，全量重建只在必要时做。
    """
    table = spec["table"]
    existed = _fts_table_exists(conn, table)
    conn.execute(text(spec["create"]))
    for ddl in spec["triggers"]:
        conn.execute(text(ddl))
    if not existed or force:
        _rebuild_fts(conn, spec)
        return "created" if not existed else "forced"
    if _news_fts_drifted(conn, table):
        logger.warning("news FTS 行数与新闻不一致，自动重建: %s", table)
        _rebuild_fts(conn, spec)
        return "drifted"
    return "skipped"


def ensure_news_schema(engine: Engine, force_fts_rebuild: bool = False) -> dict:
    """幂等升级新闻表、分类字典、来源注册表与 FTS。返回 FTS 处理结果（供日志/CLI）。"""
    from ..models import models  # noqa: F401 触发模型注册

    Base.metadata.create_all(bind=engine)
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    if "news_article" in tables:
        existing = {col["name"] for col in inspector.get_columns("news_article")}
        missing = [(name, ddl) for name, ddl in NEWS_COLUMNS if name not in existing]
        with engine.begin() as conn:
            for name, ddl in missing:
                conn.execute(text(f'ALTER TABLE news_article ADD COLUMN "{name}" {ddl}'))
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS idx_news_category_code ON news_article(category_code)"
                )
            )
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS idx_news_review_status ON news_article(review_status)"
                )
            )
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS idx_news_content_hash ON news_article(content_hash)"
                )
            )
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS idx_news_summary_status "
                    "ON news_article(summary_status)"
                )
            )
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS idx_news_business_category "
                    "ON news_article(business_category)"
                )
            )
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS idx_news_region "
                    "ON news_article(region, region_level)"
                )
            )
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS idx_news_business_region_date "
                    "ON news_article(business_category, region, publish_date)"
                )
            )
            # 幂等回填：只把「已有 AI 摘要但状态仍是 pending」的旧数据标为 completed。
            # 不覆盖 processing/failed，也不删除或改写任何新闻正文。
            conn.execute(
                text(
                    "UPDATE news_article SET summary_status = 'completed' "
                    "WHERE summary_status = 'pending' "
                    "AND ai_summary IS NOT NULL AND TRIM(ai_summary) <> ''"
                )
            )
    if "news_image" in tables:
        existing_image = {col["name"] for col in inspector.get_columns("news_image")}
        if "media_asset_id" not in existing_image:
            with engine.begin() as conn:
                conn.execute(
                    text(
                        'ALTER TABLE news_image ADD COLUMN "media_asset_id" TEXT '
                        "REFERENCES media_assets(asset_id)"
                    )
                )
                conn.execute(
                    text(
                        "CREATE INDEX IF NOT EXISTS idx_news_image_media_asset "
                        "ON news_image(media_asset_id)"
                    )
                )

    with engine.begin() as conn:
        for code, name, sort in CATEGORY_SEED:
            conn.execute(
                text(
                    "INSERT OR IGNORE INTO news_category "
                    "(category_code, name, sort, enabled) VALUES (:code, :name, :sort, 1)"
                ),
                {"code": code, "name": name, "sort": sort},
            )
        for source in NEWS_SOURCES:
            conn.execute(
                text(
                    "INSERT OR IGNORE INTO news_source "
                    "(source_code, name, base_url, adapter, cron, trust_level, enabled, robots_note) "
                    "VALUES (:code, :name, :base_url, :adapter, '0 8,18 * * *', :trust, :enabled, :note)"
                ),
                {
                    "code": source.code,
                    "name": source.name,
                    "base_url": source.base_url,
                    "adapter": source.adapter,
                    "trust": source.trust_level,
                    "enabled": source.enabled,
                    "note": "待人工确认授权/robots",
                },
            )
        for name, code in CATEGORY_ALIASES.items():
            conn.execute(
                text(
                    "UPDATE news_article SET category_code = :code "
                    "WHERE category = :name AND (category_code IS NULL OR category_code = '')"
                ),
                {"code": code, "name": name},
            )
        conn.execute(
            text(
                "UPDATE news_article SET review_status = 'published' "
                "WHERE review_status IS NULL OR review_status = ''"
            )
        )

    force = force_fts_rebuild or os.environ.get("NEWS_FTS_REBUILD", "").strip() == "1"
    report: dict = {}
    try:
        with engine.begin() as conn:
            for spec in FTS_SPECS:
                report[spec["table"]] = _ensure_fts(conn, spec, force=force)
    except Exception as exc:  # FTS5 不可用时保留业务可用性
        logger.warning("news FTS unavailable: %s", exc)
        report["error"] = str(exc)
    return report


def fts_health(engine: Engine) -> dict:
    """CLI/健康检查用：只读对比新闻行数与两张 FTS 的行数。"""
    result: dict = {"ok": True, "tables": {}}
    with engine.connect() as conn:
        articles = conn.execute(text("SELECT COUNT(*) FROM news_article")).scalar() or 0
        result["articles"] = int(articles)
        for spec in FTS_SPECS:
            table = spec["table"]
            if not _fts_table_exists(conn, table):
                result["tables"][table] = {"present": False, "drifted": True}
                result["ok"] = False
                continue
            shadow = f"{table}_docsize"
            counted = shadow if _fts_table_exists(conn, shadow) else table
            indexed = conn.execute(text(f"SELECT COUNT(*) FROM {counted}")).scalar() or 0
            drifted = int(indexed) != int(articles)
            result["tables"][table] = {
                "present": True,
                "rows": int(indexed),
                "drifted": drifted,
            }
            if drifted:
                result["ok"] = False
    return result


def rebuild_news_fts(engine: Engine) -> dict:
    """显式全量重建两张 FTS（运维命令 / 首次部署）。"""
    report: dict = {}
    with engine.begin() as conn:
        for spec in FTS_SPECS:
            _rebuild_fts(conn, spec)
            report[spec["table"]] = "rebuilt"
    return report
