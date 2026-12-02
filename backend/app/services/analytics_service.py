import calendar
from collections import defaultdict
import csv
from datetime import date, datetime, timedelta, timezone
import math
from pathlib import Path
import statistics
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