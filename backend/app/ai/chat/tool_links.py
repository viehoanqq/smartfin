"""Build verified UI deep-links and follow-up prompt suggestions from tool traces."""
from typing import Any
from urllib.parse import urlencode


def _fmt_vnd_dot(amount: Any) -> str:
    try:
        return f"{round(float(amount)):,} đ".replace(",", ".")
    except (TypeError, ValueError):
        return str(amount)


def _short_date(raw: Any) -> str:
    if not raw:
        return ""
    parts = str(raw)[:10].split("-")
    return f"{parts[2]}/{parts[1]}" if len(parts) == 3 else str(raw)[:10]


def _txns_href(args: dict | None) -> str:
    params = {
        k: v for k, v in {
            "from": (args or {}).get("from_date"),
            "to": (args or {}).get("to_date"),
            "q": (args or {}).get("keyword"),
        }.items() if v
    }
    return f"/transactions?{urlencode(params)}" if params else "/transactions"


def _txn_link_tuple(item: dict, default_cat: str = "Giao dịch") -> tuple[str, str, str, str] | None:
    txn_id = item.get("id") or item.get("transaction_id")
    if not txn_id:
        return None
    note_part = f" · {item['note'][:24]}" if item.get("note") else ""
    date_part = _short_date(item.get("date"))
    return (
        "transaction",
        f"{item.get('category_name', default_cat)} · {_fmt_vnd_dot(item.get('amount', 0))}",
        f"/transactions?txn_id={txn_id}",
        f"{date_part}{note_part}".strip(" ·"),
    )


def extract_reply_metadata(
    tool_trace: list[tuple[str, dict, dict]],
    question: str = "",
) -> dict:
    """Build verified UI deep-links and contextual follow-up suggestions from executed BE tools."""
    links: list[dict] = []
    seen_hrefs: set[str] = set()

    def _add(kind: str, label: str, href: str, meta: str = "") -> None:
        if not href or href in seen_hrefs or len(links) >= 6:
            return
        seen_hrefs.add(href)
        links.append({"kind": kind, "label": label, "href": href, "meta": meta})

    called: list[str] = []
    for name, args, result in tool_trace:
        called.append(name)
        if not isinstance(result, dict) or result.get("error"):
            continue

        if name == "search_transactions":
            for item in (result.get("items") or [])[:4]:
                entry = _txn_link_tuple(item)
                if entry:
                    _add(*entry)
            if int(result.get("total") or 0) > 0:
                _add("page", f"Xem tất cả ({result['total']} giao dịch)", _txns_href(args), "Trang Giao dịch")

        elif name == "get_spending_habits":
            for item in (result.get("top_expenses") or [])[:3]:
                entry = _txn_link_tuple(item, default_cat="Chi tiêu")
                if entry:
                    _add(*entry)

        elif name == "get_smart_analytics":
            for item in (result.get("anomalies") or [])[:2]:
                entry = _txn_link_tuple(item, default_cat="Bất thường")
                if entry:
                    _add("transaction", f"Bất thường · {entry[1]}", entry[2], entry[3])
            _add("page", "Mở Phân tích thông minh", "/analytics", "Cảnh báo, dự báo & 50/30/20")
            if result.get("early_warnings"):
                _add("page", "Kiểm tra Ngân sách", "/budget", f"{len(result['early_warnings'])} cảnh báo")

        elif name in {"get_monthly_trend", "compare_periods"}:
            _add("page", "Mở Phân tích thông minh", "/analytics", "Biểu đồ & so sánh")

        elif name == "get_cashflow_summary":
            q_lower_cf = (question or "").lower()
            spend_focus = any(k in q_lower_cf for k in ("chi", "tiêu")) and "thu" not in q_lower_cf
            candidates = result.get("top_transactions") or []
            if spend_focus:
                expense_only = [it for it in candidates if it.get("type") == "expense"]
                if expense_only:
                    candidates = expense_only
            for item in candidates[:3]:
                entry = _txn_link_tuple(item)
                if entry:
                    _add(*entry)
            if int((result.get("totals") or {}).get("transaction_count") or 0) > 0:
                _add("page", "Xem giao dịch trong kỳ", _txns_href(args), "Mở danh sách chi tiết")

        elif name == "get_budgets_status":
            _add("page", "Quản lý Ngân sách", "/budget", f"{result.get('count', 0)} hạn mức")

        elif name in {"get_saving_goals", "simulate_saving_plan"}:
            matched = result.get("matched_goal_detail")
            if matched and matched.get("id"):
                _add("saving", f"Mục tiêu: {matched['name']}", f"/savings/{matched['id']}", f"Đạt {matched.get('progress_percent', 0)}%")
            elif name == "simulate_saving_plan" and result.get("matched_goal_id"):
                _add("saving", f"Mục tiêu: {result.get('matched_existing_goal', 'Tiết kiệm')}", f"/savings/{result['matched_goal_id']}", "Xem chi tiết mục tiêu")
            elif name == "get_saving_goals":
                for g in (result.get("goals") or [])[:2]:
                    if g.get("id"):
                        _add("saving", f"Mục tiêu: {g['name']}", f"/savings/{g['id']}", f"Đạt {g.get('progress_percent', 0)}%")
            _add("page", "Trang Mục tiêu tiết kiệm", "/savings", "Quản lý & nạp tiền")

        elif name == "get_user_and_wallets":
            _add("page", "Xem Ví của tôi", "/wallets", "Số dư & ví")

    return {"links": links, "suggestions": []}
