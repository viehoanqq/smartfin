"""Analytics facade orchestrating smart analysis, forecast, and cashflow queries."""
from collections import defaultdict
from datetime import date, timedelta
from typing import Optional

from sqlalchemy.orm import Session

from app.models import Budget, Category, Transaction
from app.services import analytics_cashflow, analytics_forecast
from app.services.notification_service import NotificationService

VN_TZ = analytics_forecast.VN_TZ


class AnalyticsService:
    """Public service interface for SmartFin analytics endpoints and chat tools."""

    _now_vn = staticmethod(analytics_forecast.now_vn)
    _month_bounds = staticmethod(analytics_forecast.month_bounds)
    _prev_month_bounds = staticmethod(analytics_forecast.prev_month_bounds)
    _next_month_date = staticmethod(analytics_forecast.next_month_date)
    evaluate_single_budget = staticmethod(analytics_forecast.evaluate_single_budget)
    notify_for_budget = staticmethod(analytics_forecast.notify_for_budget)
    get_cashflow_summary = staticmethod(analytics_cashflow.get_cashflow_summary)
    get_monthly_trend = staticmethod(analytics_cashflow.get_monthly_trend)
    get_spending_habits = staticmethod(analytics_cashflow.get_spending_habits)
    compare_periods = staticmethod(analytics_cashflow.compare_periods)

    @staticmethod
    def get_smart_analysis(db: Session, user_id: int, sync_notifications: bool = True) -> dict:
        now = analytics_forecast.now_vn()
        today = now.date()
        start_dt, end_dt, total_days = analytics_forecast.month_bounds(today)
        prev_start_dt, prev_end_dt, _ = analytics_forecast.prev_month_bounds(today)
        elapsed_days = max(1, today.day)

        cat_map = {c.id: c.name for c in db.query(Category).all()}
        current_txns = (
            db.query(Transaction)
            .filter(Transaction.user_id == user_id, Transaction.delete_at.is_(None), Transaction.txn_date >= start_dt, Transaction.txn_date <= end_dt)
            .order_by(Transaction.txn_date.desc())
            .all()
        )
        prev_txns = (
            db.query(Transaction)
            .filter(Transaction.user_id == user_id, Transaction.delete_at.is_(None), Transaction.txn_date >= prev_start_dt, Transaction.txn_date <= prev_end_dt)
            .all()
        )

        current_expenses = [t for t in current_txns if t.type == "expense"]
        total_expense = sum(int(t.amount or 0) for t in current_expenses)
        total_income = sum(int(t.amount or 0) for t in current_txns if t.type == "income")
        prev_total_expense = sum(int(t.amount or 0) for t in prev_txns if t.type == "expense")

        budgets = db.query(Budget).filter(Budget.user_id == user_id).all()
        early_warnings = []
        for b in budgets:
            cat_name = cat_map.get(b.category_id, f"Danh mục #{b.category_id}")
            alert = analytics_forecast.evaluate_single_budget(b, cat_name, today, elapsed_days, total_days)
            if not alert:
                continue
            early_warnings.append({
                "budget_id": alert["budget_id"], "category_id": alert["category_id"], "category_name": alert["category_name"],
                "severity": alert["severity"], "spent_amount": alert["spent_amount"], "limit_amount": alert["limit_amount"],
                "projected_spent": alert["projected_spent"], "usage_percent": alert["usage_percent"],
                "predicted_exceed_day": alert["predicted_exceed_day"], "message": alert["message"],
            })
            if sync_notifications:
                NotificationService.push_if_new_today(
                    db=db, user_id=user_id, notif_type=alert["notif_type"], title=alert["title"], content=alert["message"],
                )

        since_90d = now - timedelta(days=90)
        history_expenses = (
            db.query(Transaction)
            .filter(Transaction.user_id == user_id, Transaction.type == "expense", Transaction.delete_at.is_(None), Transaction.txn_date >= since_90d)
            .all()
        )
        anomalies = analytics_forecast.detect_anomalies(db, user_id, current_expenses, history_expenses, cat_map, sync_notifications)

        spent_by_cat = defaultdict(int)
        for t in current_expenses:
            spent_by_cat[t.category_id] += int(t.amount or 0)

        insights = analytics_forecast.build_insights(
            today, elapsed_days, total_expense, total_income, prev_total_expense, spent_by_cat, cat_map,
        )
        forecast = analytics_forecast.build_expense_forecast(
            today, total_expense, elapsed_days, total_days, spent_by_cat, history_expenses, cat_map,
        )
        budget_suggestion = analytics_forecast.build_50_30_20_suggestion(
            db, user_id, total_income, total_expense, forecast["predicted_total_expense"],
            spent_by_cat, history_expenses, budgets, cat_map,
        )

        if sync_notifications:
            db.commit()

        return {
            "period": {"month": today.month, "year": today.year, "elapsed_days": elapsed_days, "total_days": total_days},
            "summary": {
                "total_expense": total_expense,
                "total_income": total_income,
                "daily_average_expense": round(total_expense / elapsed_days),
                "warning_count": len(early_warnings),
                "anomaly_count": len(anomalies),
            },
            "early_warnings": early_warnings,
            "anomalies": anomalies,
            "insights": insights,
            "forecast": forecast,
            "budget_suggestion_50_30_20": budget_suggestion,
        }
