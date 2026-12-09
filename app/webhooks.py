import logging

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.database import get_db
from app.ledger import post_transaction
from app.models import Account, SalaryAccount
from app.monnify import MonnifyProvider
from app.payments import PaymentError

import uuid
from app.auth import get_current_user
from app.ledger import get_balance
from app.models import (
    Beneficiary, SplitExecution, SplitExecutionItem, SplitRule, User,
)
from app.split_engine import plan_split

router = APIRouter(tags=["webhooks"])
logger = logging.getLogger(__name__)


async def raw_body(request: Request):
    return await request.body()


@router.post("/webhooks/monnify")
def monnify_webhook(
    body: bytes = Depends(raw_body),
    monnify_signature: str = Header(""),
    db: Session = Depends(get_db),
):
    try:
        payin = MonnifyProvider().read_payin(body, monnify_signature)
    except PaymentError as error:
        raise HTTPException(400, str(error))
    if payin is None:
        return {"received": True}

    owner = db.scalar(select(SalaryAccount).where(
        SalaryAccount.customer_ref == payin.customer_ref
    ))
    if owner is None:
        logger.warning("Unknown pay-in: %s", payin.reference)
        return {"received": True}

    db.execute(
        insert(Account)
        .values(code="provider:monnify", allow_negative=True)
        .on_conflict_do_nothing(index_elements=["code"])
    )
    provider = db.scalar(
        select(Account).where(Account.code == "provider:monnify")
    )
    salary = db.scalar(
        select(Account).where(Account.code == f"salary:{owner.user_id}")
    )
    post_transaction(
        db, f"payin:{payin.reference}", "Salary received",
        [(provider.id, -payin.amount_kobo),
         (salary.id, payin.amount_kobo)],
    )
    user = db.get(User, owner.user_id)
    if user:
        execute_user_split(
            db=db,
            user=user,
            salary_kobo=payin.amount_kobo,
            execution_ref=f"exec:{payin.reference}",
            trigger="automatic",
        )
    db.commit()
    return {"received": True}


def execute_user_split(
    db: Session,
    user: User,
    salary_kobo: int,
    execution_ref: str,
    trigger: str,
) -> SplitExecution | None:
    existing_exec = db.scalar(
        select(SplitExecution).where(SplitExecution.reference == execution_ref)
    )
    if existing_exec:
        return existing_exec

    if user.kyc_status != "approved":
        logger.info("Skipping split for unverified user %s", user.id)
        return None

    rules = db.scalars(
        select(SplitRule).where(
            SplitRule.user_id == user.id,
            SplitRule.active.is_(True),
        )
    ).all()
    if not rules:
        return None

    salary_acct = db.scalar(
        select(Account).where(Account.code == f"salary:{user.id}")
    )
    if salary_acct is None:
        return None

    available_kobo = min(salary_kobo, get_balance(db, salary_acct.id))
    if available_kobo <= 0:
        return None

    allocations, _ = plan_split(available_kobo, rules)
    rule_map = {r.id: r for r in rules}
    provider = MonnifyProvider()

    db.execute(
        insert(Account)
        .values(code="provider:monnify", allow_negative=True)
        .on_conflict_do_nothing(index_elements=["code"])
    )
    provider_acct = db.scalar(
        select(Account).where(Account.code == "provider:monnify")
    )

    total_allocated = 0
    succeeded = 0
    failed_or_skipped = 0
    items_to_save = []

    for alloc in allocations:
        rule = rule_map[alloc.rule_id]
        dest_type = "wallet" if rule.wallet_id else "beneficiary"
        dest_id = rule.wallet_id or rule.beneficiary_id

        if alloc.status != "planned":
            failed_or_skipped += 1
            items_to_save.append(
                SplitExecutionItem(
                    rule_id=rule.id,
                    destination_type=dest_type,
                    destination_id=dest_id,
                    requested_kobo=alloc.requested_kobo,
                    allocated_kobo=0,
                    status=alloc.status,
                )
            )
            continue

        tx_ref = f"split:{execution_ref}:{rule.id}"
        if rule.wallet_id:
            wallet_acct = db.scalar(
                select(Account).where(Account.code ==
                                      f"wallet:{rule.wallet_id}")
            )
            post_transaction(
                db,
                tx_ref,
                f"Split allocation to wallet ({rule.name})",
                [
                    (salary_acct.id, -alloc.allocated_kobo),
                    (wallet_acct.id, alloc.allocated_kobo),
                ],
            )
            total_allocated += alloc.allocated_kobo
            succeeded += 1
            items_to_save.append(
                SplitExecutionItem(
                    rule_id=rule.id,
                    destination_type="wallet",
                    destination_id=rule.wallet_id,
                    requested_kobo=alloc.requested_kobo,
                    allocated_kobo=alloc.allocated_kobo,
                    status="completed",
                    transfer_reference=tx_ref,
                )
            )
        elif rule.beneficiary_id:
            beneficiary = db.get(Beneficiary, rule.beneficiary_id)
            payout_ref = f"payout:{execution_ref}:{rule.id}"
            provider.transfer(
                amount_kobo=alloc.allocated_kobo,
                reference=payout_ref,
                recipient_name=beneficiary.name,
                bank_code=beneficiary.bank_code,
                account_number=beneficiary.account_number,
                narration=f"PaySplit: {rule.name}",
            )
            post_transaction(
                db,
                tx_ref,
                f"Disbursement to {beneficiary.name} ({rule.name})",
                [
                    (salary_acct.id, -alloc.allocated_kobo),
                    (provider_acct.id, alloc.allocated_kobo),
                ],
            )
            total_allocated += alloc.allocated_kobo
            succeeded += 1
            items_to_save.append(
                SplitExecutionItem(
                    rule_id=rule.id,
                    destination_type="beneficiary",
                    destination_id=rule.beneficiary_id,
                    requested_kobo=alloc.requested_kobo,
                    allocated_kobo=alloc.allocated_kobo,
                    status="completed",
                    transfer_reference=payout_ref,
                )
            )

    if succeeded > 0 and failed_or_skipped == 0:
        overall_status = "successful"
    elif succeeded > 0:
        overall_status = "partially_completed"
    else:
        overall_status = "failed"

    execution = SplitExecution(
        user_id=user.id,
        reference=execution_ref,
        trigger=trigger,
        salary_kobo=available_kobo,
        allocated_kobo=total_allocated,
        remaining_kobo=available_kobo - total_allocated,
        status=overall_status,
    )
    db.add(execution)
    db.flush()
    for item in items_to_save:
        item.execution_id = execution.id
        db.add(item)

    return execution


@router.post("/splits/run-now")
def run_split_now(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if user.kyc_status != "approved":
        raise HTTPException(
            403, "Complete KYC verification before executing splits"
        )
    salary_acct = db.scalar(
        select(Account).where(Account.code == f"salary:{user.id}")
    )
    if salary_acct is None:
        raise HTTPException(404, "No salary account found")

    balance = get_balance(db, salary_acct.id)
    if balance <= 0:
        raise HTTPException(422, "No available salary balance to split")

    execution = execute_user_split(
        db=db,
        user=user,
        salary_kobo=balance,
        execution_ref=f"manual:{uuid.uuid4().hex}",
        trigger="manual",
    )
    if execution is None:
        raise HTTPException(422, "No active split rules found")

    db.commit()
    return {
        "execution_id": str(execution.id),
        "reference": execution.reference,
        "status": execution.status,
        "salary_kobo": execution.salary_kobo,
        "allocated_kobo": execution.allocated_kobo,
        "remaining_kobo": execution.remaining_kobo,
    }
