from datetime import datetime, timezone
from unittest.mock import Mock, patch
from zoneinfo import ZoneInfo

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy import JSON, Integer, MetaData, create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.ai.chat.service import (
    _build_advisory_metrics,
    _candidate_models,
    _gemini_base_url,
    _is_out_of_scope,
    _match_existing_goal,
    _parse_goal_amount,
    _parse_months,
    _period,
    _periods,
    financial_context,
    generate_answer,
)
from app.models.domain import Budget, Category, SavingGoal, Transaction, User, Wallet


def _make_memory_db() -> Session:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    metadata = MetaData()
    for model in (User, Wallet, Category, Budget, Transaction, SavingGoal):
        table = model.__table__.to_metadata(metadata)
        table.c.id.type = Integer()
        if model is Category:
            table.c.keywords.type = JSON()
    metadata.create_all(engine)
    return Session(engine, autoflush=False)


def test_period_month_rollover_and_explicit_month():
    now = datetime(2026, 1, 5, tzinfo=ZoneInfo("Asia/Bangkok"))
    assert _period("chi tháng trước", now)[0].date().isoformat() == "2025-12-01"
    assert _period("chi tháng 11/2024", now)[0].date().isoformat() == "2024-11-01"
    assert _period("chi tháng 3 năm 2025", now)[0].date().isoformat() == "2025-03-01"
    assert _period("tháng này", now)[1].date().isoformat() == "2026-02-01"
    assert [p[0].date().isoformat() for p in _periods("so sánh tháng 11/2025 và tháng 12/2025", now)] == [
        "2025-11-01",
        "2025-12-01",
    ]
    assert _periods("quý trước", now)[0][0].date().isoformat() == "2025-10-01"
    assert _periods("quý này", now)[0][0].date().isoformat() == "2026-01-01"
    assert _periods("quý 4/2025", now)[0][1].date().isoformat() == "2026-01-01"
    assert _periods("năm trước", now)[0][0].date().isoformat() == "2025-01-01"
    assert _periods("năm nay", now)[0][0].date().isoformat() == "2026-01-01"


def test_periods_deduplicates_and_caps_at_four():
    now = datetime(2026, 12, 2, tzinfo=ZoneInfo("Asia/Bangkok"))
    deduped = _periods("so sánh tháng 10/2026 và tháng 10/2026", now)
    assert len(deduped) == 1
    capped = _periods("so sánh tháng 1/2026, tháng 2/2026, tháng 3/2026, tháng 4/2026, tháng 5/2026", now)
    assert len(capped) == 4
    assert [p[0].month for p in capped] == [1, 2, 3, 4]


def test_parsers_goal_amount_months_and_matching():
    assert _parse_goal_amount("muốn mua laptop 25 triệu") == 25_000_000
    assert _parse_goal_amount("để dành 1,5 tr") == 1_500_000
    assert _parse_goal_amount("tiết kiệm 500k") == 500_000
    assert _parse_goal_amount("tiết kiệm 10.000.000 đ") == 10_000_000
    assert _parse_goal_amount("mua ly trà sữa 35") is None

    assert _parse_months("để dành trong 6 tháng") == 6
    assert _parse_months("sau 12 tháng mua xe") == 12
    assert _parse_months("trong 120 tháng") == 120
    assert _parse_months("trong 0 tháng") is None

    goals = [{"name": "Nâng cấp Laptop mới", "saved": 10_000_000}, {"name": "AB", "saved": 500_000}]
    assert _match_existing_goal("kế hoạch nâng cấp laptop mới 25 triệu", goals)["saved"] == 10_000_000
    assert _match_existing_goal("ab mục tiêu", goals) is None


def test_out_of_scope_filtering():
    assert _is_out_of_scope("Thời tiết Hà Nội hôm nay thế nào?") is True
    assert _is_out_of_scope("Viết code python sắp xếp mảng giúp tôi") is True
    assert _is_out_of_scope("Thủ đô của Pháp là gì?") is True
    assert _is_out_of_scope("cho tôi công thức pytagor") is True
    assert _is_out_of_scope("định lý pitago là gì") is True
    assert _is_out_of_scope("kể chuyện cười đi") is True
    assert _is_out_of_scope("Tháng này tôi chi bao nhiêu tiền?") is False
    assert _is_out_of_scope("tháng này tiêu hết nhiu") is False
    assert _is_out_of_scope("Tóm tắt lại ngắn gọn số vừa rồi") is False
    assert _is_out_of_scope("Tôi muốn mua laptop 25 triệu trong 6 tháng") is False
    assert _is_out_of_scope("SmartFin hỗ trợ những tính năng gì?") is False
    assert _is_out_of_scope("Chào bạn, bạn hỗ trợ được gì?") is False


def test_advisory_metrics_uses_only_matched_goal_saved_amount():
    now = datetime(2026, 12, 15, tzinfo=ZoneInfo("Asia/Bangkok"))
    start = datetime(2026, 12, 1, tzinfo=ZoneInfo("Asia/Bangkok"))
    goals = [
        {"name": "Mua Laptop", "target": 25_000_000, "saved": 10_000_000, "status": "active"},
        {"name": "Du lịch Nhật", "target": 40_000_000, "saved": 15_000_000, "status": "active"},
    ]
    advisory = _build_advisory_metrics(
        question="Tôi muốn mua laptop 25 triệu trong 5 tháng",
        summary={"period_totals": {"income": 20_000_000, "expense": 5_000_000}},
        monthly_income=20_000_000,
        available_balance=12_000_000,
        goals_list=goals,
        start=start,
        now=now,
    )
    plan = advisory["goal_plan"]
    assert plan["matched_existing_goal"] == "Mua Laptop"
    assert plan["saved_for_this_goal"] == 10_000_000
    assert plan["remaining_target_amount"] == 15_000_000
    assert plan["other_goals_locked_amount"] == 15_000_000
    assert plan["needed_per_month"] == 3_000_000


def test_financial_context_isolates_user_excludes_deleted_and_sums_all_rows():
    db = _make_memory_db()
    try:
        db.add_all([
            User(id=1, email="owner@example.com", password_hash="x", role="user", monthly_income=20_000_000),
            User(id=2, email="outsider@example.com", password_hash="x", role="user", monthly_income=99_000_000),
            Category(id=1, name="Ăn uống", type="expense"),
            Category(id=2, name="Lương", type="income"),
        ])
        db.flush()
        db.add_all([
            Wallet(id=1, user_id=1, name="Ví chính", balance=8_500_000, initial_balance=8_500_000, is_archived=False),
            Wallet(id=2, user_id=2, name="Ví người khác", balance=99_000_000, initial_balance=99_000_000, is_archived=False),
            Budget(id=1, user_id=1, category_id=1, budget_amount=4_000_000, current_amount=3_500_000),
            Budget(id=2, user_id=2, category_id=1, budget_amount=9_000_000, current_amount=1_000_000),
            SavingGoal(id=1, user_id=1, name="Quỹ dự phòng", target_amount=30_000_000, current_amount=12_000_000, period="thang", duration_value=12, status="active"),
            SavingGoal(id=2, user_id=2, name="Quỹ bí mật", target_amount=50_000_000, current_amount=50_000_000, period="thang", duration_value=12, status="active"),
        ])
        # 35 expense rows (100k each -> 3.5M total) so SQL sum exceeds recent_transactions_limit=30.
        for idx in range(35):
            db.add(Transaction(
                user_id=1, wallet_id=1, category_id=1, type="expense", amount=100_000,
                note=f"Bữa ăn {idx}", txn_date=datetime(2026, 12, 2, 10, idx % 60, tzinfo=timezone.utc),
            ))
        db.add(Transaction(
            user_id=1, wallet_id=1, category_id=2, type="income", amount=15_000_000,
            note="Lương tháng 12", txn_date=datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc),
        ))
        # Soft-deleted & outsider transactions must be excluded.
        db.add(Transaction(
            user_id=1, wallet_id=1, category_id=1, type="expense", amount=9_999_000,
            note="Đã xóa", txn_date=datetime(2026, 12, 2, 11, 0, tzinfo=timezone.utc),
            delete_at=datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc),
        ))
        db.add(Transaction(
            user_id=2, wallet_id=2, category_id=1, type="expense", amount=50_000_000,
            note="Chi của người khác", txn_date=datetime(2026, 12, 2, 11, 0, tzinfo=timezone.utc),
        ))
        db.commit()

        facts = financial_context(db, user_id=1, question="Tháng 12/2026 chi bao nhiêu?", now=datetime(2026, 12, 10, tzinfo=ZoneInfo("Asia/Bangkok")))
        assert facts["period_totals"]["expense"] == 3_500_000
        assert facts["period_totals"]["income"] == 15_000_000
        assert facts["available_balance"] == 8_500_000
        assert len(facts["wallets"]) == 1
        assert len(facts["budgets"]) == 1
        assert [g["name"] for g in facts["saving_goals"]] == ["Quỹ dự phòng"]
        assert len(facts["recent_transactions_in_period"]) == 30
        assert facts["recent_transactions_limit"] == 30
    finally:
        db.close()


def test_gemini_config_helpers_normalize_base_url_and_candidate_models():
    with patch("app.ai.chat.service.settings.GEMINI_BASE_URL", " https://proxy.example.com/v1beta/ "), \
         patch("app.ai.chat.service.settings.GEMINI_MODEL", " gemini-3.5-flash-lite "), \
         patch("app.ai.chat.service.settings.GEMINI_FALLBACK_MODEL", "gemini-3.1-flash-lite, gemini-3.5-flash-lite , gemini-flash-lite-latest"):
        assert _gemini_base_url() == "https://proxy.example.com/v1beta"
        assert _candidate_models() == [
            "gemini-3.5-flash-lite",
            "gemini-3.1-flash-lite",
            "gemini-flash-lite-latest",
        ]

    with patch("app.ai.chat.service.settings.GEMINI_MODEL", "custom-model"), \
         patch("app.ai.chat.service.settings.GEMINI_FALLBACK_MODEL", ""):
        assert _candidate_models() == ["custom-model"]


def test_gemini_primary_succeeds_first_and_strips_thought_parts():
    ok = Mock(status_code=200)
    ok.json.return_value = {
        "candidates": [{
            "content": {
                "parts": [
                    {"thought": True, "text": "Internal CoT reasoning should not leak"},
                    {"text": "Số dư ví hiện tại là 9.835.000 đ."},
                ]
            }
        }]
    }
    ok.raise_for_status.return_value = None

    with patch("app.ai.chat.service.settings.GEMINI_API_KEY", "test-key"), \
         patch("app.ai.chat.service.settings.GEMINI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/"), \
         patch("app.ai.chat.service.settings.GEMINI_MODEL", "gemini-3.5-flash-lite"), \
         patch("app.ai.chat.service.settings.GEMINI_FALLBACK_MODEL", "gemini-3.1-flash-lite,gemini-flash-lite-latest"), \
         patch("app.ai.chat.service.httpx.post", return_value=ok) as post:
        ans = generate_answer("Số dư?", {"available_balance": 9_835_000}, [])
    assert ans == "Số dư ví hiện tại là 9.835.000 đ."
    assert post.call_count == 1
    assert post.call_args.args[0] == "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent"
    assert "Internal CoT" not in ans


def test_gemini_falls_back_through_ordered_chain_on_429_503_timeout():
    r_429 = Mock(status_code=429)
    r_ok = Mock(status_code=200)
    r_ok.json.return_value = {"candidates": [{"content": {"parts": [{"text": "OK từ model cuối"}]}}]}
    r_ok.raise_for_status.return_value = None

    with patch("app.ai.chat.service.settings.GEMINI_API_KEY", "secret-token-xyz"), \
         patch("app.ai.chat.service.settings.GEMINI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta"), \
         patch("app.ai.chat.service.settings.GEMINI_MODEL", "gemini-3.5-flash-lite"), \
         patch("app.ai.chat.service.settings.GEMINI_FALLBACK_MODEL", "gemini-3.1-flash-lite,gemini-flash-lite-latest"), \
         patch(
             "app.ai.chat.service.httpx.post",
             side_effect=[r_429, httpx.ReadTimeout("timeout on 3.1"), r_ok],
         ) as post:
        ans = generate_answer("Số dư ví?", {"available_balance": 1_000_000}, [])

    assert ans == "OK từ model cuối"
    assert post.call_count == 3
    called_urls = [c.args[0] for c in post.call_args_list]
    assert called_urls == [
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent",
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.1-flash-lite:generateContent",
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-flash-lite-latest:generateContent",
    ]
    for c in post.call_args_list:
        assert "secret-token-xyz" not in str(c.kwargs["json"])


def test_gemini_auth_error_and_missing_key_fail_immediately():
    with patch("app.ai.chat.service.settings.GEMINI_API_KEY", "  "):
        with pytest.raises(HTTPException) as exc:
            generate_answer("Số dư?", {"available_balance": 1}, [])
        assert exc.value.status_code == 503

    r_401 = Mock(status_code=401)
    with patch("app.ai.chat.service.settings.GEMINI_API_KEY", "bad-key"), \
         patch("app.ai.chat.service.settings.GEMINI_MODEL", "gemini-3.5-flash-lite"), \
         patch("app.ai.chat.service.settings.GEMINI_FALLBACK_MODEL", "gemini-3.1-flash-lite,gemini-flash-lite-latest"), \
         patch("app.ai.chat.service.httpx.post", return_value=r_401) as post:
        with pytest.raises(HTTPException) as exc:
            generate_answer("Số dư?", {"available_balance": 1}, [])
        assert exc.value.status_code == 503
        assert post.call_count == 1


def test_all_models_429_uses_question_specific_fallback():
    rate_limited = Mock(status_code=429)
    facts = {
        "period": {"from": "2026-12-01", "to_exclusive": "2027-01-01"},
        "period_totals": {"income": 10_000_000, "expense": 2_000_000, "saving": 1_500_000},
        "available_balance": 8_000_000,
        "wallets": [{"name": "Ví chính", "balance": 8_000_000}],
        "budgets": [{"category": "Ăn uống", "limit": 3_000_000, "spent_all_time": 1_200_000}],
        "saving_goals": [{"name": "Mua xe", "target": 30_000_000, "saved": 6_000_000, "status": "active"}],
        "expense_by_category": [{"category": "Ăn uống", "amount": 2_000_000}],
        "comparison_periods": [],
        "advisory_metrics": {},
    }
    with patch("app.ai.chat.service.settings.GEMINI_API_KEY", "test-key"), \
         patch("app.ai.chat.service.settings.GEMINI_MODEL", "gemini-3.5-flash-lite"), \
         patch("app.ai.chat.service.settings.GEMINI_FALLBACK_MODEL", "gemini-3.1-flash-lite,gemini-flash-lite-latest"):
        with patch("app.ai.chat.service.httpx.post", side_effect=[rate_limited, rate_limited, rate_limited]):
            hi_reply = generate_answer("hi", facts, [])
        with patch("app.ai.chat.service.httpx.post", side_effect=[rate_limited, rate_limited, rate_limited]):
            bal_reply = generate_answer("Số dư ví còn bao nhiêu?", facts, [])
        with patch("app.ai.chat.service.httpx.post", side_effect=[rate_limited, rate_limited, rate_limited]):
            budget_reply = generate_answer("Ngân sách tháng này thế nào?", facts, [])
        with patch("app.ai.chat.service.httpx.post", side_effect=[rate_limited, rate_limited, rate_limited]):
            goal_reply = generate_answer("Mục tiêu tiết kiệm của tôi sao rồi?", facts, [])
        with patch("app.ai.chat.service.httpx.post", side_effect=[rate_limited, rate_limited, rate_limited]):
            period_reply = generate_answer("Tháng này tôi chi tiêu bao nhiêu?", facts, [])

    replies = {hi_reply, bal_reply, budget_reply, goal_reply, period_reply}
    assert len(replies) == 5
    assert "Chào bạn" in hi_reply
    assert "8,000,000 đ" in bal_reply
    assert "Ăn uống" in budget_reply
    assert "Mua xe" in goal_reply
    assert "2,000,000 đ" in period_reply
