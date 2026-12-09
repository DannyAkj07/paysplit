from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.database import get_db
from app.models import Account, SalaryAccount, User
from app.payments import PaymentError, PaymentProvider
from app.monnify import MonnifyProvider
from app.schemas import SalaryAccountRequest, SalaryAccountResponse
from app.ledger import get_balance

router = APIRouter(tags=["salary account"])


def get_payments() -> PaymentProvider:
    return MonnifyProvider()


@router.post("/salary-account", response_model=SalaryAccountResponse)
def create_salary_account(
    data: SalaryAccountRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    payments: PaymentProvider = Depends(get_payments),
):
    db.execute(select(User.id).where(User.id == user.id).with_for_update())
    existing = db.scalar(
        select(SalaryAccount).where(SalaryAccount.user_id == user.id)
    )
    if existing:
        return existing
    try:
        result = payments.create_virtual_account(
            user.email, user.first_name, user.last_name, data.phone, data.bvn
        )
    except PaymentError as error:
        raise HTTPException(502, str(error))

    account = SalaryAccount(
        user_id=user.id,
        customer_ref=result.customer_ref,
        account_number=result.account_number,
        account_name=result.account_name,
        bank_name=result.bank_name,
    )
    db.add(account)
    db.add(Account(code=f"salary:{user.id}"))
    db.commit()
    return account

@router.get("/salary-account/balance")
def salary_balance(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    account = db.scalar(
        select(Account).where(Account.code == f"salary:{user.id}")
    )
    if account is None:
        raise HTTPException(404, "No salary account yet")
    return {"balance_kobo": get_balance(db, account.id)}