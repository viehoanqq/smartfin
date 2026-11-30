"""Saving notifications: private SQLite only, no application DB or migrations."""
import os
import sys
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Integer, JSON, MetaData, create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from main import app
from app.core.deps import get_current_user
from app.db import session as db_module
from app.models import User, Wallet, Category, Budget, Transaction, SavingGoal, GoalContribution, Notification
from app.repositories import notification_repo
from app.services.saving_service import _add_months, _compute_deadline


@pytest.fixture
def ctx(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError('Application database is forbidden in saving tests')
    monkeypatch.setattr(db_module.engine, 'connect', forbidden)
    monkeypatch.setattr(db_module, 'SessionLocal', forbidden)
    engine = create_engine('sqlite+pysqlite:///:memory:', poolclass=StaticPool,
                           connect_args={'check_same_thread': False})
    assert engine.dialect.name == 'sqlite' and engine.url.database == ':memory:'
    metadata = MetaData()
    for model in (User, Wallet, Category, Budget, Transaction, SavingGoal, GoalContribution, Notification):
        table = model.__table__.to_metadata(metadata)
        table.c.id.type = Integer()
        if model is Category:
            table.c.keywords.type = JSON()
    metadata.create_all(engine)
    db = Session(engine, autoflush=False)
    db.add_all([User(id=1, email='saving@example.com', password_hash='unused', role='user'),
                User(id=2, email='other@example.com', password_hash='unused', role='user'),
                Category(id=1, name='Tiết kiệm')])
    db.flush()
    db.add(Wallet(id=1, user_id=1, name='Main', balance=30000000, initial_balance=30000000))
    db.commit()
    previous = app.dependency_overrides.copy()
    app.dependency_overrides[db_module.get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: db.get(User, 1)
    client = TestClient(app)  # No lifespan/model warmup; only API and private DB.
    try:
        yield SimpleNamespace(db=db, client=client, engine=engine)
    finally:
        client.close()
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)
        db.close()
        engine.dispose()


def create(ctx, **extra):
    return ctx.client.post('/api/v1/savings', json={'name': 'Mua laptop', 'target_amount': 25000000,
        'period': 'thang', 'duration_value': 6, **extra})


def notices(ctx):
    return ctx.db.scalars(select(Notification).order_by(Notification.id)).all()


def seed_goal(ctx, **extra):
    goal = SavingGoal(user_id=1, name='Mua laptop', target_amount=25000000, current_amount=0,
                      status='active', period='thang', duration_value=6,
                      created_at=datetime.now(timezone.utc))
    for key, value in extra.items():
        setattr(goal, key, value)
    ctx.db.add(goal)
    ctx.db.commit()
    return goal


def deposit(ctx, goal_id, amount):
    return ctx.client.post(f'/api/v1/savings/{goal_id}/deposit', json={'amount': amount})


def test_saving_create_notice(ctx):
    response = create(ctx)
    assert response.status_code == 201
    notice = notices(ctx)[0]
    assert notice.type == 'saving_created'
    assert notice.title == 'Tạo mục tiêu tiết kiệm thành công'
    assert notice.content == 'Bạn đã tạo mục tiêu "Mua laptop" với số tiền 25.000.000đ.'
    assert notice.user_id == 1 and notice.is_read is False
    assert ctx.db.get(Wallet, 1).balance == 30000000
    assert ctx.db.scalars(select(Transaction)).all() == []


def test_deposit_and_completion_are_distinct_and_once(ctx):
    goal = seed_goal(ctx)
    assert deposit(ctx, goal.id, 2000000).status_code == 200
    assert notices(ctx)[0].title == 'Đóng góp tiết kiệm thành công'
    assert notices(ctx)[0].content == 'Bạn đã đóng góp 2.000.000đ vào mục tiêu "Mua laptop".'
    assert deposit(ctx, goal.id, 23000000).status_code == 200
    rows = notices(ctx)
    assert [n.type for n in rows] == ['saving_contributed', 'saving_contributed', 'saving_completed']
    assert rows[-1].title == 'Chúc mừng! Bạn đã hoàn thành mục tiêu'
    assert rows[-1].content == 'Bạn đã hoàn thành mục tiêu "Mua laptop" với số tiền 25.000.000đ.'
    assert goal.current_amount == 25000000 and goal.status == 'completed'
    assert ctx.db.get(Wallet, 1).balance == 5000000
    for _ in range(3):
        assert ctx.client.get('/api/v1/savings').status_code == 200
        assert ctx.client.get(f'/api/v1/savings/{goal.id}').status_code == 200
    assert deposit(ctx, goal.id, 1).status_code == 400
    assert len(notices(ctx)) == 3
    assert len(ctx.db.scalars(select(GoalContribution)).all()) == 2


def test_cancel_refunds_once_and_keeps_contributions(ctx):
    goal = seed_goal(ctx)
    assert deposit(ctx, goal.id, 10000000).status_code == 200
    response = ctx.client.post(f'/api/v1/savings/{goal.id}/withdraw')
    assert response.status_code == 200
    assert response.json()['withdrawn_amount'] == 10000000
    assert notices(ctx)[-1].title == 'Đã hủy mục tiêu tiết kiệm'
    assert notices(ctx)[-1].content == 'Mục tiêu "Mua laptop" đã được hủy. Số tiền 10.000.000đ đã được hoàn trả vào ví của bạn.'
    assert goal.current_amount == 0 and goal.status == 'cancelled'
    assert ctx.db.get(Wallet, 1).balance == 30000000
    assert len(ctx.db.scalars(select(GoalContribution)).all()) == 1
    assert ctx.client.post(f'/api/v1/savings/{goal.id}/withdraw').status_code == 400
    assert len(notices(ctx)) == 2
    assert len(ctx.db.scalars(select(Transaction)).all()) == 2


def test_zero_cancel_has_no_refund_transaction(ctx):
    goal = seed_goal(ctx)
    assert ctx.client.post(f'/api/v1/savings/{goal.id}/withdraw').status_code == 200
    assert '0đ' in notices(ctx)[0].content
    assert ctx.db.get(Wallet, 1).balance == 30000000
    assert ctx.db.scalars(select(Transaction)).all() == []


def test_expiry_is_request_driven_once_and_extension_rearms(ctx):
    goal = seed_goal(ctx, created_at=datetime.now(timezone.utc) - timedelta(days=40), duration_value=1)
    assert notices(ctx) == []
    for _ in range(3):
        assert ctx.client.get('/api/v1/savings').status_code == 200
        assert ctx.client.get(f'/api/v1/savings/{goal.id}').status_code == 200
    assert goal.status == 'expired'
    assert [n.type for n in notices(ctx)] == ['saving_expired']
    assert notices(ctx)[0].content == 'Mục tiêu "Mua laptop" đã đến hạn. Hãy kiểm tra mục tiêu của bạn.'
    assert ctx.client.put(f'/api/v1/savings/{goal.id}', json={'duration_value': 2}).status_code == 200
    assert goal.status == 'active' and goal.duration_value == 3
    assert notices(ctx)[-1].type == 'saving_extended'
    assert ctx.client.get('/api/v1/savings').status_code == 200
    assert len(notices(ctx)) == 2
    goal.created_at = datetime.now(timezone.utc) - timedelta(days=200)
    ctx.db.commit()
    assert ctx.client.get('/api/v1/savings').status_code == 200
    assert [n.type for n in notices(ctx)].count('saving_expired') == 2


def test_expired_deposit_only_persists_expiry_not_success(ctx):
    goal = seed_goal(ctx, created_at=datetime.now(timezone.utc) - timedelta(days=200), duration_value=1)
    assert deposit(ctx, goal.id, 1000).status_code == 400
    assert [n.type for n in notices(ctx)] == ['saving_expired']
    assert goal.current_amount == 0
    assert ctx.db.scalars(select(Transaction)).all() == []
    assert ctx.db.get(Wallet, 1).balance == 30000000


def test_foreign_goal_cannot_generate_notification(ctx):
    goal = seed_goal(ctx, user_id=2)
    for response in [deposit(ctx, goal.id, 1000),
                     ctx.client.post(f'/api/v1/savings/{goal.id}/withdraw'),
                     ctx.client.put(f'/api/v1/savings/{goal.id}', json={'duration_value': 1}),
                     ctx.client.get(f'/api/v1/savings/{goal.id}')]:
        assert response.status_code == 404
    assert notices(ctx) == []
    response = create(ctx, user_id=2)
    assert response.status_code == 201 and response.json()['user_id'] == 1
    assert notices(ctx)[0].user_id == 1


@pytest.mark.parametrize('amount', [0, -1, 30000001])
def test_invalid_deposit_no_notice_or_writes(ctx, amount):
    goal = seed_goal(ctx)
    assert deposit(ctx, goal.id, amount).status_code == 400
    assert notices(ctx) == []
    assert goal.current_amount == 0
    assert ctx.db.get(Wallet, 1).balance == 30000000
    assert ctx.db.scalars(select(Transaction)).all() == []


@pytest.mark.parametrize('operation', ['create', 'deposit', 'completion', 'cancel', 'expiry', 'extend', 'bulk'])
def test_saving_notice_failure_rolls_back_business_and_notice(ctx, monkeypatch, operation):
    goal = seed_goal(ctx, current_amount=10000000)
    if operation == 'expiry':
        goal.created_at = datetime.now(timezone.utc) - timedelta(days=300)
        ctx.db.commit()
    before = (goal.current_amount, goal.status, goal.duration_value, ctx.db.get(Wallet, 1).balance)
    count_goals = len(ctx.db.scalars(select(SavingGoal)).all())
    original = notification_repo.add_saving_notice
    def fail(*args, **kwargs):
        original(*args, **kwargs)
        args[0].flush()
        if operation == 'completion' and args[2] != 'completed':
            return
        raise RuntimeError('Simulated saving notification failure')
    monkeypatch.setattr(notification_repo, 'add_saving_notice', fail)
    # Routes wrapping service errors return 500; other routes propagate to TestClient.
    def run():
        if operation == 'create': return create(ctx)
        if operation in ['deposit', 'completion']: return deposit(ctx, goal.id, 1000 if operation == 'deposit' else 15000000)
        if operation == 'cancel': return ctx.client.post(f'/api/v1/savings/{goal.id}/withdraw')
        if operation == 'expiry': return ctx.client.get('/api/v1/savings')
        if operation == 'extend': return ctx.client.put(f'/api/v1/savings/{goal.id}', json={'duration_value': 2})
        return ctx.client.post('/api/v1/transactions/bulk', json={'transactions': [
            {'wallet_id': 1, 'category_id': 1, 'type': 'saving', 'goal_id': goal.id, 'amount': 1000}]})
    try:
        assert run().status_code == 500
    except RuntimeError as exc:
        assert 'Simulated saving' in str(exc)
    ctx.db.expire_all()
    assert (goal.current_amount, goal.status, goal.duration_value, ctx.db.get(Wallet, 1).balance) == before
    assert len(ctx.db.scalars(select(SavingGoal)).all()) == count_goals
    assert ctx.db.scalars(select(Transaction)).all() == []
    assert ctx.db.scalars(select(GoalContribution)).all() == []
    assert notices(ctx) == []


def test_bulk_saving_uses_same_notifications(ctx):
    goal = seed_goal(ctx)
    response = ctx.client.post('/api/v1/transactions/bulk', json={'transactions': [
        {'wallet_id': 1, 'category_id': 1, 'type': 'saving', 'goal_id': goal.id, 'amount': amount}
        for amount in [2000000, 23000000]]})
    assert response.status_code == 201
    assert [n.type for n in notices(ctx)] == ['saving_contributed', 'saving_contributed', 'saving_completed']
    assert goal.current_amount == 25000000
    assert ctx.db.get(Wallet, 1).balance == 5000000


def test_stale_session_refreshes_goal_before_cancelling(ctx):
    goal = seed_goal(ctx)
    # Simulate another committed request while this session retains a cached active goal.
    with Session(ctx.engine) as other:
        saved = other.get(SavingGoal, goal.id)
        saved.status = 'cancelled'
        other.commit()
    assert goal.status == 'active'
    assert ctx.client.post(f'/api/v1/savings/{goal.id}/withdraw').status_code == 400
    assert goal.status == 'cancelled'
    assert notices(ctx) == []
    assert ctx.db.get(Wallet, 1).balance == 30000000


def test_deadline_calendar_months_and_years(ctx):
    jan = datetime(2024, 1, 31, tzinfo=timezone.utc)
    assert _add_months(jan, 1) == datetime(2024, 2, 29, tzinfo=timezone.utc)
    goal = seed_goal(ctx, created_at=jan, period='nam', duration_value=1)
    assert _compute_deadline(goal).replace(tzinfo=timezone.utc) == datetime(2025, 1, 31, tzinfo=timezone.utc)


def test_stale_session_does_not_repeat_completion(ctx):
    goal = seed_goal(ctx)
    # Another request has completed and notified this goal; this session is stale.
    with Session(ctx.engine) as other:
        saved = other.get(SavingGoal, goal.id)
        saved.status = 'completed'
        saved.current_amount = 25000000
        notification_repo.add_saving_notice(other, saved.user_id, 'completed', 'Done', 'Already notified')
        other.commit()
    assert goal.status == 'active'
    assert ctx.client.get(f'/api/v1/savings/{goal.id}').status_code == 200
    assert goal.status == 'completed'
    assert [n.type for n in notices(ctx)] == ['saving_completed']
    assert deposit(ctx, goal.id, 1000).status_code == 400
    assert len(notices(ctx)) == 1


def test_rejected_cancelled_extension_does_not_notify(ctx):
    goal = seed_goal(ctx, status='cancelled')
    assert ctx.client.put(f'/api/v1/savings/{goal.id}', json={'duration_value': 2}).status_code == 400
    assert notices(ctx) == []
    assert goal.duration_value == 6
