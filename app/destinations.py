import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.database import get_db
from app.ledger import get_balance
from app.models import Account, Beneficiary, SplitRule, User, Wallet
from app.schemas import (
    BeneficiaryRequest, BeneficiaryResponse, RuleRequest,
    RuleResponse, WalletRequest, WalletResponse,
)
from app.schemas import RuleUpdateRequest

router = APIRouter(tags=["money setup"])


def save(db, item, conflict_message):
    db.add(item)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, conflict_message)
    return item


def list_mine(db, model, user):
    query = select(model).where(model.user_id == user.id)
    return db.scalars(query.order_by(model.created_at)).all()


@router.post("/wallets", status_code=201, response_model=WalletResponse)
def create_wallet(data: WalletRequest,
                  user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    wallet = Wallet(id=uuid.uuid4(), user_id=user.id, **data.model_dump())
    db.add(Account(code=f"wallet:{wallet.id}"))
    return save(db, wallet, "You already have a wallet with that name")


@router.get("/wallets", response_model=list[WalletResponse])
def get_wallets(user: User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    wallets = list_mine(db, Wallet, user)
    result = []
    for wallet in wallets:
        acct = db.scalar(
            select(Account).where(Account.code == f"wallet:{wallet.id}")
        )
        balance = get_balance(db, acct.id) if acct else 0
        result.append(
            WalletResponse(
                id=wallet.id,
                name=wallet.name,
                category=wallet.category,
                target_kobo=wallet.target_kobo,
                balance_kobo=balance,
            )
        )
    return result


@router.post("/beneficiaries", status_code=201,
             response_model=BeneficiaryResponse)
def create_beneficiary(data: BeneficiaryRequest,
                       user: User = Depends(get_current_user),
                       db: Session = Depends(get_db)):
    item = Beneficiary(user_id=user.id, **data.model_dump())
    return save(db, item, "Beneficiary already saved")


@router.get("/beneficiaries", response_model=list[BeneficiaryResponse])
def get_beneficiaries(user: User = Depends(get_current_user),
                      db: Session = Depends(get_db)):
    return list_mine(db, Beneficiary, user)


@router.post("/rules", status_code=201, response_model=RuleResponse)
def create_rule(data: RuleRequest,
                user: User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    db.execute(select(User.id).where(User.id == user.id).with_for_update())

    for model, item_id in ((Wallet, data.wallet_id),
                           (Beneficiary, data.beneficiary_id)):
        if item_id:
            item = db.get(model, item_id)
            if item is None or item.user_id != user.id:
                raise HTTPException(404, "Destination not found")

    if data.method == "percentage":
        used = db.scalar(
            select(func.coalesce(func.sum(SplitRule.value), 0)).where(
                SplitRule.user_id == user.id,
                SplitRule.method == "percentage",
            )
        )
        if used + data.value > 10_000:
            raise HTTPException(422, "Percentages would exceed 100%")

    rule = SplitRule(user_id=user.id, **data.model_dump())
    return save(db, rule, "That destination already has a rule")


@router.get("/rules", response_model=list[RuleResponse])
def get_rules(user: User = Depends(get_current_user),
              db: Session = Depends(get_db)):
    return list_mine(db, SplitRule, user)


@router.patch("/rules/{rule_id}", response_model=RuleResponse)
def update_rule(
    rule_id: uuid.UUID,
    data: RuleUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rule = db.get(SplitRule, rule_id)
    if rule is None or rule.user_id != user.id:
        raise HTTPException(404, "Rule not found")

    updates = data.model_dump(exclude_unset=True)
    new_method = updates.get("method", rule.method)
    new_value = updates.get("value", rule.value)
    if new_method == "percentage" and new_value > 10_000:
        raise HTTPException(422, "Percentage cannot exceed 100%")

    for key, val in updates.items():
        setattr(rule, key, val)
    db.commit()
    db.refresh(rule)
    return rule


@router.delete("/rules/{rule_id}", status_code=204)
def delete_rule(
    rule_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rule = db.get(SplitRule, rule_id)
    if rule is None or rule.user_id != user.id:
        raise HTTPException(404, "Rule not found")
    db.delete(rule)
    db.commit()
