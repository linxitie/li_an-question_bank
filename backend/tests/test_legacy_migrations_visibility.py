"""存量库自愈回归：study_material.visibility 必须能幂等补齐。

为什么单独测：
    该列在模型里是 NOT NULL，schema_heal 只补可空列，所以旧库启动后仍会缺列；
    管理端资料列表 count() 直接 500。正式迁移必须在旧表上补列、补索引，且重复执行不报错。
"""
from sqlalchemy import create_engine, inspect, text

from app.core.legacy_migrations import run_legacy_column_migrations


def test_study_material_visibility_migration_is_idempotent():
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        # 只保留迁移会读写到的历史列，模拟真实旧库。
        conn.execute(text(
            "CREATE TABLE study_material ("
            "id INTEGER PRIMARY KEY, owner_id BIGINT, subject VARCHAR(20), "
            "type VARCHAR(20), status INTEGER, sort_order INTEGER, "
            "create_time DATETIME, update_time DATETIME)"
        ))

    # 第一次：模拟旧库缺列，启动迁移补齐
    run_legacy_column_migrations(engine, None)
    inspector = inspect(engine)
    cols = {c["name"] for c in inspector.get_columns("study_material")}
    assert "visibility" in cols
    assert "owner_id" in cols
    indexes = {i["name"] for i in inspector.get_indexes("study_material")}
    assert "ix_study_material_visibility" in indexes
    assert "idx_owner_visibility" in indexes

    with engine.connect() as conn:
        assert conn.execute(text(
            "SELECT COUNT(*) FROM study_material WHERE visibility IS NULL"
        )).scalar() == 0

    # 第二次：幂等，不重复 ALTER、不抛异常
    run_legacy_column_migrations(engine, None)
    cols_again = {c["name"] for c in inspect(engine).get_columns("study_material")}
    assert "visibility" in cols_again
