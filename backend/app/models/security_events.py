"""安全事件与告警模型（P3，2026-12-01）。

为什么不复用 sys_login_log / sys_operation_log：

1. `sys_login_log.user_id` 是 NOT NULL 外键，而"用户名不存在"这类失败根本没有
   user_id —— 这恰恰是撞库最需要留证的一类事件，旧表结构上无法落库。
   （实测：sys_login_log 建表至今 0 行，且全仓没有任何写入点。）
2. `sys_operation_log` 是面向管理端页面展示的业务操作审计，字段按"人读"设计；
   检测规则要按 path/status/latency 做窗口聚合，需要专用索引，混用会让两边的
   索引互相拖累。
3. 检测规则（Obsidian 知识库 DET-2026-001..013）按表名可直接定位数据源，
   统一 `sec_*` 前缀让"规则 ↔ 数据源"一一对应，不靠猜。

三张事件表都只增不改（append-only），写入统一走 core/sec_events.py 的内存队列 +
后台线程批量落库，请求线程不做任何 DB 写入。

字段口径（与知识库 01-契约与模板/检测规则模板 对齐）：
    sec_login_event.event_time / result / ip / username   → DET-001、DET-012
    sec_api_event.path / status / latency_ms / user_id    → DET-003、DET-009
    sec_audit.action / status / path                      → DET-007
"""
from datetime import datetime

from sqlalchemy import (
    Column,
    DateTime,
    Index,
    Integer,
    String,
    Text,
)

from ..core.database import Base

# ============================ 登录事件 ============================

class SecLoginEvent(Base):
    """一次登录尝试（成功或失败）。

    与 sys_login_log 的关键差异：username 允许记录"不存在的账号"，
    user_id 可空 —— 撞库攻击的第一批请求必然全是这种。
    """

    __tablename__ = "sec_login_event"

    event_id = Column(Integer, primary_key=True, autoincrement=True)
    event_time = Column(DateTime, default=datetime.now, index=True, comment="事件时间")
    username = Column(String(100), comment="登录名原文（可能不存在）")
    user_id = Column(Integer, comment="解析到的用户ID，未解析到为空")
    result = Column(
        String(32),
        comment="success / bad_password / no_user / disabled / device_denied",
    )
    reason = Column(String(200), comment="失败原因或补充说明")
    ip = Column(String(64), comment="客户端IP")
    user_agent = Column(String(300), comment="User-Agent（截断）")
    client_type = Column(String(16), comment="web / mobile / tablet")

    __table_args__ = (
        Index("idx_sec_login_time_result", "event_time", "result"),
        Index("idx_sec_login_ip_time", "ip", "event_time"),
        Index("idx_sec_login_user_time", "user_id", "event_time"),
    )


# ============================ 接口事件 ============================

class SecApiEvent(Base):
    """采样后的接口访问事件（只记录有检测价值的那部分）。

    采样规则在 core/sec_middleware.py：
      4xx/5xx 全记、写方法全记、慢请求（>= SEC_API_SLOW_MS）全记，
      其余快速 2xx 的 GET 只计数不落库。目的不是做全量访问日志
      （nginx 已有），而是给"越权探测 / 批量扒取 / 资源耗尽"规则供数。
    """

    __tablename__ = "sec_api_event"

    event_id = Column(Integer, primary_key=True, autoincrement=True)
    event_time = Column(DateTime, default=datetime.now, index=True, comment="事件时间")
    method = Column(String(10), comment="HTTP 方法")
    path = Column(String(300), comment="请求路径（不含 query）")
    status = Column(Integer, comment="响应状态码")
    latency_ms = Column(Integer, comment="处理耗时（毫秒）")
    user_id = Column(Integer, comment="JWT 解析出的用户ID，未登录为空")
    ip = Column(String(64), comment="客户端IP")
    client_type = Column(String(16), comment="web / mobile / tablet")

    __table_args__ = (
        Index("idx_sec_api_time_path", "event_time", "path"),
        Index("idx_sec_api_time_status", "event_time", "status"),
        Index("idx_sec_api_user_time", "user_id", "event_time"),
        Index("idx_sec_api_ip_time", "ip", "event_time"),
    )


# ============================ 安全审计 ============================

class SecAudit(Base):
    """安全审计事件（拒绝类 + 管理端写操作）。

    只记"要么被拒绝、要么有权限影响"的动作：
      401 未认证、403 拒绝访问、管理端写请求（POST/PUT/PATCH/DELETE 且路径含 /admin）。
    这样即使用户量涨十倍，审计表也只随"异常与高危动作"增长。
    """

    __tablename__ = "sec_audit"

    event_id = Column(Integer, primary_key=True, autoincrement=True)
    event_time = Column(DateTime, default=datetime.now, index=True, comment="事件时间")
    action = Column(
        String(48),
        comment="auth.denied / auth.forbidden / admin.write / sec.denied",
    )
    actor_id = Column(Integer, comment="操作者用户ID，可空")
    actor_role = Column(String(32), comment="user_type，可空")
    method = Column(String(10), comment="HTTP 方法")
    path = Column(String(300), comment="请求路径")
    status = Column(Integer, comment="响应状态码")
    ip = Column(String(64), comment="客户端IP")
    user_agent = Column(String(300), comment="User-Agent（截断）")
    detail = Column(Text, comment="补充信息（JSON 文本，截断到 1000 字符）")

    __table_args__ = (
        Index("idx_sec_audit_time_action", "event_time", "action"),
        Index("idx_sec_audit_path_time", "path", "event_time"),
        Index("idx_sec_audit_actor_time", "actor_id", "event_time"),
    )


# ============================ 告警 ============================

class SecAlert(Base):
    """规则命中产生的告警（Q6 决策：站内待办，不发外部通知）。

    dedup_key = rule_id + 主体标识（ip / user_id / path），同一主体同一条规则
    在告警未关闭前只累加 count、刷新 last_seen，不重复刷屏。
    """

    __tablename__ = "sec_alert"

    alert_id = Column(Integer, primary_key=True, autoincrement=True)
    rule_id = Column(String(32), comment="DET-2026-xxx")
    severity = Column(String(16), comment="low / medium / high / critical")
    title = Column(String(200), comment="告警标题")
    detail = Column(Text, comment="命中明细（JSON 文本）")
    dedup_key = Column(String(200), comment="去重键：rule_id + 主体")
    status = Column(String(16), default="open", comment="open / ack / closed")
    hit_count = Column(Integer, default=1, comment="累计命中次数")
    first_seen = Column(DateTime, default=datetime.now, comment="首次命中")
    last_seen = Column(DateTime, default=datetime.now, comment="最近命中")

    __table_args__ = (
        Index("idx_sec_alert_status_time", "status", "last_seen"),
        Index("idx_sec_alert_rule", "rule_id"),
        Index("idx_sec_alert_dedup", "dedup_key"),
    )
