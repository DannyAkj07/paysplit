import uuid

import pytest
from sqlalchemy.orm import Session

from app.database import Base, engine
from app.ledger import LedgerError, get_balance, post_transaction
from app.models import Account


@pytest.fixture
def db():
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
        session.rollback()


def make_account(db, allow_negative=False):
    account = Account(
        code=f"test:{uuid.uuid4()}", allow_negative=allow_negative
    )
    db.add(account)
    db.flush()
    return account


def test_same_salary_counts_once(db):
    provider = make_account(db, True)
    salary = make_account(db)
    reference = f"test-{uuid.uuid4()}"
    lines = [(provider.id, -60_000_000), (salary.id, 60_000_000)]
    post_transaction(db, reference, "Salary", lines)
    post_transaction(db, reference, "Salary", lines)
    assert get_balance(db, salary.id) == 60_000_000


def test_cannot_overspend(db):
    salary = make_account(db)
    wallet = make_account(db)
    with pytest.raises(LedgerError):
        post_transaction(
            db, f"test-{uuid.uuid4()}", "Save",
            [(salary.id, -100), (wallet.id, 100)],
        )
