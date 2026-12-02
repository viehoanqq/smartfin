import calendar
from collections import defaultdict
import csv
from datetime import date, datetime, time, timedelta, timezone
import math
from pathlib import Path
import statistics
from typing import Optional
from sqlalchemy.orm import Session

from app.models import Budget, Category, Transaction, User
from app.services.notification_service import NotificationService

VN_TZ = timezone(timedelta(hours=7))


class AnalyticsService:

    @staticmethod
    def _now_vn() -> datetime:
        return datetime.now(VN_TZ).replace(tzinfo=None)

    @staticmethod
    def _month_bounds(target_date: date):
        last_day = calendar.monthrange(target_date.year, target_date.month)[1]
        start_dt = datetime(target_date.year, target_date.month, 1, 0, 0, 0)
        end_dt = datetime(target_date.year, target_date.month, last_day, 23, 59, 59)
        return start_dt, end_dt, last_day

    @staticmethod
    def _prev_month_bounds(target_date: date):
        first_this_month = date(target_date.year, target_date.month, 1)
        last_prev_day = first_this_month - timedelta(days=1)
        return AnalyticsService._month_bounds(last_prev_day)

    @staticmethod
    def _next_month_date(target_date: date) -> date:
        if target_date.month == 12:
            return date(target_date.year + 1, 1, 1)
        return date(target_date.year, target_date.month + 1, 1)

    @staticmethod
    def _load_ml_category_names() -> list[str]:
        """Đọc danh sách tên danh mục từ ml/data/category_examples.csv nếu có."""
        base_dir = Path(__file__).resolve().parents[3]
        csv_path = base_dir / "ml" / "data" / "category_examples.csv"
        if not csv_path.exists():
            return []

        names = []
        seen = set()
        try:
            with csv_path.open("r", encoding="utf-8") as f:
                reader = csv.reader(f)
                for row in reader:
                    if not row or len(row) < 2:
                        continue
                    cat = row[1].strip()
                    if cat and cat.lower() not in seen and cat.lower() != "category":
                        seen.add(cat.lower())
                        names.append(cat)
        except OSError:
            return []
        return names

    @staticmethod
    def evaluate_single_budget(
        budget: Budget,
        category_name: str,
        today: date,
        elapsed_days: int,
        total_days: int,
    ) -> dict | None:
        limit_amount = int(budget.budget_amount or 0)
        if limit_amount <= 0:
            return None

        spent_amount = int(budget.current_amount or 0)
        daily_pace = spent_amount / max(1, elapsed_days)
        projected_spent = round(daily_pace * total_days)
        usage_percent = round((spent_amount / limit_amount) * 100, 1)

        if spent_amount > limit_amount:
            over_amount = spent_amount - limit_amount
            msg = (
                f"Ngân sách {category_name} đã vượt hạn mức {over_amount:,} đ — "
                f"{spent_amount:,} đ / {limit_amount:,} đ."
            )
            return {
                "budget_id": budget.id,
                "category_id": budget.category_id,
                "category_name": category_name,
                "notif_type": "budget_exceeded",
                "title": f"Vượt ngân sách {category_name}",
                "severity": "critical",
                "spent_amount": spent_amount,
                "limit_amount": limit_amount,
                "projected_spent": projected_spent,
                "usage_percent": usage_percent,
                "predicted_exceed_day": today.day,
                "message": msg,
            }

        if projected_spent > limit_amount and daily_pace > 0:
            days_to_limit = math.ceil(limit_amount / daily_pace)
            predicted_day = min(total_days, max(today.day, days_to_limit))
            msg = (
                f"Với tốc độ chi {round(daily_pace):,} đ/ngày, bạn dự kiến sẽ chạm/vượt "
                f"ngân sách {category_name} {limit_amount:,} đ vào ngày {predicted_day}/{today.month}."
            )
            return {
                "budget_id": budget.id,
                "category_id": budget.category_id,
                "category_name": category_name,
                "notif_type": "budget_warning",
                "title": f"Cảnh báo sớm ngân sách {category_name}",
                "severity": "warning",
                "spent_amount": spent_amount,
                "limit_amount": limit_amount,
                "projected_spent": projected_spent,
                "usage_percent": usage_percent,
                "predicted_exceed_day": predicted_day,
                "message": msg,
            }

        return None

    @staticmethod
    def notify_for_budget(db: Session, user_id: int, budget: Budget) -> None:
        today = AnalyticsService._now_vn().date()
        _, _, total_days = AnalyticsService._month_bounds(today)
        elapsed_days = max(1, today.day)

        category = db.query(Category).filter(Category.id == budget.category_id).first()
        cat_name = category.name if category else f"Danh mục #{budget.category_id}"

        alert = AnalyticsService.evaluate_single_budget(
            budget=budget,
            category_name=cat_name,
            today=today,
            elapsed_days=elapsed_days,
            total_days=total_days,
        )
        if alert:
            NotificationService.push_if_new_today(
                db=db,
                user_id=user_id,
                notif_type=alert["notif_type"],
                title=alert["title"],
                content=alert["message"],
            )

    @staticmethod
    def _build_expense_forecast(
        today: date,
        total_expense: int,
        elapsed_days: int,
        total_days: int,
        spent_by_cat: dict,
        history_expenses: list,
        cat_map: dict,
    ) -> dict:
        next_month_dt = AnalyticsService._next_month_date(today)
        next_period = f"{next_month_dt.month:02d}/{next_month_dt.year}"

        monthly_totals = defaultdict(int)
        monthly_cat_totals = defaultdict(lambda: defaultdict(int))

        for t in history_expenses:
            if not t.txn_date:
                continue
            ym = t.txn_date.strftime("%Y-%m")
            amt = int(t.amount or 0)
            monthly_totals[ym] += amt
            monthly_cat_totals[ym][t.category_id] += amt

        current_ym = today.strftime("%Y-%m")
        completed_months = [
            (ym, val) for ym, val in sorted(monthly_totals.items()) if ym != current_ym and val > 0
        ]

        projected_current_month = round((total_expense / max(1, elapsed_days)) * total_days)

        if completed_months:
            month_vals = [val for _, val in completed_months]
            avg_monthly = statistics.mean(month_vals)
            base_forecast = round(0.6 * avg_monthly + 0.4 * projected_current_month)
            margin_ratio = 0.15 if len(month_vals) >= 2 else 0.20
            confidence_level = "Cao" if len(month_vals) >= 2 else "Trung bình"
        else:
            base_forecast = projected_current_month
            margin_ratio = 0.25
            confidence_level = "Sơ bộ"

        low_bound = max(0, round(base_forecast * (1 - margin_ratio)))
        high_bound = max(low_bound, round(base_forecast * (1 + margin_ratio)))

        all_cat_ids = set(spent_by_cat.keys())
        for _, cat_dict in monthly_cat_totals.items():
            all_cat_ids.update(cat_dict.keys())

        raw_cat_estimates = []
        for cid in all_cat_ids:
            hist_vals = [monthly_cat_totals[ym].get(cid, 0) for ym, _ in completed_months]
            cur_cat_spent = int(spent_by_cat.get(cid, 0))
            cur_cat_proj = round((cur_cat_spent / max(1, elapsed_days)) * total_days)

            if hist_vals and sum(hist_vals) > 0:
                hist_avg = statistics.mean(hist_vals)
                est = round(0.65 * hist_avg + 0.35 * cur_cat_proj)
            else:
                est = cur_cat_proj

            if est > 0:
                raw_cat_estimates.append((cid, est))

        sum_raw = sum(v for _, v in raw_cat_estimates)
        by_category = []
        for cid, est in sorted(raw_cat_estimates, key=lambda x: x[1], reverse=True):
            scaled = round((est / sum_raw) * base_forecast) if sum_raw > 0 else est
            cat_low = max(0, round(scaled * (1 - margin_ratio)))
            cat_high = max(cat_low, round(scaled * (1 + margin_ratio)))
            share_pct = round((scaled / base_forecast) * 100, 1) if base_forecast > 0 else 0.0
            by_category.append({
                "category_id": cid,
                "category_name": cat_map.get(cid, f"Danh mục #{cid}"),
                "predicted_amount": scaled,
                "confidence_low": cat_low,
                "confidence_high": cat_high,
                "share_percent": share_pct,
            })

        return {
            "target_period": next_period,
            "predicted_total_expense": base_forecast,
            "confidence_low": low_bound,
            "confidence_high": high_bound,
            "margin_percent": round(margin_ratio * 100),
            "confidence_level": confidence_level,
            "by_category": by_category[:6],
        }

    @staticmethod
    def _build_50_30_20_suggestion(
        db: Session,
        user_id: int,
        total_income: int,
        total_expense: int,
        predicted_expense: int,
        spent_by_cat: dict,
        history_expenses: list,
        budgets: list,
        cat_map: dict,
    ) -> dict:
        user = db.query(User).filter(User.id == user_id).first()
        profile_income = int(getattr(user, "monthly_income", 0) or 0) if user else 0

        if total_income > 0:
            base_income = total_income
            income_source = "thu_nhap_thang"
        elif profile_income > 0:
            base_income = profile_income
            income_source = "luong_ho_so"
        else:
            base_income = max(total_expense, predicted_expense, 0)
            income_source = "uoc_luong_tu_chi_tieu"

        needs_target = round(base_income * 0.50)
        wants_target = round(base_income * 0.30)
        savings_target = round(base_income * 0.20)

        history_by_cat = defaultdict(int)
        for t in history_expenses:
            history_by_cat[t.category_id] += int(t.amount or 0)

        budget_map = {b.category_id: int(b.budget_amount or 0) for b in budgets}
        ml_cats = AnalyticsService._load_ml_category_names()

        # Ánh xạ tên danh mục từ ML CSV sang category_id trong DB nếu có
        name_to_cid = {str(name).strip().lower(): cid for cid, name in cat_map.items() if name}
        ml_cids = [name_to_cid[c.lower()] for c in ml_cats if c.lower() in name_to_cid]

        candidate_cids = (
            set(spent_by_cat.keys())
            | set(history_by_cat.keys())
            | set(budget_map.keys())
            | set(ml_cids)
        )

        # Phân bổ tổng ngân sách 50/30/20 theo trọng số lịch sử + chi tiêu + ngân sách của từng danh mục
        total_budget_pool = needs_target + wants_target + savings_target
        weights = {}
        for cid in candidate_cids:
            w = (
                int(history_by_cat.get(cid, 0))
                + int(spent_by_cat.get(cid, 0))
                + int(budget_map.get(cid, 0))
            )
            weights[cid] = max(1, w)

        total_w = sum(weights.values())
        category_suggestions = []
        for cid in candidate_cids:
            suggested_limit = (
                round((weights[cid] / total_w) * total_budget_pool)
                if total_w > 0 and total_budget_pool > 0
                else 0
            )
            current_spent = int(spent_by_cat.get(cid, 0))
            history_spent = int(history_by_cat.get(cid, 0))
            current_budget = int(budget_map.get(cid, 0))
            category_suggestions.append({
                "category_id": cid,
                "category_name": cat_map.get(cid, f"Danh mục #{cid}"),
                "current_budget": current_budget,
                "current_spent": current_spent,
                "history_spent": history_spent,
                "suggested_limit": suggested_limit,
            })

        category_suggestions.sort(key=lambda x: x["suggested_limit"], reverse=True)

        return {
            "base_income": base_income,
            "income_source": income_source,
            "allocations": {
                "needs_50": {
                    "label": "Thiết yếu 50%",
                    "suggested_amount": needs_target,
                },
                "wants_30": {
                    "label": "Linh hoạt 30%",
                    "suggested_amount": wants_target,
                },
                "savings_20": {
                    "label": "Tiết kiệm 20%",
                    "suggested_amount": savings_target,
                },
            },
            "category_suggestions": category_suggestions[:6],
        }

    @staticmethod
    def get_smart_analysis(db: Session, user_id: int, sync_notifications: bool = True) -> dict:
        now = AnalyticsService._now_vn()
        today = now.date()
        start_dt, end_dt, total_days = AnalyticsService._month_bounds(today)
        prev_start_dt, prev_end_dt, _ = AnalyticsService._prev_month_bounds(today)
        elapsed_days = max(1, today.day)

        categories = db.query(Category).all()
        cat_map = {c.id: c.name for c in categories}

        current_txns = (
            db.query(Transaction)
            .filter(
                Transaction.user_id == user_id,
                Transaction.delete_at.is_(None),
                Transaction.txn_date >= start_dt,
                Transaction.txn_date <= end_dt,
            )
            .order_by(Transaction.txn_date.desc())
            .all()
        )

        prev_txns = (
            db.query(Transaction)
            .filter(
                Transaction.user_id == user_id,
                Transaction.delete_at.is_(None),
                Transaction.txn_date >= prev_start_dt,
                Transaction.txn_date <= prev_end_dt,
            )
            .all()
        )

        current_expenses = [t for t in current_txns if t.type == "expense"]
        current_incomes = [t for t in current_txns if t.type == "income"]
        prev_expenses = [t for t in prev_txns if t.type == "expense"]

        total_expense = sum(int(t.amount or 0) for t in current_expenses)
        total_income = sum(int(t.amount or 0) for t in current_incomes)
        prev_total_expense = sum(int(t.amount or 0) for t in prev_expenses)

        # ---------------------------------------------------------
        # 1. FR45: CẢNH BÁO SỚM VƯỢT NGÂN SÁCH
        # ---------------------------------------------------------
        budgets = db.query(Budget).filter(Budget.user_id == user_id).all()
        early_warnings = []

        for b in budgets:
            cat_name = cat_map.get(b.category_id, f"Danh mục #{b.category_id}")
            alert = AnalyticsService.evaluate_single_budget(
                budget=b,
                category_name=cat_name,
                today=today,
                elapsed_days=elapsed_days,
                total_days=total_days,
            )
            if not alert:
                continue

            early_warnings.append({
                "budget_id": alert["budget_id"],
                "category_id": alert["category_id"],
                "category_name": alert["category_name"],
                "severity": alert["severity"],
                "spent_amount": alert["spent_amount"],
                "limit_amount": alert["limit_amount"],
                "projected_spent": alert["projected_spent"],
                "usage_percent": alert["usage_percent"],
                "predicted_exceed_day": alert["predicted_exceed_day"],
                "message": alert["message"],
            })

            if sync_notifications:
                NotificationService.push_if_new_today(
                    db=db,
                    user_id=user_id,
                    notif_type=alert["notif_type"],
                    title=alert["title"],
                    content=alert["message"],
                )

        # ---------------------------------------------------------
        # 2. FR46: PHÁT HIỆN CHI TIÊU BẤT THƯỜNG
        # ---------------------------------------------------------
        since_90d = now - timedelta(days=90)
        history_expenses = (
            db.query(Transaction)
            .filter(
                Transaction.user_id == user_id,
                Transaction.type == "expense",
                Transaction.delete_at.is_(None),
                Transaction.txn_date >= since_90d,
            )
            .all()
        )

        amounts_by_cat = defaultdict(list)
        for t in history_expenses:
            amounts_by_cat[t.category_id].append(int(t.amount or 0))

        anomalies = []
        for t in current_expenses:
            cat_amounts = amounts_by_cat.get(t.category_id, [])
            if len(cat_amounts) < 3:
                continue

            amt = int(t.amount or 0)
            mean_val = statistics.mean(cat_amounts)
            std_val = statistics.pstdev(cat_amounts)
            threshold = max(mean_val * 2.0, mean_val + 1.5 * std_val)

            if amt > threshold and amt >= 100000:
                ratio = round(amt / mean_val, 1) if mean_val > 0 else 0
                cat_name = cat_map.get(t.category_id, "Khác")
                display_label = (t.note or "").strip() or cat_name
                reason = (
                    f"Khoản chi {amt:,} đ cho '{display_label}' cao gấp {ratio} lần "
                    f"mức trung bình {round(mean_val):,} đ ở danh mục {cat_name}."
                )
                anomalies.append({
                    "transaction_id": t.id,
                    "category_id": t.category_id,
                    "category_name": cat_name,
                    "amount": amt,
                    "average_amount": round(mean_val),
                    "ratio": ratio,
                    "note": display_label,
                    "txn_date": t.txn_date,
                    "reason": reason,
                })
                if sync_notifications:
                    NotificationService.push_if_new_today(
                        db=db,
                        user_id=user_id,
                        notif_type="anomaly_expense",
                        title=f"Chi tiêu bất thường: {cat_name}",
                        content=reason,
                    )

        # ---------------------------------------------------------
        # 3. FR47: INSIGHTS TỰ ĐỘNG
        # ---------------------------------------------------------
        insights = []
        spent_by_cat = defaultdict(int)
        for t in current_expenses:
            spent_by_cat[t.category_id] += int(t.amount or 0)

        if spent_by_cat and total_expense > 0:
            top_cat_id, top_cat_spent = max(spent_by_cat.items(), key=lambda x: x[1])
            top_cat_name = cat_map.get(top_cat_id, "Khác")
            share = round((top_cat_spent / total_expense) * 100, 1)
            insights.append({
                "type": "top_category",
                "title": "Danh mục chiếm tỷ trọng cao nhất",
                "description": f"{top_cat_name} đang chiếm {share}% tổng chi tiêu tháng này {top_cat_spent:,} đ.",
            })

        if prev_total_expense > 0:
            diff = total_expense - prev_total_expense
            pct = round((abs(diff) / prev_total_expense) * 100, 1)
            trend_word = "tăng" if diff > 0 else "giảm"
            insights.append({
                "type": "month_comparison",
                "title": "Biến động chi tiêu so với tháng trước",
                "description": f"Tổng chi tháng này đang {trend_word} {pct}% {abs(diff):,} đ so với cả tháng trước {prev_total_expense:,} đ.",
            })
        elif total_expense > 0:
            insights.append({
                "type": "daily_average",
                "title": "Nhịp độ chi tiêu trung bình ngày",
                "description": f"Trung bình mỗi ngày trong tháng {today.month} bạn chi khoảng {round(total_expense / elapsed_days):,} đ.",
            })

        if total_income > 0:
            spend_ratio = round((total_expense / total_income) * 100, 1)
            status_text = (
                "đang ở mức an toàn"
                if spend_ratio <= 70
                else ("cần chú ý cân đối" if spend_ratio <= 90 else "đang sát hoặc vượt thu nhập tháng")
            )
            insights.append({
                "type": "income_ratio",
                "title": "Cân đối Thu - Chi trong kỳ",
                "description": f"Bạn đã chi {spend_ratio}% tổng thu nhập ghi nhận trong tháng {total_expense:,} đ / {total_income:,} đ — {status_text}.",
            })

        # ---------------------------------------------------------
        # 4. FR44: DỰ BÁO CHI TIÊU THÁNG TỚI & THEO DANH MỤC
        # ---------------------------------------------------------
        forecast = AnalyticsService._build_expense_forecast(
            today=today,
            total_expense=total_expense,
            elapsed_days=elapsed_days,
            total_days=total_days,
            spent_by_cat=spent_by_cat,
            history_expenses=history_expenses,
            cat_map=cat_map,
        )

        # ---------------------------------------------------------
        # 5. FR48: GỢI Ý NGÂN SÁCH 50/30/20
        # ---------------------------------------------------------
        budget_suggestion_50_30_20 = AnalyticsService._build_50_30_20_suggestion(
            db=db,
            user_id=user_id,
            total_income=total_income,
            total_expense=total_expense,
            predicted_expense=forecast["predicted_total_expense"],
            spent_by_cat=spent_by_cat,
            history_expenses=history_expenses,
            budgets=budgets,
            cat_map=cat_map,
        )

        if sync_notifications:
            db.commit()

        return {
            "period": {
                "month": today.month,
                "year": today.year,
                "elapsed_days": elapsed_days,
                "total_days": total_days,
            },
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
            "budget_suggestion_50_30_20": budget_suggestion_50_30_20,
        }

    @staticmethod
    def _resolve_date_range(
        from_date: Optional[date],
        to_date: Optional[date],
    ) -> tuple[date, date, datetime, datetime]:
        today = AnalyticsService._now_vn().date()
        if from_date is None and to_date is None:
            last_day = calendar.monthrange(today.year, today.month)[1]
            start_d = date(today.year, today.month, 1)
            end_d = date(today.year, today.month, last_day)
        elif from_date is not None and to_date is not None:
            start_d, end_d = (from_date, to_date) if from_date <= to_date else (to_date, from_date)
        elif from_date is not None:
            start_d, end_d = from_date, max(from_date, today)
        else:
            start_d, end_d = date(to_date.year, to_date.month, 1), to_date

        start_dt = datetime.combine(start_d, time(0, 0, 0, 0), tzinfo=VN_TZ)
        end_dt = datetime.combine(end_d, time(23, 59, 59, 999999), tzinfo=VN_TZ)
        return start_d, end_d, start_dt, end_dt

    @staticmethod
    def _fetch_transactions_in_range(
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

    @staticmethod
    def _summarize_cashflow_rows(rows: list[Transaction], cat_map: dict[int, str]) -> dict:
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
            ranked = []
            for cid, amt in sorted(bucket.items(), key=lambda x: x[1], reverse=True):
                ranked.append({
                    "category_id": cid,
                    "category_name": cat_map.get(cid, f"Danh mục #{cid}"),
                    "amount": amt,
                    "share_percent": round((amt / denom) * 100, 1) if denom > 0 else 0.0,
                })
            return ranked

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
        }

    @staticmethod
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
        start_d, end_d, start_dt, end_dt = AnalyticsService._resolve_date_range(from_date, to_date)
        cat_map = {c.id: c.name for c in db.query(Category).all()}
        rows = AnalyticsService._fetch_transactions_in_range(
            db, user_id, start_dt, end_dt, category_id=category_id, txn_type=txn_type, search_q=q,
        )
        summary = AnalyticsService._summarize_cashflow_rows(rows, cat_map)
        return {
            "period": {"from": start_d.isoformat(), "to": end_d.isoformat(), "days": (end_d - start_d).days + 1},
            "filters": {"category_id": category_id, "type": txn_type, "q": q},
            **summary,
        }

    @staticmethod
    def get_monthly_trend(db: Session, user_id: int, months: int = 6) -> dict:
        """Compute month-by-month income, expense, saving trend over the trailing N months."""
        months = max(2, min(int(months or 6), 24))
        today = AnalyticsService._now_vn().date()
        # Walk backward (months - 1) calendar months cleanly
        y, m = today.year, today.month
        month_keys: list[tuple[int, int]] = []
        for _ in range(months):
            month_keys.append((y, m))
            m -= 1
            if m == 0:
                y -= 1
                m = 12
        month_keys.reverse()

        first_y, first_m = month_keys[0]
        last_y, last_m = month_keys[-1]
        start_dt = datetime(first_y, first_m, 1, 0, 0, 0, tzinfo=VN_TZ)
        end_d = date(last_y, last_m, calendar.monthrange(last_y, last_m)[1])
        end_dt = datetime.combine(end_d, time(23, 59, 59, 999999), tzinfo=VN_TZ)

        rows = AnalyticsService._fetch_transactions_in_range(db, user_id, start_dt, end_dt)
        buckets = {f"{yr:04d}-{mo:02d}": {"income": 0, "expense": 0, "saving": 0, "count": 0} for yr, mo in month_keys}

        for t in rows:
            if not t.txn_date:
                continue
            dt_vn = t.txn_date.astimezone(VN_TZ) if t.txn_date.tzinfo else t.txn_date.replace(tzinfo=VN_TZ)
            ym = f"{dt_vn.year:04d}-{dt_vn.month:02d}"
            if ym not in buckets:
                continue
            buckets[ym]["count"] += 1
            if t.type in buckets[ym]:
                buckets[ym][t.type] += int(t.amount or 0)

        series = []
        prev_exp = None
        for ym in sorted(buckets.keys()):
            b = buckets[ym]
            exp = b["expense"]
            inc = b["income"]
            sav = b["saving"]
            change_pct = round(((exp - prev_exp) / prev_exp) * 100, 1) if prev_exp and prev_exp > 0 else None
            series.append({
                "month": ym,
                "income": inc,
                "expense": exp,
                "saving": sav,
                "net_flow": inc - exp - sav,
                "transaction_count": b["count"],
                "mom_expense_change_percent": change_pct,
            })
            prev_exp = exp

        non_zero_exp = [item for item in series if item["expense"] > 0]
        peak_exp = max(non_zero_exp, key=lambda x: x["expense"]) if non_zero_exp else None
        low_exp = min(non_zero_exp, key=lambda x: x["expense"]) if non_zero_exp else None
        return {
            "months": months,
            "period": {"from": f"{first_y:04d}-{first_m:02d}-01", "to": end_d.isoformat()},
            "series": series,
            "average_monthly_expense": round(sum(i["expense"] for i in series) / len(series)),
            "average_monthly_income": round(sum(i["income"] for i in series) / len(series)),
            "peak_expense_month": peak_exp,
            "lowest_expense_month": low_exp,
        }

    @staticmethod
    def get_spending_habits(
        db: Session,
        user_id: int,
        from_date: Optional[date] = None,
        to_date: Optional[date] = None,
    ) -> dict:
        """Analyze weekday vs weekend spend, largest single expenses, and recurring notes."""
        start_d, end_d, start_dt, end_dt = AnalyticsService._resolve_date_range(from_date, to_date)
        cat_map = {c.id: c.name for c in db.query(Category).all()}
        rows = AnalyticsService._fetch_transactions_in_range(db, user_id, start_dt, end_dt, txn_type="expense")

        weekday_total = weekday_count = weekend_total = weekend_count = 0
        days_seen = set()
        note_groups: dict[str, dict] = {}
        top_expenses = []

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
                key = raw_note.lower()
                grp = note_groups.setdefault(key, {"note": raw_note[:80], "count": 0, "total_amount": 0})
                grp["count"] += 1
                grp["total_amount"] += amt

            top_expenses.append({
                "id": t.id,
                "date": dt_vn.date().isoformat() if dt_vn else None,
                "amount": amt,
                "category_name": cat_map.get(t.category_id, f"Danh mục #{t.category_id}"),
                "note": raw_note[:100],
            })

        top_expenses.sort(key=lambda x: x["amount"], reverse=True)
        frequent_notes = sorted(
            note_groups.values(),
            key=lambda x: (x["count"], x["total_amount"]),
            reverse=True,
        )[:5]

        total_exp = weekday_total + weekend_total
        period_days = (end_d - start_d).days + 1
        return {
            "period": {"from": start_d.isoformat(), "to": end_d.isoformat(), "days": period_days},
            "total_expense": total_exp,
            "expense_count": len(rows),
            "active_spending_days": len(days_seen),
            "daily_average_over_period": round(total_exp / max(1, period_days)),
            "weekday_vs_weekend": {
                "weekday": {
                    "total": weekday_total,
                    "count": weekday_count,
                    "average_per_txn": round(weekday_total / weekday_count) if weekday_count else 0,
                },
                "weekend": {
                    "total": weekend_total,
                    "count": weekend_count,
                    "average_per_txn": round(weekend_total / weekend_count) if weekend_count else 0,
                },
            },
            "top_expenses": top_expenses[:5],
            "frequent_notes": frequent_notes,
        }

    @staticmethod
    def compare_periods(
        db: Session,
        user_id: int,
        base_from: date,
        base_to: date,
        compare_from: date,
        compare_to: date,
    ) -> dict:
        """Compare cashflow and per-category expense deltas between any two date ranges."""
        base_summary = AnalyticsService.get_cashflow_summary(db, user_id, base_from, base_to)
        cmp_summary = AnalyticsService.get_cashflow_summary(db, user_id, compare_from, compare_to)

        b_tot = base_summary["totals"]
        c_tot = cmp_summary["totals"]
        deltas = {}
        for metric in ("income", "expense", "saving", "net_flow"):
            bv = b_tot[metric]
            cv = c_tot[metric]
            diff = cv - bv
            pct = round((diff / bv) * 100, 1) if bv else None
            deltas[metric] = {"base": bv, "compare": cv, "diff": diff, "change_percent": pct}

        b_cats = {c["category_name"]: c["amount"] for c in base_summary["expense_by_category"]}
        c_cats = {c["category_name"]: c["amount"] for c in cmp_summary["expense_by_category"]}
        all_cats = sorted(set(b_cats.keys()) | set(c_cats.keys()))
        cat_changes = []
        for cname in all_cats:
            ba = b_cats.get(cname, 0)
            ca = c_cats.get(cname, 0)
            diff = ca - ba
            pct = round((diff / ba) * 100, 1) if ba > 0 else None
            cat_changes.append({
                "category_name": cname,
                "base_amount": ba,
                "compare_amount": ca,
                "diff": diff,
                "change_percent": pct,
            })
        cat_changes.sort(key=lambda x: abs(x["diff"]), reverse=True)

        return {
            "base": base_summary,
            "compare": cmp_summary,
            "deltas": deltas,
            "category_changes": cat_changes[:8],
        }