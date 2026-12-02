from datetime import date, datetime, time, timedelta, timezone
from typing import Optional
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models import Budget, Transaction
from app.services.notification_service import NotificationService

VN_TZ = timezone(timedelta(hours=7))


def _now_vn() -> datetime:
    return datetime.now(VN_TZ)


def _current_month_range_vn(ref_dt: Optional[datetime] = None) -> tuple[datetime, datetime]:
    base = (
        ref_dt.astimezone(VN_TZ)
        if (isinstance(ref_dt, datetime) and ref_dt.tzinfo)
        else (ref_dt.replace(tzinfo=VN_TZ) if isinstance(ref_dt, datetime) else _now_vn())
    )
    start_d = date(base.year, base.month, 1)
    if base.month == 12:
        next_month_first = date(base.year + 1, 1, 1)
    else:
        next_month_first = date(base.year, base.month + 1, 1)
    end_d = next_month_first - timedelta(days=1)

    start_dt = datetime.combine(start_d, time(0, 0, 0, 0), tzinfo=VN_TZ)
    end_dt = datetime.combine(end_d, time(23, 59, 59, 999999), tzinfo=VN_TZ)
    return start_dt, end_dt


class BudgetService:
    @staticmethod
    def find_matching_budget(
        db: Session,
        user_id: int,
        category_id: Optional[int],
        txn_date: Optional[date | datetime] = None,
    ) -> Optional[Budget]:
        if not category_id:
            return None

        return (
            db.query(Budget)
            .filter(
                Budget.user_id == user_id,
                Budget.category_id == category_id,
            )
            .first()
        )

    @staticmethod
    def sync_budget_spent(
        db: Session,
        budget_id: Optional[int],
        ref_dt: Optional[datetime] = None,
        *,
        user_id: Optional[int] = None,
    ) -> None:
        """Tính lại current_amount của budget từ các giao dịch expense chưa bị xóa mềm."""
        if not budget_id:
            return

        db.flush()
        # Refresh the high-water mark after waiting for concurrent transactions.
        query = db.query(Budget).filter(Budget.id == budget_id)
        if user_id is not None:
            query = query.filter(Budget.user_id == user_id)
        budget = query.populate_existing().with_for_update().first()
        if not budget:
            return

        start_dt, end_dt = _current_month_range_vn(ref_dt)

        total_spent = (
            db.query(func.coalesce(func.sum(Transaction.amount), 0))
            .filter(
                Transaction.budget_id == budget_id,
                Transaction.type == "expense",
                Transaction.delete_at.is_(None),
                Transaction.txn_date >= start_dt,
                Transaction.txn_date <= end_dt,
            )
            .scalar()
        )

        budget.current_amount = int(total_spent or 0)
        NotificationService.notify_budget_threshold(db, budget)
        db.flush()

    @staticmethod
    def get_budgets_with_progress(db: Session, user_id: int):
        budgets = (
            db.query(Budget)
            .filter(Budget.user_id == user_id)
            .order_by(Budget.id.desc())
            .all()
        )

        changed = False
        for b in budgets:
            old_spent = int(b.current_amount or 0)
            BudgetService.sync_budget_spent(db, b.id)
            if int(b.current_amount or 0) != old_spent:
                changed = True

        if changed:
            db.commit()

        result = []
        for b in budgets:
            spent = int(b.current_amount or 0)
            limit_val = int(b.budget_amount or 0)
            remaining = limit_val - spent
            percent = round((spent / limit_val) * 100, 1) if limit_val > 0 else 0.0

            result.append({
                "budget": b,
                "spent": spent,
                "remaining": remaining,
                "percent": percent,
            })

        return result
