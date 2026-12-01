from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.v1.routers.auth_api import get_current_user
from app.db.session import get_db
from app.models import Budget, Category, User
from app.services.budget_service import BudgetService

router = APIRouter(prefix="/budget", tags=["Budget"])


class BudgetCreateUpdate(BaseModel):
    category_id: int
    limit_amount: int  # Tương ứng với budget_amount (BigInteger)


@router.post("")
def upsert_budget(
    data: BudgetCreateUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if data.limit_amount <= 0:
        raise HTTPException(status_code=400, detail="Hạn mức ngân sách phải lớn hơn 0")

    category = db.query(Category).filter(Category.id == data.category_id).first()
    if not category:
        raise HTTPException(status_code=404, detail="Không tìm thấy danh mục")

    cat_type = getattr(category, "type", None)
    if cat_type and cat_type != "expense":
        raise HTTPException(
            status_code=400,
            detail="Chỉ có thể thiết lập ngân sách cho danh mục chi tiêu",
        )

    monthly_income = current_user.monthly_income or 0

    existing_budgets = (
        db.query(Budget)
        .filter(
            Budget.user_id == current_user.id,
            Budget.category_id != data.category_id,
        )
        .all()
    )

    total_other_budgets = sum(b.budget_amount for b in existing_budgets)
    projected_total_budget = total_other_budgets + data.limit_amount

    if monthly_income > 0 and projected_total_budget > monthly_income:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Tổng ngân sách dự kiến ({projected_total_budget:,} đ) "
                f"vượt quá thu nhập hàng tháng ({monthly_income:,} đ)!"
            ),
        )

    existing_budget = (
        db.query(Budget)
        .filter(
            Budget.user_id == current_user.id,
            Budget.category_id == data.category_id,
        )
        .first()
    )

    if existing_budget:
        existing_budget.budget_amount = data.limit_amount
        BudgetService.sync_budget_spent(db, existing_budget.id)
        db.commit()
        db.refresh(existing_budget)
        target_budget = existing_budget
    else:
        new_budget = Budget(
            user_id=current_user.id,
            category_id=data.category_id,
            budget_amount=data.limit_amount,
            current_amount=0,
        )
        db.add(new_budget)
        db.flush()
        BudgetService.sync_budget_spent(db, new_budget.id)
        db.commit()
        db.refresh(new_budget)
        target_budget = new_budget

    return {
        "message": "Lưu ngân sách thành công",
        "budget": {
            "id": target_budget.id,
            "category_id": target_budget.category_id,
            "limit_amount": target_budget.budget_amount,
            "spent_amount": int(target_budget.current_amount or 0),
        },
    }


@router.get("")
def get_user_budgets(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    budgets = (
        db.query(Budget)
        .filter(Budget.user_id == current_user.id)
        .order_by(Budget.id.desc())
        .all()
    )

    changed = False
    for b in budgets:
        old_spent = int(b.current_amount or 0)
        BudgetService.sync_budget_spent(db, b.id)
        if int(b.current_amount or 0) != old_spent:
            changed = True

    if changed:
        db.commit()

    return [
        {
            "id": b.id,
            "category_id": b.category_id,
            "limit_amount": b.budget_amount,
            "spent_amount": int(b.current_amount or 0),
            "period": "monthly",
        }
        for b in budgets
    ]