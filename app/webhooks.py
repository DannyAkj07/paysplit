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
    db.commit()
    return {"received": True}