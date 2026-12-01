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