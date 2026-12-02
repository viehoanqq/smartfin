"""Read-only Gemini Function Calling handlers and backend service dispatchers."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.ai.chat.tool_links import extract_reply_metadata  # re-exported
from app.ai.chat.tool_schemas import GEMINI_TOOLS  # re-exported
from app.repositories import user_repo
from app.services.analytics_service import AnalyticsService
from app.services.budget_service import BudgetService
from app.services.category import list_categories
from app.services.notification_service import NotificationService
from app.services.saving_service import SavingService, _compute_deadline
from app.services.transaction_service import TransactionService
from app.services.wallet_service import WalletService


def _parse_opt_date(value: Any, field_name: str) -> tuple[Optional[date], Optional[str]]:
    if value is None or str(value).strip() == "":
        return None, None
    try:
        return date.fromisoformat(str(value).strip()[:10]), None
    except ValueError:
        return None, f"Tham số {field_name} phải có định dạng YYYY-MM-DD (nhận được: {value})"


def _resolve_category_id(db: Session, category_name: Any) -> tuple[Optional[int], Optional[dict]]:
    if category_name is None or str(category_name).strip() == "":
        return None, None
    needle = str(category_name).strip().lower()
    cats = list_categories(db, include_hidden=True)
    match = next((c for c in cats if c.name.strip().lower() == needle), None) or next(
        (c for c in cats if needle in c.name.strip().lower()), None
    )
    if match:
        return match.id, None
    return None, {
        "error": f"Không tìm thấy danh mục '{category_name}'.",
        "available_categories": [{"id": c.id, "name": c.name, "type": c.type} for c in cats],
    }


def _to_iso(value: Any) -> Optional[str]:
    if value is None:
        return None
    return value.isoformat() if isinstance(value, (datetime, date)) else str(value)


def _json_safe(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    return value


def _handle_user_and_wallets(db: Session, user_id: int, args: dict) -> dict:
    user = user_repo.get_user_by_id(db, user_id)
    wallets = WalletService.list_user_wallets(db, user_id)
    return {
        "full_name": getattr(user, "full_name", None) if user else None,
        "planned_monthly_income": int(getattr(user, "monthly_income", 0) or 0) if user else 0,
        "currency": "VND",
        "available_balance": sum(int(w.balance or 0) for w in wallets),
        "wallets": [
            {
                "id": w.id,
                "name": w.name,
                "type": w.type,
                "balance": int(w.balance or 0),
                "initial_balance": int(w.initial_balance or 0),
            }
            for w in wallets
        ],
    }


def _parse_date_range_args(args: dict) -> tuple[Optional[date], Optional[date], Optional[str]]:
    from_d, err = _parse_opt_date(args.get("from_date"), "from_date")
    if err:
        return None, None, err
    to_d, err = _parse_opt_date(args.get("to_date"), "to_date")
    return from_d, to_d, err


def _handle_cashflow_summary(db: Session, user_id: int, args: dict) -> dict:
    from_d, to_d, err = _parse_date_range_args(args)
    if err:
        return {"error": err}
    cat_id, cat_err = _resolve_category_id(db, args.get("category_name"))
    if cat_err:
        return cat_err
    txn_type = (args.get("txn_type") or "").strip().lower() or None
    if txn_type and txn_type not in {"income", "expense", "saving"}:
        return {"error": "txn_type chỉ chấp nhận income, expense hoặc saving."}
    return AnalyticsService.get_cashflow_summary(
        db, user_id,
        from_date=from_d, to_date=to_d, category_id=cat_id,
        txn_type=txn_type, q=(args.get("keyword") or "").strip() or None,
    )


def _handle_compare_periods(db: Session, user_id: int, args: dict) -> dict:
    parsed: dict[str, date] = {}
    for key in ("base_from", "base_to", "compare_from", "compare_to"):
        d_val, err = _parse_opt_date(args.get(key), key)
        if err or d_val is None:
            return {"error": err or f"Thiếu tham số bắt buộc {key} (YYYY-MM-DD)."}
        parsed[key] = d_val
    return AnalyticsService.compare_periods(
        db, user_id, parsed["base_from"], parsed["base_to"], parsed["compare_from"], parsed["compare_to"]
    )


def _handle_monthly_trend(db: Session, user_id: int, args: dict) -> dict:
    try:
        months_int = int(args.get("months", 6))
    except (TypeError, ValueError):
        months_int = 6
    return AnalyticsService.get_monthly_trend(db, user_id, months=months_int)


def _handle_spending_habits(db: Session, user_id: int, args: dict) -> dict:
    from_d, to_d, err = _parse_date_range_args(args)
    if err:
        return {"error": err}
    return AnalyticsService.get_spending_habits(db, user_id, from_date=from_d, to_date=to_d)


def _handle_search_transactions(db: Session, user_id: int, args: dict) -> dict:
    from_d, to_d, err = _parse_date_range_args(args)
    if err:
        return {"error": err}
    cat_id, cat_err = _resolve_category_id(db, args.get("category_name"))
    if cat_err:
        return cat_err
    txn_type = (args.get("txn_type") or "").strip().lower() or None
    if txn_type and txn_type not in {"income", "expense", "saving"}:
        return {"error": "txn_type chỉ chấp nhận income, expense hoặc saving."}
    try:
        page = max(1, int(args.get("page") or 1))
    except (TypeError, ValueError):
        page = 1
    try:
        size = max(1, min(int(args.get("size") or 20), 50))
    except (TypeError, ValueError):
        size = 20

    res = TransactionService.get_transactions_filtered(
        db=db, user_id=user_id, from_date=from_d, to_date=to_d,
        category_id=cat_id, txn_type=txn_type, q=(args.get("keyword") or "").strip() or None,
        page=page, size=size,
    )
    cat_map = {c.id: c.name for c in list_categories(db, include_hidden=True)}
    return {
        "total": res["total"],
        "page": res["page"],
        "size": res["size"],
        "total_pages": res["total_pages"],
        "items": [
            {
                "id": t.id,
                "date": _to_iso(t.txn_date),
                "type": t.type,
                "amount": int(t.amount or 0),
                "category_name": cat_map.get(t.category_id, f"Danh mục #{t.category_id}"),
                "note": (t.note or "")[:120],
                "source": t.source,
            }
            for t in res["items"]
        ],
    }


def _handle_smart_analytics(db: Session, user_id: int, args: dict) -> dict:
    return AnalyticsService.get_smart_analysis(db=db, user_id=user_id, sync_notifications=False)


def _handle_budgets_status(db: Session, user_id: int, args: dict) -> dict:
    rows = BudgetService.get_budgets_with_progress(db, user_id)
    cat_map = {c.id: c.name for c in list_categories(db, include_hidden=True)}
    budgets = []
    for item in rows:
        b = item["budget"]
        pct = item["percent"]
        status_label = "over_budget" if pct >= 100 else ("warning_80" if pct >= 80 else "normal")
        budgets.append({
            "id": b.id,
            "category_name": cat_map.get(b.category_id, f"Danh mục #{b.category_id}"),
            "limit_amount": int(b.budget_amount or 0),
            "spent_all_time": item["spent"],
            "remaining_all_time": item["remaining"],
            "usage_percent": pct,
            "status": status_label,
        })
    return {
        "note": "spent_all_time là tổng chi lũy kế gắn với ngân sách trong mô hình hiện tại.",
        "count": len(budgets),
        "budgets": budgets,
    }


def _serialize_goal(g, contributions: list | None = None) -> dict:
    target = int(g.target_amount or 0)
    saved = int(g.current_amount or 0)
    payload = {
        "id": g.id,
        "name": g.name,
        "target_amount": target,
        "saved_amount": saved,
        "remaining_amount": max(0, target - saved),
        "progress_percent": round((saved / target) * 100, 1) if target > 0 else 0.0,
        "period": g.period,
        "duration_value": g.duration_value,
        "deadline": _to_iso(_compute_deadline(g)),
        "status": g.status,
    }
    if contributions is not None:
        payload["recent_contributions"] = [
            {"amount": int(c.amount or 0), "contributed_at": _to_iso(c.contributed_at)}
            for c in sorted(contributions, key=lambda x: x.id, reverse=True)[:10]
        ]
    return payload


def _handle_saving_goals(db: Session, user_id: int, args: dict) -> dict:
    svc = SavingService(db)
    goals = svc.get_user_goals(user_id)
    goal_name = (args.get("goal_name") or "").strip().lower()
    matched = next((g for g in goals if goal_name and goal_name in (g.name or "").strip().lower()), None)
    serialized = [_serialize_goal(g) for g in goals]
    detail = None
    if matched:
        full_goal = svc.get_goal_detail(user_id, matched.id)
        if full_goal:
            detail = _serialize_goal(full_goal, contributions=list(full_goal.contributions or []))
    return {
        "count": len(serialized),
        "total_saved_across_goals": sum(g["saved_amount"] for g in serialized),
        "goals": serialized,
        "matched_goal_detail": detail,
    }


def _handle_simulate_saving_plan(db: Session, user_id: int, args: dict) -> dict:
    try:
        target_amount = int(args.get("target_amount") or 0)
    except (TypeError, ValueError):
        target_amount = 0
    if target_amount <= 0:
        return {"error": "target_amount phải lớn hơn 0."}

    months = None
    if args.get("months") is not None:
        try:
            m_val = int(args.get("months"))
            if 1 <= m_val <= 120:
                months = m_val
        except (TypeError, ValueError):
            months = None

    analysis = AnalyticsService.get_smart_analysis(db, user_id, sync_notifications=False)
    user = user_repo.get_user_by_id(db, user_id)
    wallets = WalletService.list_user_wallets(db, user_id)
    available_balance = sum(int(w.balance or 0) for w in wallets)

    goals = SavingService(db).get_user_goals(user_id)
    goal_name = (args.get("goal_name") or "").strip().lower()
    matched = next((g for g in goals if goal_name and goal_name in (g.name or "").strip().lower()), None)
    saved_for_goal = int(matched.current_amount or 0) if matched else 0
    remaining = max(0, target_amount - saved_for_goal)

    month_income = int(analysis["summary"].get("total_income") or 0)
    base_income = month_income if month_income > 0 else (int(getattr(user, "monthly_income", 0) or 0) if user else 0)
    projected_expense = int(analysis["forecast"].get("predicted_total_expense") or 0)
    surplus = base_income - projected_expense if base_income > 0 else (month_income - int(analysis["summary"].get("total_expense") or 0))
    needed_per_month = round(remaining / months) if months else None

    return {
        "target_amount": target_amount,
        "matched_goal_id": matched.id if matched else None,
        "matched_existing_goal": matched.name if matched else None,
        "saved_for_this_goal": saved_for_goal,
        "remaining_target_amount": remaining,
        "other_goals_locked_amount": sum(int(g.current_amount or 0) for g in goals if g is not matched),
        "available_balance": available_balance,
        "base_monthly_income": base_income,
        "projected_monthly_expense": projected_expense,
        "estimated_monthly_surplus": surplus,
        "requested_months": months,
        "needed_per_month": needed_per_month,
        "estimated_months_at_current_pace": max(1, round(remaining / surplus)) if surplus > 0 else None,
        "is_feasible_with_current_surplus": (needed_per_month <= surplus) if (needed_per_month is not None and surplus > 0) else None,
    }


def _handle_notifications_and_categories(db: Session, user_id: int, args: dict) -> dict:
    try:
        limit = max(1, min(int(args.get("limit") or 10), 20))
    except (TypeError, ValueError):
        limit = 10
    unread_only = bool(args.get("unread_only", False))
    page_data = NotificationService.list_notifications(db, user_id, page=1, page_size=limit)
    unread = NotificationService.unread_count(db, user_id)["unread_count"]
    return {
        "unread_count": unread,
        "total_notifications": page_data["total"],
        "notifications": [
            {
                "id": n.id, "type": n.type, "title": n.title,
                "content": n.content, "is_read": bool(n.is_read), "created_at": _to_iso(n.created_at),
            }
            for n in page_data["items"]
            if (not unread_only) or (not n.is_read)
        ],
        "categories": [{"id": c.id, "name": c.name, "type": c.type} for c in list_categories(db, include_hidden=False)],
    }


TOOL_HANDLERS = {
    "get_user_and_wallets": _handle_user_and_wallets,
    "get_cashflow_summary": _handle_cashflow_summary,
    "compare_periods": _handle_compare_periods,
    "get_monthly_trend": _handle_monthly_trend,
    "get_spending_habits": _handle_spending_habits,
    "search_transactions": _handle_search_transactions,
    "get_smart_analytics": _handle_smart_analytics,
    "get_budgets_status": _handle_budgets_status,
    "get_saving_goals": _handle_saving_goals,
    "simulate_saving_plan": _handle_simulate_saving_plan,
    "get_notifications_and_categories": _handle_notifications_and_categories,
}


def execute_tool(db: Session, user_id: int, name: str, args: dict | None) -> dict:
    """Run one read-only SmartFin tool strictly scoped to the authenticated user_id."""
    handler = TOOL_HANDLERS.get(name)
    if handler is None:
        return {"error": f"Tool '{name}' không được hỗ trợ."}
    try:
        return _json_safe(handler(db, user_id, args if isinstance(args, dict) else {}))
    except Exception as exc:
        return {"error": f"Không thể thực thi {name}: {type(exc).__name__}: {exc}"}
