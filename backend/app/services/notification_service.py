from datetime import datetime, timedelta, timezone
from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models import Notification
from app.repositories import notification_repo

VN_TZ = timezone(timedelta(hours=7))


def _today_vn():
    return datetime.now(VN_TZ).date()


class NotificationService:
    @staticmethod
    def notify_saving(db: Session, goal, event: str, *, amount: int | None = None):
        """Add only; the saving service owns validation, locking and commit."""
        def money(value):
            return f"{int(value):,}".replace(",", ".") + "đ"
        name = f'"{goal.name}"'
        messages = {
            "created": ("Tạo mục tiêu tiết kiệm thành công",
                        f"Bạn đã tạo mục tiêu {name} với số tiền {money(goal.target_amount)}."),
            "contributed": ("Đóng góp tiết kiệm thành công",
                            f"Bạn đã đóng góp {money(amount or 0)} vào mục tiêu {name}."),
            "completed": ("Chúc mừng! Bạn đã hoàn thành mục tiêu",
                          f"Bạn đã hoàn thành mục tiêu {name} với số tiền {money(goal.current_amount)}."),
            "cancelled": ("Đã hủy mục tiêu tiết kiệm",
                          f"Mục tiêu {name} đã được hủy. Số tiền {money(amount or 0)} đã được hoàn trả vào ví của bạn."),
            "expired": ("Mục tiêu tiết kiệm đã đến hạn",
                        f"Mục tiêu {name} đã đến hạn. Hãy kiểm tra mục tiêu của bạn."),
            "extended": ("Gia hạn mục tiêu tiết kiệm thành công",
                         f"Bạn đã gia hạn mục tiêu {name}. Tổng thời hạn hiện tại: {goal.duration_value} {goal.period}."),
        }
        title, content = messages[event]
        notification_repo.add_saving_notice(db, goal.user_id, event, title, content)

    @staticmethod
    def notify_saving_transition(db: Session, goal, previous_status: str):
        if previous_status != "completed" and goal.status == "completed":
            NotificationService.notify_saving(db, goal, "completed")
        elif previous_status == "active" and goal.status == "expired":
            NotificationService.notify_saving(db, goal, "expired")

    @staticmethod
    def notify_budget_threshold(db: Session, budget):
        """Caller holds the budget row lock and owns the transaction."""
        spent, limit = int(budget.current_amount or 0), int(budget.budget_amount or 0)
        if limit <= 0:
            return
        level = 100 if spent >= limit else 80 if spent * 100 >= limit * 80 else 0
        if level and level > int(budget.alert_sent_level or 0):
            notification_repo.add_budget_notice(db, budget.user_id, budget.id, level, spent, limit)
            budget.alert_sent_level = level

    @staticmethod
    def list_notifications(db: Session, user_id: int, page: int, page_size: int):
        return {
            "items": notification_repo.list_for_user(db, user_id, (page - 1) * page_size, page_size),
            "total": notification_repo.count_for_user(db, user_id),
            "page": page,
            "page_size": page_size,
        }

    @staticmethod
    def unread_count(db: Session, user_id: int):
        return {"unread_count": notification_repo.count_for_user(db, user_id, unread_only=True)}

    @staticmethod
    def mark_read(db: Session, user_id: int, notification_id: int):
        item = notification_repo.get_for_user(db, notification_id, user_id)
        if item is None:
            raise HTTPException(status_code=404, detail="Không tìm thấy thông báo.")
        try:
            item.is_read = True
            db.commit()
            db.refresh(item)
            return item
        except Exception:
            db.rollback()
            raise

    @staticmethod
    def mark_all_read(db: Session, user_id: int):
        try:
            notification_repo.mark_all_read(db, user_id)
            db.commit()
            return {"message": "Đã đánh dấu tất cả thông báo là đã đọc."}
        except Exception:
            db.rollback()
            raise

    @staticmethod
    def push_if_new_today(
        db: Session,
        user_id: int,
        notif_type: str,
        title: str,
        content: str,
    ) -> Notification | None:
        """
        Mỗi ngày (theo giờ VN +07:00) chỉ tạo tối đa 1 thông báo cho mỗi (user_id, type, title),
        tránh bị sinh lặp lại khi đọc xong hoặc khi quét lại phân tích.
        """
        today = _today_vn()

        exists = (
            db.query(Notification)
            .filter(
                Notification.user_id == user_id,
                Notification.type == notif_type,
                Notification.title == title,
                func.date(Notification.created_at) == today,
            )
            .first()
        )

        if exists is not None:
            return None

        notif = Notification(
            user_id=user_id,
            type=notif_type,
            title=title,
            content=content,
            is_read=False,
        )
        db.add(notif)
        db.flush()
        return notif