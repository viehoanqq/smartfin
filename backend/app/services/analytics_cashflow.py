"""Cashflow aggregation, monthly trends, spending habits, and period comparison."""
import calendar
from collections import defaultdict
from datetime import date, datetime, time
from typing import Optional

from sqlalchemy.orm import Session

from app.models import Category, Transaction
from app.services.analytics_forecast import VN_TZ, now_vn


def resolve_date_range(
    from_date: Optional[date],
    to_date: Optional[date],
) -> tuple[date, date, datetime, datetime]:
    today = now_vn().date()
    if from_date is None and to_date is None:
        last_day = calendar.monthrange(today.year, today.month)[1]
        start_d, end_d = date(today.year, today.month, 1), date(today.year, today.month, last_day)
    elif from_date is not None and to_date is not None:
        start_d, end_d = (from_date, to_date) if from_date <= to_date else (to_date, from_date)
    elif from_date is not None:
        start_d, end_d = from_date, max(from_date, today)
    else:
        start_d, end_d = date(to_date.year, to_date.month, 1), to_date

    start_dt = datetime.combine(start_d, time(0, 0, 0, 0), tzinfo=VN_TZ)
    end_dt = datetime.combine(end_d, time(23, 59, 59, 999999), tzinfo=VN_TZ)
    return start_d, end_d, start_dt, end_dt


def fetch_transactions_in_range(
    db: Session,
    user_id: int,
    start_dt: datetime,
    end_dt: datetime,
    *,
    category_id: Optional[int] = None,
    txn_type: Optional[str] = None,
    search_q: Optional[str] = None,
) -> list[Transaction]:
    query = db.query(Transaction).filter(
        Transaction.user_id == user_id,
        Transaction.delete_at.is_(None),
        Transaction.txn_date >= start_dt,
        Transaction.txn_date <= end_dt,
    )
    if category_id:
        query = query.filter(Transaction.category_id == category_id)
    if txn_type:
        query = query.filter(Transaction.type == txn_type)
    if search_q:
        query = query.filter(Transaction.note.ilike(f"%{search_q.strip()}%"))
    return query.order_by(Transaction.txn_date.desc(), Transaction.id.desc()).all()


def summarize_cashflow_rows(rows: list[Transaction], cat_map: dict[int, str]) -> dict:
    totals = {"income": 0, "expense": 0, "saving": 0}
    counts = {"income": 0, "expense": 0, "saving": 0}
    cat_totals = {"expense": defaultdict(int), "income": defaultdict(int)}

    for t in rows:
        amt = int(t.amount or 0)
        kind = t.type
        if kind in totals:
            totals[kind] += amt
            counts[kind] += 1
        if kind in cat_totals:
            cat_totals[kind][t.category_id] += amt

    def _rank_categories(bucket: dict, denom: int) -> list[dict]:
        return [
            {
                "category_id": cid,
                "category_name": cat_map.get(cid, f"Danh mục #{cid}"),
                "amount": amt,
                "share_percent": round((amt / denom) * 100, 1) if denom > 0 else 0.0,
            }
            for cid, amt in sorted(bucket.items(), key=lambda x: x[1], reverse=True)
        ]

    top_txns = sorted(rows, key=lambda t: int(t.amount or 0), reverse=True)[:3]
    expense_count = counts["expense"]
    return {
        "totals": {
            **totals,
            "net_flow": totals["income"] - totals["expense"] - totals["saving"],
            "transaction_count": len(rows),
            "counts_by_type": counts,
            "average_expense": round(totals["expense"] / expense_count) if expense_count else 0,
        },
        "expense_by_category": _rank_categories(cat_totals["expense"], totals["expense"]),
        "income_by_category": _rank_categories(cat_totals["income"], totals["income"]),
        "top_transactions": [
            {
                "id": t.id,
                "date": t.txn_date.isoformat() if t.txn_date else None,
                "type": t.type,
                "amount": int(t.amount or 0),
                "category_name": cat_map.get(t.category_id, f"Danh mục #{t.category_id}"),
                "note": (t.note or "")[:80],
            }
            for t in top_txns
        ],
    }


def get_cashflow_summary(
    db: Session,
    user_id: int,
    from_date: Optional[date] = None,
    to_date: Optional[date] = None,
    category_id: Optional[int] = None,
    txn_type: Optional[str] = None,
    q: Optional[str] = None,
) -> dict:
    """Aggregate income/expense/saving and category breakdown over an arbitrary date range."""
    start_d, end_d, start_dt, end_dt = resolve_date_range(from_date, to_date)
    cat_map = {c.id: c.name for c in db.query(Category).all()}
    rows = fetch_transactions_in_range(
        db, user_id, start_dt, end_dt, category_id=category_id, txn_type=txn_type, search_q=q,
    )
    return {
        "period": {"from": start_d.isoformat(), "to": end_d.isoformat(), "days": (end_d - start_d).days + 1},
        "filters": {"category_id": category_id, "type": txn_type, "q": q},
        **summarize_cashflow_rows(rows, cat_map),
    }


def get_monthly_trend(db: Session, user_id: int, months: int = 6) -> dict:
    """Compute month-by-month income, expense, saving trend over trailing N months."""
    months = max(2, min(int(months or 6), 24))
    today = now_vn().date()
    y, m = today.year, today.month
    month_keys: list[tuple[int, int]] = []
    for _ in range(months):
        month_keys.append((y, m))
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    month_keys.reverse()

    first_y, first_m = month_keys[0]
    last_y, last_m = month_keys[-1]
    start_dt = datetime(first_y, first_m, 1, 0, 0, 0, tzinfo=VN_TZ)
    end_d = date(last_y, last_m, calendar.monthrange(last_y, last_m)[1])
    end_dt = datetime.combine(end_d, time(23, 59, 59, 999999), tzinfo=VN_TZ)

    rows = fetch_transactions_in_range(db, user_id, start_dt, end_dt)
    buckets = {f"{yr:04d}-{mo:02d}": {"income": 0, "expense": 0, "saving": 0, "count": 0} for yr, mo in month_keys}

    for t in rows:
        if not t.txn_date:
            continue
        dt_vn = t.txn_date.astimezone(VN_TZ) if t.txn_date.tzinfo else t.txn_date.replace(tzinfo=VN_TZ)
        ym = f"{dt_vn.year:04d}-{dt_vn.month:02d}"
        if ym in buckets:
            buckets[ym]["count"] += 1
            if t.type in buckets[ym]:
                buckets[ym][t.type] += int(t.amount or 0)

    series, prev_exp = [], None
    for ym in sorted(buckets.keys()):
        b = buckets[ym]
        exp, inc, sav = b["expense"], b["income"], b["saving"]
        change_pct = round(((exp - prev_exp) / prev_exp) * 100, 1) if prev_exp and prev_exp > 0 else None
        series.append({
            "month": ym, "income": inc, "expense": exp, "saving": sav,
            "net_flow": inc - exp - sav, "transaction_count": b["count"],
            "mom_expense_change_percent": change_pct,
        })
        prev_exp = exp

    non_zero = [item for item in series if item["expense"] > 0]
    return {
        "months": months,
        "period": {"from": f"{first_y:04d}-{first_m:02d}-01", "to": end_d.isoformat()},
        "series": series,
        "average_monthly_expense": round(sum(i["expense"] for i in series) / len(series)),
        "average_monthly_income": round(sum(i["income"] for i in series) / len(series)),
        "peak_expense_month": max(non_zero, key=lambda x: x["expense"]) if non_zero else None,
        "lowest_expense_month": min(non_zero, key=lambda x: x["expense"]) if non_zero else None,
    }


def get_spending_habits(
    db: Session,
    user_id: int,
    from_date: Optional[date] = None,
    to_date: Optional[date] = None,
) -> dict:
    """Analyze weekday vs weekend spend, largest single expenses, and recurring notes."""
    start_d, end_d, start_dt, end_dt = resolve_date_range(from_date, to_date)
    cat_map = {c.id: c.name for c in db.query(Category).all()}
    rows = fetch_transactions_in_range(db, user_id, start_dt, end_dt, txn_type="expense")

    weekday_total = weekday_count = weekend_total = weekend_count = 0
    days_seen, note_groups, top_expenses = set(), {}, []

    for t in rows:
        amt = int(t.amount or 0)
        dt_vn = (t.txn_date.astimezone(VN_TZ) if t.txn_date.tzinfo else t.txn_date.replace(tzinfo=VN_TZ)) if t.txn_date else None
        if dt_vn:
            days_seen.add(dt_vn.date())
            if dt_vn.weekday() >= 5:
                weekend_total += amt
                weekend_count += 1
            else:
                weekday_total += amt
                weekday_count += 1

        raw_note = (t.note or "").strip()
        if raw_note:
            grp = note_groups.setdefault(raw_note.lower(), {"note": raw_note[:80], "count": 0, "total_amount": 0})
            grp["count"] += 1
            grp["total_amount"] += amt

        top_expenses.append({
            "id": t.id, "date": dt_vn.date().isoformat() if dt_vn else None, "amount": amt,
            "category_name": cat_map.get(t.category_id, f"Danh mục #{t.category_id}"), "note": raw_note[:100],
        })

    top_expenses.sort(key=lambda x: x["amount"], reverse=True)
    frequent_notes = sorted(note_groups.values(), key=lambda x: (x["count"], x["total_amount"]), reverse=True)[:5]
    total_exp = weekday_total + weekend_total
    period_days = (end_d - start_d).days + 1
    return {
        "period": {"from": start_d.isoformat(), "to": end_d.isoformat(), "days": period_days},
        "total_expense": total_exp,
        "expense_count": len(rows),
        "active_spending_days": len(days_seen),
        "daily_average_over_period": round(total_exp / max(1, period_days)),
        "weekday_vs_weekend": {
            "weekday": {"total": weekday_total, "count": weekday_count, "average_per_txn": round(weekday_total / weekday_count) if weekday_count else 0},
            "weekend": {"total": weekend_total, "count": weekend_count, "average_per_txn": round(weekend_total / weekend_count) if weekend_count else 0},
        },
        "top_expenses": top_expenses[:5],
        "frequent_notes": frequent_notes,
    }


def compare_periods(
    db: Session,
    user_id: int,
    base_from: date,
    base_to: date,
    compare_from: date,
    compare_to: date,
) -> dict:
    """Compare cashflow and per-category expense deltas between any two date ranges."""
    base_summary = get_cashflow_summary(db, user_id, base_from, base_to)
    cmp_summary = get_cashflow_summary(db, user_id, compare_from, compare_to)
    b_tot, c_tot = base_summary["totals"], cmp_summary["totals"]

    deltas = {
        metric: {
            "base": b_tot[metric],
            "compare": c_tot[metric],
            "diff": c_tot[metric] - b_tot[metric],
            "change_percent": round(((c_tot[metric] - b_tot[metric]) / b_tot[metric]) * 100, 1) if b_tot[metric] else None,
        }
        for metric in ("income", "expense", "saving", "net_flow")
    }

    b_cats = {c["category_name"]: c["amount"] for c in base_summary["expense_by_category"]}
    c_cats = {c["category_name"]: c["amount"] for c in cmp_summary["expense_by_category"]}
    cat_changes = [
        {
            "category_name": cname,
            "base_amount": b_cats.get(cname, 0),
            "compare_amount": c_cats.get(cname, 0),
            "diff": c_cats.get(cname, 0) - b_cats.get(cname, 0),
            "change_percent": round(((c_cats.get(cname, 0) - b_cats.get(cname, 0)) / b_cats[cname]) * 100, 1) if b_cats.get(cname, 0) > 0 else None,
        }
        for cname in sorted(set(b_cats.keys()) | set(c_cats.keys()))
    ]
    cat_changes.sort(key=lambda x: abs(x["diff"]), reverse=True)
    return {"base": base_summary, "compare": cmp_summary, "deltas": deltas, "category_changes": cat_changes[:8]}
