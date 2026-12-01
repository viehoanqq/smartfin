from sqlalchemy import (
    Column, String, BigInteger, Integer, Boolean, ForeignKey, Date, DateTime, Text, Float,
    CheckConstraint, UniqueConstraint, Index, text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.sql import func
from pgvector.sqlalchemy import Vector
from app.db.base import Base
from sqlalchemy.orm import relationship

# Theo sơ đồ DB (db_1.jpg): 12 bảng.
# Tên cột thời gian giữ đúng sơ đồ: create_at / update_at / delete_at
# (notifications, chat_* dùng created_at).


# 1. Bảng users
class User(Base):
    __tablename__ = "users"
    id = Column(BigInteger, primary_key=True, index=True)
    email = Column(String(255), unique=True, nullable=False, index=True)
    password_hash = Column(String(255), nullable=False)
    full_name = Column(String(255))
    phone_number = Column(String(20), unique=True, nullable=True)
    date_of_birth = Column(Date, nullable=True)
    monthly_income = Column(BigInteger, default=0)
    role = Column(String(50), default="user")
    create_at = Column(DateTime(timezone=True), server_default=func.now())
    update_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    is_active = Column(Boolean, default=True)


# 2. Bảng wallets
class Wallet(Base):
    __tablename__ = "wallets"
    id = Column(BigInteger, primary_key=True, index=True)
    user_id = Column(BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True)  # 1 user - 1 wallet
    name = Column(String(50), nullable=False)
    type = Column(String(50))
    initial_balance = Column(BigInteger, default=0)
    balance = Column(BigInteger, default=0)
    is_archived = Column(Boolean, default=False)


# 3. Bảng categories
# Danh mục CỐ ĐỊNH, dùng chung cho mọi người dùng (không có user_id, không có parent_id).
# "Ai dùng danh mục nào" được ghi ở transactions.user_id và budgets.user_id.
class Category(Base):
    __tablename__ = "categories"
    id = Column(BigInteger, primary_key=True, index=True)
    name = Column(String(50), nullable=False)
    type = Column(String(50), nullable=False, default="expense", server_default=text("'expense'"))  # expense | income | saving
    keywords = Column(ARRAY(Text))
    is_hidden = Column(Boolean, default=False, nullable=False, server_default=text("false"))

    __table_args__ = (
        Index("uq_categories_name", text("lower(name)"), unique=True),
    )


# 4. Bảng budgets
# Mỗi người chỉ có 1 ngân sách cho mỗi danh mục (sơ đồ không có cột kỳ/tháng).
class Budget(Base):
    __tablename__ = "budgets"
    id = Column(BigInteger, primary_key=True, index=True)
    category_id = Column(BigInteger, ForeignKey("categories.id", ondelete="RESTRICT"), nullable=False)
    user_id = Column(BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    current_amount = Column(BigInteger, default=0)
    budget_amount = Column(BigInteger, nullable=False)
    alert_sent_level = Column(Integer)
    create_at = Column(DateTime(timezone=True), server_default=func.now())
    update_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        # Sơ đồ không có kỳ, nên mỗi người chỉ có 1 ngân sách cho mỗi danh mục
        UniqueConstraint("user_id", "category_id", name="uq_budgets_user_category"),
        CheckConstraint("budget_amount > 0", name="ck_budgets_amount_positive"),
    )


# 7. Bảng transactions
class Transaction(Base):
    __tablename__ = "transactions"
    __table_args__ = (
        Index("ix_transactions_user_category_date", "user_id", "category_id", "txn_date"),
    )
    id = Column(BigInteger, primary_key=True, index=True)
    user_id = Column(BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    wallet_id = Column(BigInteger, ForeignKey("wallets.id", ondelete="RESTRICT"), nullable=False)
    category_id = Column(BigInteger, ForeignKey("categories.id", ondelete="RESTRICT"), nullable=False)
    budget_id = Column(BigInteger, ForeignKey("budgets.id", ondelete="SET NULL"), nullable=True)
    # goal_contributions_id = Column(BigInteger, ForeignKey("goal_contributions.id", ondelete="SET NULL"), nullable=True)
    type = Column(String(50), nullable=False)  # income | expense | saving
    amount = Column(BigInteger, nullable=False)
    txn_date = Column(DateTime(timezone=True), server_default=func.now())
    note = Column(Text)
    source = Column(String(50))                  # manual | nlp | chat | import
    raw_text = Column(Text)
    ai_confidence = Column(Float)
    create_at = Column(DateTime(timezone=True), server_default=func.now())
    delete_at = Column(DateTime(timezone=True), nullable=True)


# 5. Bảng saving_goals
class SavingGoal(Base):
    __tablename__ = "saving_goals"
    id = Column(BigInteger, primary_key=True, index=True)
    user_id = Column(BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(50), nullable=False)
    target_amount = Column(BigInteger, nullable=False)
    current_amount = Column(BigInteger, default=0)       # số đã tiết kiệm (saving_repo cộng dồn khi nộp tiền)
    period = Column(String(50), nullable=False)          # thang | nam
    duration_value = Column(Integer, nullable=False)     # số tháng / số năm
    status = Column(String(50), default="active")
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    contributions = relationship("GoalContribution", back_populates="goal", cascade="all, delete-orphan")


# 6. Bảng goal_contributions
class GoalContribution(Base):
    __tablename__ = "goal_contributions"
    id = Column(BigInteger, primary_key=True, index=True)
    goal_id = Column(BigInteger, ForeignKey("saving_goals.id", ondelete="CASCADE"), nullable=False)
    transactions_id = Column(BigInteger, ForeignKey("transactions.id", ondelete="CASCADE"), nullable=False)
    amount = Column(BigInteger, nullable=False)
    contributed_at = Column(DateTime(timezone=True), server_default=func.now())

    goal = relationship("SavingGoal", back_populates="contributions")


# 8. Bảng nlp_feedback
class NLPFeedback(Base):
    __tablename__ = "nlp_feedback"
    id = Column(BigInteger, primary_key=True, index=True)
    user_id = Column(BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    transaction_id = Column(BigInteger, ForeignKey("transactions.id", ondelete="SET NULL"), nullable=True)
    raw_text = Column(Text, nullable=False)
    predicted_json = Column(JSONB)
    corrected_json = Column(JSONB)


# 9. Bảng notifications
class Notification(Base):
    __tablename__ = "notifications"
    id = Column(BigInteger, primary_key=True, index=True)
    user_id = Column(BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    type = Column(String(50))
    title = Column(String(255))
    content = Column(Text)
    is_read = Column(Boolean, default=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


# 10. Bảng chat_sessions
class ChatSession(Base):
    __tablename__ = "chat_sessions"
    id = Column(BigInteger, primary_key=True, index=True)
    user_id = Column(BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    title = Column(String(255))
    created_at = Column(DateTime(timezone=True), server_default=func.now())


# 11. Bảng chat_messages
class ChatMessage(Base):
    __tablename__ = "chat_messages"
    id = Column(BigInteger, primary_key=True, index=True)
    session_id = Column(BigInteger, ForeignKey("chat_sessions.id", ondelete="CASCADE"), nullable=False)
    role = Column(String(50))
    content = Column(Text, nullable=False)
    intent = Column(String(100))
    slots_json = Column(JSONB)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


# 12. Bảng category_examples (pgvector)
class CategoryExample(Base):
    __tablename__ = "category_examples"
    id = Column(BigInteger, primary_key=True, index=True)
    user_id = Column(BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=True)
    category_id = Column(BigInteger, ForeignKey("categories.id", ondelete="CASCADE"), nullable=False)
    text = Column(Text, nullable=False)
    embedding = Column(Vector(768))
    source = Column(String(50))