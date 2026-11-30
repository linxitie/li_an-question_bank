"""考试日历截止提醒：由 exam_favorite + exam_calendar 时间节点生成提醒计划，派发站内信。"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy.orm import Session

from ..models.models import ExamCalendar, ExamFavorite, ExamReminder, UserNotification

# 提前几天提醒（每天 08:00 扫一次，命中后每天最多一封）
LEAD_DAYS = 3
REMIND_HOUR = 8


def _parse_datetime(value) -> Optional[datetime]:
    """兼容 datetime / ISO 字符串 / 中文日期三种库内时间格式。"""
    if isinstance(value, datetime):
        return value
    if not value:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text[:19])
    except ValueError:
        pass
    m = re.search(r"(\d{4})[-/年](\d{1,2})[-/月](\d{1,2})", text)
    if m:
        try:
            return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    return None


def _deadline_of(exam: ExamCalendar, node_type: str) -> Optional[datetime]:
    return _parse_datetime(
        exam.registration_end if node_type == "registration_end" else exam.exam_date
    )


def sync_exam_reminders(db: Session) -> dict[str, int]:
    """扫描已收藏考试：截止/考试日在未来 LEAD_DAYS 天内的，生成当天 08:00 提醒计划。"""
    now = datetime.now()
    today_8 = now.replace(hour=REMIND_HOUR, minute=0, second=0, microsecond=0)
    created = 0
    favorites = db.query(ExamFavorite).all()
    for fav in favorites:
        exam = db.query(ExamCalendar).filter(ExamCalendar.event_id == fav.exam_id).first()
        if exam is None or exam.status != 1:
            continue
        end = _parse_datetime(exam.registration_end)
        node_type = "registration_end"
        deadline = end
        if deadline is None:
            node_type = "exam_date"
            deadline = _parse_datetime(exam.exam_date)
        if deadline is None:
            continue
        days_left = (deadline - now).days
        if days_left < 0 or days_left > LEAD_DAYS:
            continue
        exists = (
            db.query(ExamReminder)
            .filter(
                ExamReminder.user_id == fav.user_id,
                ExamReminder.exam_id == fav.exam_id,
                ExamReminder.node_type == node_type,
                ExamReminder.remind_at == today_8,
            )
            .first()
        )
        if exists is not None:
            continue
        db.add(
            ExamReminder(
                user_id=fav.user_id,
                exam_id=fav.exam_id,
                node_type=node_type,
                remind_at=today_8,
                channel="notification",
                status="pending",
            )
        )
        created += 1
    if created:
        db.commit()
    return {"favorites": len(favorites), "created": created}


def dispatch_exam_reminders(db: Session, limit: int = 100) -> dict[str, int]:
    """把到期的提醒计划写入站内信，并标记 sent / skipped。"""
    now = datetime.now()
    rows = (
        db.query(ExamReminder)
        .filter(ExamReminder.status == "pending", ExamReminder.remind_at <= now)
        .order_by(ExamReminder.remind_at)
        .limit(limit)
        .all()
    )
    sent = 0
    skipped = 0
    failed = 0
    for reminder in rows:
        exam = db.query(ExamCalendar).filter(ExamCalendar.event_id == reminder.exam_id).first()
        if exam is None:
            reminder.status = "skipped"
            skipped += 1
            continue
        deadline = _deadline_of(exam, reminder.node_type)
        if deadline is not None and deadline.date() < now.date():
            # 已过期（例如用户取消收藏前的遗留计划），不再打扰用户。
            reminder.status = "skipped"
            skipped += 1
            continue
        node_label = "报名截止" if reminder.node_type == "registration_end" else "考试时间"
        deadline_text = deadline.strftime("%Y-%m-%d %H:%M") if deadline else "请查看公告"
        days = (deadline.date() - now.date()).days if deadline else 0
        days_text = "今天" if days == 0 else f"还剩 {days} 天"
        try:
            db.add(
                UserNotification(
                    user_id=reminder.user_id,
                    type="system",
                    title=f"考试提醒：{exam.title}",
                    content=f"你收藏的考试「{exam.title}」{node_label}：{deadline_text}（{days_text}）。请及时查看公告并准备材料。",
                    link="/home",
                    related_type="exam_reminder",
                    related_id=reminder.reminder_id,
                    is_read=0,
                )
            )
            reminder.sent_at = now
            reminder.status = "sent"
            sent += 1
        except Exception:
            reminder.status = "failed"
            failed += 1
    db.commit()
    return {"due": len(rows), "sent": sent, "skipped": skipped, "failed": failed}


def run_exam_reminders(db: Session) -> dict[str, dict[str, int]]:
    """一次完整提醒流程：先同步计划，再派发到期提醒。"""
    return {
        "sync": sync_exam_reminders(db),
        "dispatch": dispatch_exam_reminders(db),
    }
