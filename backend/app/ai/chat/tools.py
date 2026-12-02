"""Read-only Gemini Function Calling declarations and BE service dispatchers."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Optional
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.models.domain import Category, Transaction, User, Wallet
from app.services.analytics_service import AnalyticsService
from app.services.budget_service import BudgetService
from app.services.category import list_categories
from app.services.notification_service import NotificationService
from app.services.saving_service import SavingService, _compute_deadline
from app.services.transaction_service import TransactionService

TZ = ZoneInfo("Asia/Bangkok")


GEMINI_TOOLS = [
    {
        "functionDeclarations": [
            {
                "name": "get_user_and_wallets",
                "description": (
                    "Lấy thông tin ví tiền hiện có, số dư từng ví, tổng số dư khả dụng (available_balance), "
                    "tên hiển thị và thu nhập hàng tháng khai báo của người dùng."
                ),
                "parameters": {"type": "object", "properties": {}},
            },
            {
                "name": "get_cashflow_summary",
                "description": (
                    "Tổng hợp chính xác từ SQL tổng thu (income), tổng chi (expense), tổng tiết kiệm (saving), "
                    "dòng tiền ròng và phân bổ chi/thu theo từng danh mục trong bất kỳ khoảng ngày YYYY-MM-DD nào. "
                    "Mặc định là tháng hiện tại nếu không truyền ngày."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "from_date": {"type": "string", "description": "Ngày bắt đầu lọc định dạng YYYY-MM-DD"},
                        "to_date": {"type": "string", "description": "Ngày kết thúc lọc định dạng YYYY-MM-DD"},
                        "category_name": {"type": "string", "description": "Tên danh mục tiếng Việt (vd: Ăn uống, Di chuyển)"},
                        "txn_type": {"type": "string", "description": "Loại giao dịch: income, expense hoặc saving"},
                        "keyword": {"type": "string", "description": "Từ khóa cần lọc trong ghi chú giao dịch"},
                    },
                },
            },
            {
                "name": "compare_periods",
                "description": (
                    "So sánh thu nhập, chi tiêu, tiết kiệm, dòng tiền ròng và biến động từng danh mục chi tiêu "
                    "giữa hai khoảng thời gian (kỳ gốc vs kỳ so sánh)."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "base_from": {"type": "string", "description": "Ngày bắt đầu kỳ gốc (YYYY-MM-DD)"},
                        "base_to": {"type": "string", "description": "Ngày kết thúc kỳ gốc (YYYY-MM-DD)"},
                        "compare_from": {"type": "string", "description": "Ngày bắt đầu kỳ so sánh (YYYY-MM-DD)"},
                        "compare_to": {"type": "string", "description": "Ngày kết thúc kỳ so sánh (YYYY-MM-DD)"},
                    },
                    "required": ["base_from", "base_to", "compare_from", "compare_to"],
                },
            },
            {
                "name": "get_monthly_trend",
                "description": (
                    "Lấy chuỗi xu hướng thu, chi, tiết kiệm từng tháng trong N tháng gần nhất (2..24), "
                    "kèm tỷ lệ % tăng/giảm chi tiêu giữa các tháng, tháng chi cao nhất và thấp nhất."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "months": {"type": "integer", "description": "Số tháng gần nhất cần xem (mặc định 6, từ 2 đến 24)"},
                    },
                },
            },
            {
                "name": "get_spending_habits",
                "description": (
                    "Phân tích thói quen chi tiêu trong khoảng ngày: chi ngày thường vs cuối tuần, "
                    "trung bình mỗi ngày, top 5 khoản chi lớn nhất và các nội dung chi lặp lại nhiều lần."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "from_date": {"type": "string", "description": "Ngày bắt đầu YYYY-MM-DD (mặc định đầu tháng hiện tại)"},
                        "to_date": {"type": "string", "description": "Ngày kết thúc YYYY-MM-DD (mặc định cuối tháng hiện tại)"},
                    },
                },
            },
            {
                "name": "search_transactions",
                "description": (
                    "Tìm kiếm và liệt kê chi tiết từng giao dịch (tối đa 50 dòng/lần) theo khoảng ngày, "
                    "danh mục, loại thu/chi/tiết kiệm hoặc từ khóa trong ghi chú."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "from_date": {"type": "string", "description": "Từ ngày YYYY-MM-DD"},
                        "to_date": {"type": "string", "description": "Đến ngày YYYY-MM-DD"},
                        "category_name": {"type": "string", "description": "Tên danh mục tiếng Việt"},
                        "txn_type": {"type": "string", "description": "Loại: income, expense hoặc saving"},
                        "keyword": {"type": "string", "description": "Từ khóa tìm trong ghi chú"},
                        "page": {"type": "integer", "description": "Số trang (mặc định 1)"},
                        "size": {"type": "integer", "description": "Số giao dịch tối đa trả về (1..50, mặc định 20)"},
                    },
                },
            },
            {
                "name": "get_smart_analytics",
                "description": (
                    "Lấy phân tích tài chính thông minh của tháng hiện tại từ SmartFin Analytics: "
                    "cảnh báo sớm ngân sách sắp vượt (early_warnings), giao dịch bất thường (anomalies), "
                    "insights chi tiêu, dự báo chi tiêu tháng tới (forecast) và gợi ý chia ngân sách 50/30/20."
                ),
                "parameters": {"type": "object", "properties": {}},
            },
            {
                "name": "get_budgets_status",
                "description": (
                    "Lấy danh sách ngân sách hiện tại của người dùng, gồm hạn mức, tổng đã chi lũy kế, "
                    "số tiền còn lại, phần trăm đã dùng và trạng thái vượt/gần vượt hạn mức."
                ),
                "parameters": {"type": "object", "properties": {}},
            },
            {
                "name": "get_saving_goals",
                "description": (
                    "Lấy danh sách mục tiêu tiết kiệm hiện có (số mục tiêu, đã tiết kiệm, còn thiếu, tiến độ %, "
                    "hạn chót, trạng thái). Nếu truyền goal_name khớp tên mục tiêu sẽ trả thêm lịch sử các lần nộp tiền."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "goal_name": {"type": "string", "description": "Tên hoặc một phần tên mục tiêu tiết kiệm cần xem chi tiết"},
                    },
                },
            },
            {
                "name": "simulate_saving_plan",
                "description": (
                    "Tính toán kế hoạch tiết kiệm chính xác cho một mục tiêu tài chính dựa trên dữ liệu thực tế của user: "
                    "số tiền cần tích lũy thêm (chỉ trừ tiền đã góp nếu khớp đúng mục tiêu sẵn có), số tiền cần để dành mỗi tháng, "
                    "và ước tính số tháng hoàn thành theo thặng dư hiện tại."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "target_amount": {"type": "integer", "description": "Tổng số tiền mục tiêu bằng VND (vd: 25000000)"},
                        "months": {"type": "integer", "description": "Số tháng mong muốn hoàn thành (1..120, tùy chọn)"},
                        "goal_name": {"type": "string", "description": "Tên mục tiêu (nếu đang góp cho mục tiêu có sẵn trong saving_goals)"},
                    },
                    "required": ["target_amount"],
                },
            },
            {
                "name": "get_notifications_and_categories",
                "description": (
                    "Lấy các thông báo cảnh báo gần đây (vượt ngân sách 80%/100%, mục tiêu tiết kiệm) "
                    "cùng danh sách danh mục thu/chi/tiết kiệm hợp lệ trên hệ thống SmartFin."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "unread_only": {"type": "boolean", "description": "Chỉ lọc thông báo chưa đọc"},
                        "limit": {"type": "integer", "description": "Số thông báo tối đa cần lấy (1..20, mặc định 10)"},
                    },
                },
            },
        ]
    }
]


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
    cats = db.query(Category).all()
    exact = next((c for c in cats if c.name.strip().lower() == needle), None)
    if exact:
        return exact.id, None
    partial = next((c for c in cats if needle in c.name.strip().lower()), None)
    if partial:
        return partial.id, None
    return None, {
        "error": f"Không tìm thấy danh mục '{category_name}'.",
        "available_categories": [{"id": c.id, "name": c.name, "type": c.type} for c in cats],
    }


def _to_iso(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def _json_safe(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    return value


def _handle_user_and_wallets(db: Session, user_id: int, args: dict) -> dict:
    user = db.query(User).filter(User.id == user_id).first()
    wallets = db.query(Wallet).filter(Wallet.user_id == user_id, Wallet.is_archived.is_(False)).all()
    available_balance = sum(int(w.balance or 0) for w in wallets)
    return {
        "full_name": getattr(user, "full_name", None) if user else None,
        "planned_monthly_income": int(getattr(user, "monthly_income", 0) or 0) if user else 0,
        "currency": "VND",
        "available_balance": available_balance,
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


def _handle_cashflow_summary(db: Session, user_id: int, args: dict) -> dict:
    from_d, err = _parse_opt_date(args.get("from_date"), "from_date")
    if err:
        return {"error": err}
    to_d, err = _parse_opt_date(args.get("to_date"), "to_date")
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
        from_date=from_d,
        to_date=to_d,
        category_id=cat_id,
        txn_type=txn_type,
        q=(args.get("keyword") or "").strip() or None,
    )


def _handle_compare_periods(db: Session, user_id: int, args: dict) -> dict:
    parsed: dict[str, date] = {}
    for key in ("base_from", "base_to", "compare_from", "compare_to"):
        d_val, err = _parse_opt_date(args.get(key), key)
        if err or d_val is None:
            return {"error": err or f"Thiếu tham số bắt buộc {key} (YYYY-MM-DD)."}
        parsed[key] = d_val
    return AnalyticsService.compare_periods(
        db, user_id,
        parsed["base_from"], parsed["base_to"],
        parsed["compare_from"], parsed["compare_to"],
    )


def _handle_monthly_trend(db: Session, user_id: int, args: dict) -> dict:
    months = args.get("months", 6)
    try:
        months_int = int(months)
    except (TypeError, ValueError):
        months_int = 6
    return AnalyticsService.get_monthly_trend(db, user_id, months=months_int)


def _handle_spending_habits(db: Session, user_id: int, args: dict) -> dict:
    from_d, err = _parse_opt_date(args.get("from_date"), "from_date")
    if err:
        return {"error": err}
    to_d, err = _parse_opt_date(args.get("to_date"), "to_date")
    if err:
        return {"error": err}
    return AnalyticsService.get_spending_habits(db, user_id, from_date=from_d, to_date=to_d)


def _handle_search_transactions(db: Session, user_id: int, args: dict) -> dict:
    from_d, err = _parse_opt_date(args.get("from_date"), "from_date")
    if err:
        return {"error": err}
    to_d, err = _parse_opt_date(args.get("to_date"), "to_date")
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
        db=db,
        user_id=user_id,
        from_date=from_d,
        to_date=to_d,
        category_id=cat_id,
        txn_type=txn_type,
        q=(args.get("keyword") or "").strip() or None,
        page=page,
        size=size,
    )
    cat_map = {c.id: c.name for c in db.query(Category).all()}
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
    cat_map = {c.id: c.name for c in db.query(Category).all()}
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
    deadline = _compute_deadline(g)
    payload = {
        "id": g.id,
        "name": g.name,
        "target_amount": target,
        "saved_amount": saved,
        "remaining_amount": max(0, target - saved),
        "progress_percent": round((saved / target) * 100, 1) if target > 0 else 0.0,
        "period": g.period,
        "duration_value": g.duration_value,
        "deadline": _to_iso(deadline),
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
    matched = None
    if goal_name:
        matched = next(
            (g for g in goals if goal_name in (g.name or "").strip().lower()),
            None,
        )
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

    months_raw = args.get("months")
    months = None
    if months_raw is not None:
        try:
            m_val = int(months_raw)
            if 1 <= m_val <= 120:
                months = m_val
        except (TypeError, ValueError):
            months = None

    analysis = AnalyticsService.get_smart_analysis(db, user_id, sync_notifications=False)
    user = db.query(User).filter(User.id == user_id).first()
    wallets = db.query(Wallet).filter(Wallet.user_id == user_id, Wallet.is_archived.is_(False)).all()
    available_balance = sum(int(w.balance or 0) for w in wallets)

    goals = SavingService(db).get_user_goals(user_id)
    goal_name = (args.get("goal_name") or "").strip().lower()
    matched = next(
        (g for g in goals if goal_name and goal_name in (g.name or "").strip().lower()),
        None,
    )
    saved_for_goal = int(matched.current_amount or 0) if matched else 0
    other_locked = sum(int(g.current_amount or 0) for g in goals if g is not matched)
    remaining = max(0, target_amount - saved_for_goal)

    month_income = int(analysis["summary"].get("total_income") or 0)
    profile_income = int(getattr(user, "monthly_income", 0) or 0) if user else 0
    base_income = month_income if month_income > 0 else profile_income
    projected_expense = int(analysis["forecast"].get("predicted_total_expense") or 0)
    monthly_surplus = base_income - projected_expense if base_income > 0 else (month_income - int(analysis["summary"].get("total_expense") or 0))

    needed_per_month = round(remaining / months) if months else None
    est_months = max(1, round(remaining / monthly_surplus)) if monthly_surplus > 0 else None
    feasible = (
        needed_per_month <= monthly_surplus
        if (needed_per_month is not None and monthly_surplus > 0)
        else None
    )

    return {
        "target_amount": target_amount,
        "matched_existing_goal": matched.name if matched else None,
        "saved_for_this_goal": saved_for_goal,
        "remaining_target_amount": remaining,
        "other_goals_locked_amount": other_locked,
        "available_balance": available_balance,
        "base_monthly_income": base_income,
        "projected_monthly_expense": projected_expense,
        "estimated_monthly_surplus": monthly_surplus,
        "requested_months": months,
        "needed_per_month": needed_per_month,
        "estimated_months_at_current_pace": est_months,
        "is_feasible_with_current_surplus": feasible,
    }


def _handle_notifications_and_categories(db: Session, user_id: int, args: dict) -> dict:
    try:
        limit = max(1, min(int(args.get("limit") or 10), 20))
    except (TypeError, ValueError):
        limit = 10
    unread_only = bool(args.get("unread_only", False))
    page_data = NotificationService.list_notifications(db, user_id, page=1, page_size=limit)
    unread = NotificationService.unread_count(db, user_id)["unread_count"]
    items = [
        {
            "id": n.id,
            "type": n.type,
            "title": n.title,
            "content": n.content,
            "is_read": bool(n.is_read),
            "created_at": _to_iso(n.created_at),
        }
        for n in page_data["items"]
        if (not unread_only) or (not n.is_read)
    ]
    cats = list_categories(db, include_hidden=False)
    return {
        "unread_count": unread,
        "total_notifications": page_data["total"],
        "notifications": items,
        "categories": [{"id": c.id, "name": c.name, "type": c.type} for c in cats],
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
