from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.deps import get_current_user
from app.db.session import get_db
from app.models import User
from app.services.analytics_service import AnalyticsService

router = APIRouter(prefix="/analytics", tags=["Analytics"])


@router.get("/overview")
def get_analytics_overview(
    sync_notifications: bool = True,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return AnalyticsService.get_smart_analysis(
        db=db,
        user_id=current_user.id,
        sync_notifications=sync_notifications,
    )


@router.get("/cashflow-summary")
def get_cashflow_summary(
    from_date: Optional[date] = Query(None, alias="from", description="Từ ngày (YYYY-MM-DD)"),
    to_date: Optional[date] = Query(None, alias="to", description="Đến ngày (YYYY-MM-DD)"),
    category: Optional[int] = Query(None, description="Lọc theo category_id"),
    type: Optional[str] = Query(None, pattern="^(income|expense|saving)$"),
    q: Optional[str] = Query(None, description="Từ khóa tìm trong ghi chú"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return AnalyticsService.get_cashflow_summary(
        db=db,
        user_id=current_user.id,
        from_date=from_date,
        to_date=to_date,
        category_id=category,
        txn_type=type,
        q=q,
    )


@router.get("/monthly-trend")
def get_monthly_trend(
    months: int = Query(6, ge=2, le=24, description="Số tháng gần nhất cần thống kê"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return AnalyticsService.get_monthly_trend(
        db=db,
        user_id=current_user.id,
        months=months,
    )


@router.get("/spending-habits")
def get_spending_habits(
    from_date: Optional[date] = Query(None, alias="from", description="Từ ngày (YYYY-MM-DD)"),
    to_date: Optional[date] = Query(None, alias="to", description="Đến ngày (YYYY-MM-DD)"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return AnalyticsService.get_spending_habits(
        db=db,
        user_id=current_user.id,
        from_date=from_date,
        to_date=to_date,
    )


@router.get("/period-comparison")
def get_period_comparison(
    base_from: date = Query(..., description="Ngày bắt đầu kỳ gốc (YYYY-MM-DD)"),
    base_to: date = Query(..., description="Ngày kết thúc kỳ gốc (YYYY-MM-DD)"),
    compare_from: date = Query(..., description="Ngày bắt đầu kỳ so sánh (YYYY-MM-DD)"),
    compare_to: date = Query(..., description="Ngày kết thúc kỳ so sánh (YYYY-MM-DD)"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return AnalyticsService.compare_periods(
        db=db,
        user_id=current_user.id,
        base_from=base_from,
        base_to=base_to,
        compare_from=compare_from,
        compare_to=compare_to,
    )