import json
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch

from fastapi import HTTPException
import pytest
from sqlalchemy import JSON, Integer, MetaData, create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.ai.chat.service import MAX_TOOL_ROUNDS, build_starter_suggestions, generate_answer
from app.ai.chat.tools import GEMINI_TOOLS, TOOL_HANDLERS, execute_tool, extract_reply_metadata
from app.models.domain import (
    Budget,
    Category,
    ChatMessage,
    ChatSession,
    GoalContribution,
    Notification,
    SavingGoal,
    Transaction,
    User,
    Wallet,
)
from app.schemas.chat import ChatRequest
from app.services.analytics_service import AnalyticsService, VN_TZ
from app.services.chat_service import ChatService
from app.services.transaction_service import TransactionService


def _make_full_memory_db() -> Session:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    metadata = MetaData()
    for model in (User, Wallet, Category, Budget, Transaction, SavingGoal, GoalContribution, Notification, ChatSession, ChatMessage):
        table = model.__table__.to_metadata(metadata)
        table.c.id.type = Integer()
        if model is Category:
            table.c.keywords.type = JSON()
        if model is ChatMessage:
            table.c.slots_json.type = JSON()
    metadata.create_all(engine)
    db = Session(engine, autoflush=False)

    now = AnalyticsService._now_vn()
    today = now.date()
    prev_last = today.replace(day=1) - timedelta(days=1)

    db.add_all([
        User(id=1, email="owner@example.com", password_hash="x", full_name="Minh Chủ", role="user", monthly_income=25_000_000),
        User(id=2, email="outsider@example.com", password_hash="x", full_name="Người Lạ", role="user", monthly_income=99_000_000),
        Category(id=1, name="Ăn uống", type="expense", is_hidden=False),
        Category(id=2, name="Mua sắm", type="expense", is_hidden=False),
        Category(id=3, name="Lương", type="income", is_hidden=True),
        Category(id=4, name="Tiết kiệm", type="saving", is_hidden=True),
    ])
    db.flush()

    db.add_all([
        Wallet(id=1, user_id=1, name="Ví chính", type="cash", balance=18_000_000, initial_balance=10_000_000, is_archived=False),
        Wallet(id=2, user_id=2, name="Ví bí mật", type="cash", balance=99_000_000, initial_balance=99_000_000, is_archived=False),
        Budget(id=1, user_id=1, category_id=1, budget_amount=2_000_000, current_amount=1_800_000),
        Budget(id=2, user_id=2, category_id=1, budget_amount=9_000_000, current_amount=100_000),
        SavingGoal(
            id=1, user_id=1, name="Mua Laptop", target_amount=25_000_000,
            current_amount=10_000_000, period="thang", duration_value=12, status="active",
        ),
        SavingGoal(
            id=2, user_id=1, name="Du lịch", target_amount=15_000_000,
            current_amount=5_000_000, period="thang", duration_value=6, status="active",
        ),
        SavingGoal(
            id=3, user_id=2, name="Mục tiêu người khác", target_amount=50_000_000,
            current_amount=40_000_000, period="thang", duration_value=12, status="active",
        ),
        Notification(id=1, user_id=1, type="budget_80", title="Cảnh báo 80%", content="Sắp vượt ăn uống", is_read=False),
        Notification(id=2, user_id=1, type="saving_created", title="Tạo mục tiêu", content="Đã tạo Mua Laptop", is_read=True),
        Notification(id=3, user_id=2, type="budget_100", title="Cảnh báo bí mật", content="Không được lộ", is_read=False),
    ])
    db.flush()

    # Use current month & previous month dates cleanly
    cur_d1 = datetime(today.year, today.month, 1, 9, 0, tzinfo=VN_TZ)
    cur_d2 = datetime(today.year, today.month, min(today.day, 2), 18, 30, tzinfo=VN_TZ)
    prev_d = datetime(prev_last.year, prev_last.month, min(prev_last.day, 10), 12, 0, tzinfo=VN_TZ)

    # Normal small food expenses + 1 big anomaly in Ăn uống so anomaly detection fires cleanly
    txns = [
        Transaction(id=1, user_id=1, wallet_id=1, category_id=3, type="income", amount=25_000_000, note="Lương tháng", txn_date=cur_d1),
        Transaction(id=2, user_id=1, wallet_id=1, category_id=1, type="expense", amount=50_000, note="Cà phê sáng", txn_date=cur_d1),
        Transaction(id=3, user_id=1, wallet_id=1, category_id=1, type="expense", amount=55_000, note="Cà phê sáng", txn_date=cur_d2),
        Transaction(id=4, user_id=1, wallet_id=1, category_id=1, type="expense", amount=60_000, note="Cơm trưa", txn_date=cur_d2),
        Transaction(id=5, user_id=1, wallet_id=1, category_id=1, type="expense", amount=1_500_000, note="Tiệc nhà hàng", txn_date=cur_d2),
        Transaction(id=6, user_id=1, wallet_id=1, category_id=2, type="expense", amount=400_000, note="Áo khoác", txn_date=prev_d),
        Transaction(id=7, user_id=1, wallet_id=1, category_id=4, type="saving", amount=2_000_000, note="Góp Laptop", txn_date=cur_d1),
        # Soft-deleted & outsider must never appear
        Transaction(
            id=8, user_id=1, wallet_id=1, category_id=2, type="expense", amount=9_999_000,
            note="Đã xóa", txn_date=cur_d1, delete_at=datetime.now(timezone.utc),
        ),
        Transaction(id=9, user_id=2, wallet_id=2, category_id=1, type="expense", amount=77_000_000, note="Chi của user 2", txn_date=cur_d1),
    ]
    db.add_all(txns)
    db.flush()
    db.add(GoalContribution(id=1, goal_id=1, transactions_id=7, amount=2_000_000))
    db.commit()
    return db


def test_new_analytics_service_methods_and_isolation():
    db = _make_full_memory_db()
    try:
        today = AnalyticsService._now_vn().date()
        prev_last = today.replace(day=1) - timedelta(days=1)

        summary = AnalyticsService.get_cashflow_summary(db, user_id=1, q="cà phê")
        assert summary["totals"]["expense"] == 105_000
        assert summary["totals"]["transaction_count"] == 2
        assert summary["expense_by_category"][0]["category_name"] == "Ăn uống"

        trend = AnalyticsService.get_monthly_trend(db, user_id=1, months=3)
        assert trend["months"] == 3
        assert len(trend["series"]) == 3
        assert trend["peak_expense_month"]["month"] == f"{today.year:04d}-{today.month:02d}"

        habits = AnalyticsService.get_spending_habits(db, user_id=1)
        assert habits["top_expenses"][0]["amount"] == 1_500_000
        assert habits["frequent_notes"][0]["note"] == "Cà phê sáng"
        assert habits["frequent_notes"][0]["count"] == 2

        cmp = AnalyticsService.compare_periods(
            db, user_id=1,
            base_from=prev_last.replace(day=1),
            base_to=prev_last,
            compare_from=today.replace(day=1),
            compare_to=today,
        )
        assert cmp["deltas"]["expense"]["base"] == 400_000
        assert cmp["deltas"]["expense"]["compare"] == 1_665_000
        assert cmp["deltas"]["expense"]["diff"] == 1_265_000
    finally:
        db.close()


def test_all_eleven_chatbot_tools_execute_safely_and_json_serialize():
    db = _make_full_memory_db()
    try:
        declared_names = {d["name"] for d in GEMINI_TOOLS[0]["functionDeclarations"]}
        assert declared_names == set(TOOL_HANDLERS.keys())
        assert len(declared_names) == 11

        today = AnalyticsService._now_vn().date()
        prev_last = today.replace(day=1) - timedelta(days=1)

        wallets = execute_tool(db, 1, "get_user_and_wallets", {})
        assert wallets["available_balance"] == 18_000_000
        assert wallets["full_name"] == "Minh Chủ"

        cashflow = execute_tool(db, 1, "get_cashflow_summary", {"category_name": "Ăn uống", "txn_type": "expense"})
        assert cashflow["totals"]["expense"] == 1_665_000

        bad_cat = execute_tool(db, 1, "get_cashflow_summary", {"category_name": "Không tồn tại"})
        assert "error" in bad_cat and bad_cat["available_categories"]

        compared = execute_tool(db, 1, "compare_periods", {
            "base_from": prev_last.replace(day=1).isoformat(),
            "base_to": prev_last.isoformat(),
            "compare_from": today.replace(day=1).isoformat(),
            "compare_to": today.isoformat(),
        })
        assert compared["deltas"]["expense"]["diff"] == 1_265_000

        trend = execute_tool(db, 1, "get_monthly_trend", {"months": 3})
        assert len(trend["series"]) == 3

        habits = execute_tool(db, 1, "get_spending_habits", {})
        assert habits["top_expenses"][0]["note"] == "Tiệc nhà hàng"

        txns = execute_tool(db, 1, "search_transactions", {"keyword": "Cà phê", "size": 10})
        assert txns["total"] == 2
        assert all("user 2" not in i["note"] for i in txns["items"])

        smart = execute_tool(db, 1, "get_smart_analytics", {})
        assert smart["anomalies"], "Expected big restaurant txn to trigger anomaly"
        # Ensure datetime inside anomaly.txn_date was converted cleanly for JSON serialization
        json.dumps(smart)

        budgets = execute_tool(db, 1, "get_budgets_status", {})
        assert budgets["count"] == 1
        assert budgets["budgets"][0]["category_name"] == "Ăn uống"

        goals = execute_tool(db, 1, "get_saving_goals", {"goal_name": "Laptop"})
        assert goals["count"] == 2
        assert goals["matched_goal_detail"]["name"] == "Mua Laptop"
        assert len(goals["matched_goal_detail"]["recent_contributions"]) == 1

        sim = execute_tool(db, 1, "simulate_saving_plan", {"target_amount": 25_000_000, "months": 5, "goal_name": "Laptop"})
        assert sim["saved_for_this_goal"] == 10_000_000
        assert sim["remaining_target_amount"] == 15_000_000
        assert sim["other_goals_locked_amount"] == 5_000_000
        assert sim["needed_per_month"] == 3_000_000

        notif = execute_tool(db, 1, "get_notifications_and_categories", {"unread_only": True})
        assert notif["unread_count"] == 1
        assert len(notif["notifications"]) == 1
        assert all(n["title"] != "Cảnh báo bí mật" for n in notif["notifications"])

        # Isolation & invalid input safety
        outsider_wallets = execute_tool(db, 2, "get_user_and_wallets", {})
        assert outsider_wallets["available_balance"] == 99_000_000
        assert "error" in execute_tool(db, 1, "unknown_tool", {})
        assert "error" in execute_tool(db, 1, "get_cashflow_summary", {"from_date": "not-a-date"})
    finally:
        db.close()


def test_generate_answer_function_calling_loop_preserves_signature_and_falls_back_cleanly():
    db = _make_full_memory_db()
    try:
        # Out-of-scope short-circuits before Gemini HTTP calls
        with patch("app.ai.chat.service.httpx.post") as post:
            out = generate_answer("Thời tiết hôm nay thế nào?", {}, [], db=db, user_id=1)
        assert "trợ lý tài chính cá nhân SmartFin" in out
        assert post.call_count == 0

        # Round 1 on primary model emits 2 parallel function calls + thoughtSignature -> Round 2 hits 429
        # Fallback model runs cleanly from fresh base_contents, executes tool -> returns final answer.
        r1_primary = Mock(status_code=200)
        r1_primary.json.return_value = {
            "candidates": [{
                "content": {
                    "role": "model",
                    "parts": [
                        {"functionCall": {"name": "get_user_and_wallets", "args": {}}, "thoughtSignature": "sig-p1"},
                    ],
                }
            }]
        }
        r1_primary.raise_for_status.return_value = None
        r2_primary_429 = Mock(status_code=429)

        r1_fallback = Mock(status_code=200)
        r1_fallback.json.return_value = {
            "candidates": [{
                "content": {
                    "role": "model",
                    "parts": [
                        {"functionCall": {"name": "get_user_and_wallets", "args": {}}, "thoughtSignature": "sig-f1"},
                        {"functionCall": {"name": "get_saving_goals", "args": {"goal_name": "Laptop"}}},
                    ],
                }
            }]
        }
        r1_fallback.raise_for_status.return_value = None

        r2_fallback_ok = Mock(status_code=200)
        r2_fallback_ok.json.return_value = {
            "candidates": [{
                "content": {
                    "role": "model",
                    "parts": [
                        {"thought": True, "text": "hidden thinking"},
                        {"text": "Số dư ví chính 18.000.000 đ, mục tiêu Mua Laptop đã góp 10.000.000 đ."},
                    ],
                }
            }]
        }
        r2_fallback_ok.raise_for_status.return_value = None

        with patch("app.ai.chat.service.settings.GEMINI_API_KEY", "test-key"), \
             patch("app.ai.chat.service.settings.GEMINI_MODEL", "gemini-3.5-flash-lite"), \
             patch("app.ai.chat.service.settings.GEMINI_FALLBACK_MODEL", "gemini-3.1-flash-lite"), \
             patch(
                 "app.ai.chat.service.httpx.post",
                 side_effect=[r1_primary, r2_primary_429, r1_fallback, r2_fallback_ok],
             ) as post:
            ans = generate_answer("Ví và mục tiêu Laptop tôi thế nào?", {}, [], db=db, user_id=1)

        assert ans == "Số dư ví chính 18.000.000 đ, mục tiêu Mua Laptop đã góp 10.000.000 đ."
        assert "hidden thinking" not in ans
        assert post.call_count == 4

        # Inspect final call to fallback model: preserved sig-f1 and returned 2 functionResponse parts
        final_contents = post.call_args_list[3].kwargs["json"]["contents"]
        assert final_contents[1]["parts"][0]["thoughtSignature"] == "sig-f1"
        tool_resp_parts = final_contents[2]["parts"]
        assert len(tool_resp_parts) == 2
        assert tool_resp_parts[0]["functionResponse"]["name"] == "get_user_and_wallets"
        assert tool_resp_parts[0]["functionResponse"]["response"]["available_balance"] == 18_000_000
        assert tool_resp_parts[1]["functionResponse"]["name"] == "get_saving_goals"
        assert tool_resp_parts[1]["functionResponse"]["response"]["matched_goal_detail"]["name"] == "Mua Laptop"

        # Max-round synthesis call omits tools cleanly when model keeps requesting tools
        loop_call = Mock(status_code=200)
        loop_call.json.return_value = {
            "candidates": [{"content": {"role": "model", "parts": [{"functionCall": {"name": "get_user_and_wallets", "args": {}}}]}}]
        }
        loop_call.raise_for_status.return_value = None
        synth_ok = Mock(status_code=200)
        synth_ok.json.return_value = {"candidates": [{"content": {"parts": [{"text": "Tổng hợp sau tối đa vòng."}]}}]}
        synth_ok.raise_for_status.return_value = None

        with patch("app.ai.chat.service.settings.GEMINI_API_KEY", "test-key"), \
             patch("app.ai.chat.service.settings.GEMINI_MODEL", "gemini-3.5-flash-lite"), \
             patch("app.ai.chat.service.settings.GEMINI_FALLBACK_MODEL", ""), \
             patch("app.ai.chat.service.httpx.post", side_effect=[loop_call] * MAX_TOOL_ROUNDS + [synth_ok]) as post2:
            ans2 = generate_answer("Xem ví?", {}, [], db=db, user_id=1)
        assert ans2 == "Tổng hợp sau tối đa vòng."
        assert "tools" in post2.call_args_list[0].kwargs["json"]
        assert "tools" not in post2.call_args_list[-1].kwargs["json"]

        # Starter suggestions, metadata deep-links, meta_out, and transaction detail isolation
        starters = build_starter_suggestions(db, user_id=1)
        assert 3 <= len(starters) <= 5
        assert any("cảnh báo" in s.lower() for s in starters)
        assert any("du lịch" in s.lower() or "mua laptop" in s.lower() for s in starters)

        cashflow = execute_tool(db, 1, "get_cashflow_summary", {})
        assert cashflow["top_transactions"]
        meta = extract_reply_metadata([("get_cashflow_summary", {}, cashflow)], "tháng này tiêu hết nhiu")
        assert any(lk["kind"] == "transaction" and lk["href"].startswith("/transactions?txn_id=") for lk in meta["links"])
        assert all("Thu nhập" not in lk["label"] for lk in meta["links"])
        assert meta["suggestions"] == []

        meta_out = {}
        with patch("app.ai.chat.service.settings.GEMINI_API_KEY", "test-key"), \
             patch("app.ai.chat.service.settings.GEMINI_MODEL", "gemini-3.5-flash-lite"), \
             patch("app.ai.chat.service.settings.GEMINI_FALLBACK_MODEL", ""), \
             patch("app.ai.chat.service.httpx.post", side_effect=[r1_fallback, r2_fallback_ok]):
            generate_answer("Ví và laptop?", {}, [], db=db, user_id=1, meta_out=meta_out)
        assert any(lk["href"].startswith("/savings/") for lk in meta_out["links"])
        assert any(lk["href"] == "/wallets" for lk in meta_out["links"])

        own_txn = TransactionService.get_transaction_detail(db, 1, 5)
        assert own_txn.amount == 1_500_000

        # Realtime search query matches note, category name, and numeric amount strictly scoped to user
        by_note = TransactionService.get_transactions_filtered(db, 1, q="Cà phê")
        assert by_note["total"] == 2
        by_cat = TransactionService.get_transactions_filtered(db, 1, q="Ăn uống")
        assert by_cat["total"] == 4
        by_amount = TransactionService.get_transactions_filtered(db, 1, q="1500000")
        assert by_amount["total"] == 1 and by_amount["items"][0].id == 5
    finally:
        db.close()


def test_chat_service_and_repo_layers_end_to_end():
    db = _make_full_memory_db()
    try:
        assert ChatService.get_suggestions(db, 1)["suggestions"]

        with pytest.raises(HTTPException) as blank_exc:
            ChatService.send_message(db, 1, ChatRequest(message="   "))
        assert blank_exc.value.status_code == 422

        def _fake_answer(question, facts, previous, *, db=None, user_id=None, meta_out=None):
            if meta_out is not None:
                meta_out.update({
                    "links": [{"kind": "transaction", "label": "Ăn uống · 1.500.000 đ", "href": "/transactions?txn_id=5", "meta": "Tiệc"}],
                    "suggestions": ["Kiểm tra ngân sách hiện tại"],
                })
            return f"Tổng chi: {facts['period_totals'].get('expense', 0)}"

        sent = ChatService.send_message(db, 1, ChatRequest(message="Tháng này chi bao nhiêu?"), answer_fn=_fake_answer)
        sid = sent["session_id"]
        assert sent["message"]["links"][0]["href"] == "/transactions?txn_id=5"
        assert sent["message"]["suggestions"] == ["Kiểm tra ngân sách hiện tại"]

        sessions = ChatService.list_sessions(db, 1)
        assert [s["id"] for s in sessions] == [sid]
        assert ChatService.list_sessions(db, 2) == []

        msgs = ChatService.list_messages(db, 1, sid)
        assert len(msgs) == 2
        assert msgs[1]["links"][0]["href"] == "/transactions?txn_id=5"
        assert msgs[1]["suggestions"] == ["Kiểm tra ngân sách hiện tại"]

        with pytest.raises(HTTPException) as forbidden_exc:
            ChatService.list_messages(db, 2, sid)
        assert forbidden_exc.value.status_code == 404

        with pytest.raises(HTTPException) as send_forbidden:
            ChatService.send_message(db, 2, ChatRequest(message="Xem trộm", session_id=sid), answer_fn=_fake_answer)
        assert send_forbidden.value.status_code == 404

        ChatService.delete_session(db, 1, sid)
        assert ChatService.list_sessions(db, 1) == []
    finally:
        db.close()
