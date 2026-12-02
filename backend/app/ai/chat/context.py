"""Read-only SQL context builders, Vietnamese period parsers, and offline fallbacks."""
import calendar
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.domain import Budget, Category, SavingGoal, Transaction, User, Wallet

TZ = ZoneInfo("Asia/Bangkok")


def _fmt_vnd(amount: int | float) -> str:
    return f"{round(amount):,} đ"


def _parse_goal_amount(text: str) -> int | None:
    lower = (text or "").lower()
    m_trieu = re.search(r"(\d+(?:[.,]\d+)?)\s*(?:triệu|trieu|tr)\b", lower)
    if m_trieu:
        return round(float(m_trieu.group(1).replace(",", ".")) * 1_000_000)

    m_nghin = re.search(r"(\d+(?:[.,]\d+)?)\s*(?:nghìn|ngàn|k)\b", lower)
    if m_nghin:
        return round(float(m_nghin.group(1).replace(",", ".")) * 1_000)

    for m_num in re.finditer(r"\b(\d[\d.,]{4,})\b", lower):
        cleaned = re.sub(r"[.,]", "", m_num.group(1))
        if cleaned.isdigit() and int(cleaned) >= 100_000:
            return int(cleaned)
    return None


def _parse_months(text: str) -> int | None:
    m = re.search(r"(?:trong|vòng|khoảng|sau)\s+(\d{1,3})\s*tháng\b", (text or "").lower())
    if m:
        months = int(m.group(1))
        if 1 <= months <= 120:
            return months
    return None


def _match_existing_goal(question: str, goals_list: list[dict]) -> dict | None:
    q_lower = (question or "").lower()
    for g in goals_list or []:
        g_name = (g.get("name") or "").strip().lower()
        if len(g_name) >= 3 and g_name in q_lower:
            return g
    return None


def _is_out_of_scope(question: str) -> bool:
    lower = (question or "").strip().lower()
    if not lower:
        return False

    if re.fullmatch(
        r"(?:hi|hello|hey|ok|oke|okay|yes|no|có|không|cảm ơn|thanks|thank you|"
        r"chào(?:\s+bạn|\s+ad|\s+bot)?|xin chào|alo|tạm biệt|bye)[!?. ]*",
        lower,
    ):
        return False

    explicit_off_topic = [
        r"\bthời tiết\b|\bdự báo thời tiết\b",
        r"\bcode\b|\blập trình\b|\bpython\b|\bjava\b|\bjavascript\b|\bsql\b|\bhtml\b|\bcss\b|\breact\b",
        r"\bpytagor?\b|\bpitagor?\b|\bcông thức\b|\bđịnh lý\b|\bphương trình\b|\bđạo hàm\b|\btích phân\b|\bhình học\b|\btoán học\b",
        r"\bvật lý\b|\bhóa học\b|\bsinh học\b|\blịch sử\b|\bđịa lý\b|\bvăn học\b|\bthơ\b|\btruyện\b|\bkể chuyện\b",
        r"\bthủ đô\b|\btổng thống\b|\bbóng đá\b|\bphim\b|\bnhạc\b|\bgame\b|\bnấu ăn\b|\btrò chơi\b|\bxổ số\b|\btử vi\b",
        r"\bdịch\s+(?:tiếng|sang|giúp)\b",
    ]
    core_finance_hints = [
        "chi", "thu", "tiêu", "tiền", "vnd", "vnđ", "ngân sách", "hạn mức",
        "số dư", "ví", "tiết kiệm", "tích lũy", "mục tiêu", "giao dịch",
        "danh mục", "hóa đơn", "lương", "thưởng", "nợ", "smartfin", "tài chính",
        "50/30/20", "bất thường", "thặng dư", "dòng tiền", "thói quen", "xu hướng",
        "so sánh", "cảnh báo", "thông báo", "dự báo chi", "chi tiêu", "thu nhập",
        "cân đối", "mua ", "triệu", "ngàn", "nghìn",
    ]
    has_core_finance = any(h in lower for h in core_finance_hints)
    if any(re.search(pat, lower) for pat in explicit_off_topic) and not has_core_finance:
        return True

    followup_or_app_hints = [
        "bạn hỗ trợ", "hỗ trợ được gì", "giúp gì", "làm được gì", "hướng dẫn",
        "tóm tắt", "chi tiết", "cụ thể", "giải thích", "tháng", "quý", "năm",
        "hôm nay", "hôm qua", "tuần", "gần đây", "lớn nhất", "cao nhất",
        "nhiều nhất", "bao nhiêu", "còn lại", "sao rồi", "thế nào",
    ]
    if has_core_finance or any(h in lower for h in followup_or_app_hints):
        return False

    return len(lower.split()) >= 3


def _period(message: str, now: datetime):
    text = message.lower()
    match = re.search(
        r"(?<!\d)(?:tháng\s*)(1[0-2]|[1-9])(?:[/-](20\d{2})|\s+năm\s+(20\d{2}))?",
        text,
    )
    if match:
        month = int(match.group(1))
        year = int(match.group(2) or match.group(3) or now.year)
    elif "tháng trước" in text:
        previous = now.replace(day=1) - timedelta(days=1)
        month, year = previous.month, previous.year
    else:
        month, year = now.month, now.year
    start = datetime(year, month, 1, tzinfo=TZ)
    end = datetime(year + (month == 12), month % 12 + 1, 1, tzinfo=TZ)
    return start, end


def _periods(message: str, now: datetime) -> list[tuple[datetime, datetime]]:
    text = message.lower()
    periods = []
    month_pattern = r"tháng\s+(1[0-2]|[1-9])(?:[/-](20\d{2})|\s+năm\s+(20\d{2}))?"
    for match in re.finditer(month_pattern, text):
        month = int(match.group(1))
        year = int(match.group(2) or match.group(3) or now.year)
        start = datetime(year, month, 1, tzinfo=TZ)
        periods.append((start, datetime(year + (month == 12), month % 12 + 1, 1, tzinfo=TZ)))
    if "tháng này" in text:
        periods.append(_period("tháng này", now))
    if "tháng trước" in text:
        periods.append(_period("tháng trước", now))
    if not periods:
        quarter = re.search(r"quý\s+([1-4])(?:[/-](20\d{2})|\s+năm\s+(20\d{2}))?", text)
        if quarter:
            year, q = int(quarter.group(2) or quarter.group(3) or now.year), int(quarter.group(1))
        elif "quý trước" in text:
            previous = now.replace(month=((now.month - 1) // 3) * 3 + 1, day=1) - timedelta(days=1)
            year, q = previous.year, (previous.month - 1) // 3 + 1
        elif "quý này" in text:
            year, q = now.year, (now.month - 1) // 3 + 1
        else:
            year = q = None
        if q is not None:
            month = (q - 1) * 3 + 1
            start = datetime(year, month, 1, tzinfo=TZ)
            end = datetime(year + (q == 4), (month + 2) % 12 + 1, 1, tzinfo=TZ)
            periods.append((start, end))
    if not periods:
        year_match = re.search(r"năm\s+(20\d{2})", text)
        if year_match or "năm nay" in text or "năm trước" in text:
            year = int(year_match.group(1)) if year_match else now.year - ("năm trước" in text)
            periods.append((datetime(year, 1, 1, tzinfo=TZ), datetime(year + 1, 1, 1, tzinfo=TZ)))
    if not periods:
        periods = [_period(message, now)]
    return list(dict.fromkeys(periods))[:4]


def _period_summary(db: Session, user_id: int, start: datetime, end: datetime) -> dict:
    base = (
        Transaction.user_id == user_id,
        Transaction.delete_at.is_(None),
        Transaction.txn_date >= start,
        Transaction.txn_date < end,
    )
    totals = (
        db.query(Transaction.type, func.coalesce(func.sum(Transaction.amount), 0))
        .filter(*base)
        .group_by(Transaction.type)
        .all()
    )
    category_rows = (
        db.query(Category.name, func.coalesce(func.sum(Transaction.amount), 0))
        .join(Transaction, Transaction.category_id == Category.id)
        .filter(*base, Transaction.type == "expense")
        .group_by(Category.id, Category.name)
        .order_by(func.sum(Transaction.amount).desc())
        .all()
    )
    return {
        "period": {"from": start.date().isoformat(), "to_exclusive": end.date().isoformat()},
        "period_totals": {kind: int(amount) for kind, amount in totals},
        "expense_by_category": [{"category": name, "amount": int(amount)} for name, amount in category_rows],
    }


def _build_advisory_metrics(
    question: str,
    summary: dict,
    monthly_income: int,
    available_balance: int,
    goals_list: list[dict],
    start: datetime,
    now: datetime,
) -> dict:
    totals = summary.get("period_totals") or {}
    income_in_period = int(totals.get("income") or 0)
    expense_in_period = int(totals.get("expense") or 0)
    base_income = income_in_period if income_in_period > 0 else int(monthly_income or 0)
    net_in_period = income_in_period - expense_in_period

    days_in_month = calendar.monthrange(start.year, start.month)[1]
    elapsed_days = max(1, (now.date() - start.date()).days + 1) if (start.year, start.month) == (now.year, now.month) else days_in_month
    projected_monthly_expense = round((expense_in_period / elapsed_days) * days_in_month)

    goal_amount = _parse_goal_amount(question)
    months = _parse_months(question)
    goal_plan = None
    if goal_amount and goal_amount > 0:
        matched_goal = _match_existing_goal(question, goals_list)
        saved_for_this_goal = int(matched_goal.get("saved") or 0) if matched_goal else 0
        remaining_target = max(0, goal_amount - saved_for_this_goal)
        monthly_saving_base = base_income - projected_monthly_expense if base_income > 0 else net_in_period
        goal_plan = {
            "target_amount": goal_amount,
            "matched_existing_goal": matched_goal.get("name") if matched_goal else None,
            "saved_for_this_goal": saved_for_this_goal,
            "remaining_target_amount": remaining_target,
            "other_goals_locked_amount": sum(
                int(g.get("saved") or 0) for g in (goals_list or []) if g is not matched_goal
            ),
            "months": months,
            "needed_per_month": round(remaining_target / months) if months else None,
            "estimated_months_at_current_pace": (
                max(1, round(remaining_target / monthly_saving_base)) if monthly_saving_base > 0 else None
            ),
            "estimated_monthly_surplus": monthly_saving_base,
        }

    return {
        "income_in_period": income_in_period,
        "expense_in_period": expense_in_period,
        "net_in_period": net_in_period,
        "projected_monthly_expense": projected_monthly_expense,
        "available_balance": available_balance,
        "goal_plan": goal_plan,
    }


def financial_context(db: Session, user_id: int, question: str, now: datetime | None = None) -> dict:
    """Assemble period totals, wallets, budgets, goals, and recent rows for user_id."""
    now = now or datetime.now(TZ)
    periods = _periods(question, now)
    start, end = periods[0]
    wallet_rows = db.query(Wallet).filter(Wallet.user_id == user_id, Wallet.is_archived.is_(False)).all()
    summary = _period_summary(db, user_id, start, end)
    comparison = [_period_summary(db, user_id, s, e) for s, e in periods[1:]]
    recent = (
        db.query(Transaction, Category.name)
        .outerjoin(Category, Transaction.category_id == Category.id)
        .filter(
            Transaction.user_id == user_id,
            Transaction.delete_at.is_(None),
            Transaction.txn_date >= start,
            Transaction.txn_date < end,
        )
        .order_by(Transaction.txn_date.desc(), Transaction.id.desc())
        .limit(30)
        .all()
    )
    budgets = (
        db.query(Budget, Category.name)
        .join(Category, Budget.category_id == Category.id)
        .filter(Budget.user_id == user_id)
        .all()
    )
    goals = db.query(SavingGoal).filter(SavingGoal.user_id == user_id).all()
    goals_payload = [
        {"name": g.name, "target": int(g.target_amount), "saved": int(g.current_amount or 0), "status": g.status}
        for g in goals
    ]
    monthly_income = int(db.query(User.monthly_income).filter(User.id == user_id).scalar() or 0)
    available_balance = sum(int(w.balance or 0) for w in wallet_rows)
    advisory = _build_advisory_metrics(
        question=question, summary=summary, monthly_income=monthly_income,
        available_balance=available_balance, goals_list=goals_payload, start=start, now=now,
    )

    return {
        **summary,
        "comparison_periods": comparison,
        "currency": "VND",
        "wallets": [{"name": w.name, "balance": int(w.balance or 0)} for w in wallet_rows],
        "available_balance": available_balance,
        "planned_monthly_income": monthly_income,
        "budgets": [
            {
                "category": name,
                "limit": int(b.budget_amount),
                "spent_all_time": int(b.current_amount or 0),
                "remaining_all_time": int(b.budget_amount) - int(b.current_amount or 0),
            }
            for b, name in budgets
        ],
        "saving_goals": goals_payload,
        "advisory_metrics": advisory,
        "recent_transactions_in_period": [
            {
                "date": t.txn_date.isoformat(),
                "type": t.type,
                "amount": int(t.amount),
                "category": name,
                "note": (t.note or "")[:120],
            }
            for t, name in recent
        ],
        "recent_transactions_limit": 30,
    }


def build_starter_suggestions(db: Session, user_id: int) -> list[str]:
    """Generate personalized starter prompts scoped strictly to user_id."""
    suggestions: list[str] = ["Tháng này tôi tiêu hết bao nhiêu?"]

    budgets = db.query(Budget).filter(Budget.user_id == user_id).all()
    if any(int(b.budget_amount or 0) > 0 and (int(b.current_amount or 0) / int(b.budget_amount)) >= 0.8 for b in budgets):
        suggestions.append("Kiểm tra ngân sách và cảnh báo sắp vượt")
    elif budgets:
        suggestions.append("Tình hình ngân sách các danh mục hiện tại")

    active_goal = (
        db.query(SavingGoal)
        .filter(SavingGoal.user_id == user_id, SavingGoal.status == "active")
        .order_by(SavingGoal.id.desc())
        .first()
    )
    if active_goal:
        suggestions.append(f"Xem tiến độ mục tiêu {active_goal.name}")
    else:
        suggestions.append("Gợi ý kế hoạch tiết kiệm với thu nhập hiện tại")

    suggestions.extend([
        "Khoản chi tiêu nào lớn nhất gần đây?",
        "Phân tích 50/30/20 và dự báo chi tiêu tháng tới",
        "So sánh chi tiêu tháng này với tháng trước",
    ])
    return list(dict.fromkeys(suggestions))[:5]


def _fallback_answer(question: str, facts: dict) -> str:
    lower = (question or "").strip().lower()
    totals = facts.get("period_totals") or {}
    expense = int(totals.get("expense") or 0)
    income = int(totals.get("income") or 0)
    saving = int(totals.get("saving") or 0)
    balance = int(facts.get("available_balance") or 0)
    top_cats = facts.get("expense_by_category") or []
    budgets = facts.get("budgets") or []
    comparison = facts.get("comparison_periods") or []
    goal_plan = (facts.get("advisory_metrics") or {}).get("goal_plan")
    period_str = f"{facts['period']['from']} đến {facts['period']['to_exclusive']}"

    if re.fullmatch(r"(?:hi|hello|hey|chào(?:\s+bạn|\s+ad|\s+bot)?|xin chào|alo)[!?. ]*", lower):
        return (
            "Chào bạn! Mình là trợ lý tài chính SmartFin. "
            "Bạn có thể hỏi về số dư ví, thu chi theo tháng/quý/năm, ngân sách hoặc kế hoạch tiết kiệm."
        )

    if goal_plan:
        target = goal_plan["target_amount"]
        remaining = goal_plan.get("remaining_target_amount", target)
        if goal_plan.get("needed_per_month"):
            return (
                f"Với mục tiêu {_fmt_vnd(target)}, phần cần tích lũy thêm là {_fmt_vnd(remaining)}. "
                f"Trong {goal_plan['months']} tháng, bạn cần để dành khoảng {_fmt_vnd(goal_plan['needed_per_month'])} mỗi tháng "
                f"(số dư ví hiện tại {_fmt_vnd(balance)})."
            )
        if goal_plan.get("estimated_months_at_current_pace"):
            return (
                f"Với mục tiêu {_fmt_vnd(target)}, phần cần tích lũy thêm là {_fmt_vnd(remaining)} "
                f"và phần dư ước tính {_fmt_vnd(goal_plan['estimated_monthly_surplus'])}/tháng, "
                f"bạn có thể cần khoảng {goal_plan['estimated_months_at_current_pace']} tháng."
            )

    if any(k in lower for k in ("số dư", "còn bao nhiêu tiền", "trong ví", "ví của tôi")):
        wallets = facts.get("wallets") or []
        detail = ", ".join(f"{w['name']}: {_fmt_vnd(w['balance'])}" for w in wallets)
        suffix = f" ({detail})" if detail else ""
        return f"Số dư khả dụng hiện tại của bạn là {_fmt_vnd(balance)}{suffix}."

    if any(k in lower for k in ("ngân sách", "hạn mức")) and budgets:
        summary_b = "; ".join(
            f"{b['category']}: hạn mức {_fmt_vnd(b['limit'])}, đã chi lũy kế {_fmt_vnd(b['spent_all_time'])}"
            for b in budgets[:5]
        )
        return f"Tình hình ngân sách hiện tại của bạn: {summary_b}."

    saving_goals = facts.get("saving_goals") or []
    if any(k in lower for k in ("mục tiêu", "tiết kiệm")) and saving_goals:
        summary_g = "; ".join(
            f"{g['name']}: đã có {_fmt_vnd(g['saved'])} / {_fmt_vnd(g['target'])}"
            for g in saving_goals[:5]
        )
        return f"Các mục tiêu tiết kiệm hiện tại của bạn: {summary_g}."

    if comparison:
        all_periods = [{"period": facts["period"], "period_totals": totals}, *comparison]
        comp_parts = [
            f"kỳ {p['period']['from']}–{p['period']['to_exclusive']}: thu {_fmt_vnd(p['period_totals'].get('income', 0))}, chi {_fmt_vnd(p['period_totals'].get('expense', 0))}"
            for p in all_periods
        ]
        return "So sánh các kỳ: " + "; ".join(comp_parts) + "."

    parts = [
        f"Trong kỳ {period_str}, tổng thu {_fmt_vnd(income)}, tổng chi {_fmt_vnd(expense)}"
        + (f", tiết kiệm {_fmt_vnd(saving)}" if saving else "")
        + f", số dư khả dụng hiện tại {_fmt_vnd(balance)}."
    ]
    if top_cats:
        top0 = top_cats[0]
        parts.append(f"Danh mục chi cao nhất kỳ này là {top0['category']} với {_fmt_vnd(top0['amount'])}.")
    return " ".join(parts)


def _fallback_meta(question: str, facts: dict) -> dict:
    lower = (question or "").lower()
    links = []
    if any(k in lower for k in ("ngân sách", "hạn mức")) and facts.get("budgets"):
        links.append({"kind": "page", "label": "Quản lý Ngân sách", "href": "/budget", "meta": "Kiểm tra hạn mức"})
    elif any(k in lower for k in ("mục tiêu", "tiết kiệm")) and facts.get("saving_goals"):
        links.append({"kind": "page", "label": "Trang Mục tiêu tiết kiệm", "href": "/savings", "meta": "Xem chi tiết"})
    elif facts.get("wallets"):
        links.append({"kind": "page", "label": "Xem danh sách giao dịch", "href": "/transactions", "meta": "Chi tiết thu chi"})
    return {
        "links": links,
        "suggestions": [],
    }
