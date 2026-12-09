from sqlalchemy import func, select, text

from app.models import Account, LedgerLine, LedgerTransaction


class LedgerError(Exception):
    pass


def get_balance(db, account_id):
    query = select(func.coalesce(func.sum(LedgerLine.amount_kobo), 0))
    return int(db.scalar(query.where(LedgerLine.account_id == account_id)))


def post_transaction(db, reference, description, lines):
    if len(lines) < 2:
        raise LedgerError("Need at least two lines")
    if any(type(amount) is not int or amount == 0 for _, amount in lines):
        raise LedgerError("Amounts must be whole, non-zero kobo")
    if sum(amount for _, amount in lines) != 0:
        raise LedgerError("Lines must add up to zero")

    ids = sorted({account_id for account_id, _ in lines})
    accounts = db.scalars(
        select(Account)
        .where(Account.id.in_(ids))
        .order_by(Account.id)
        .with_for_update()
    ).all()
    if len(accounts) != len(ids):
        raise LedgerError("Unknown account")

    existing = db.scalar(
        select(LedgerTransaction)
        .where(LedgerTransaction.reference == reference)
    )
    if existing:
        old = db.execute(
            select(LedgerLine.account_id, LedgerLine.amount_kobo)
            .where(LedgerLine.transaction_id == existing.id)
        ).all()
        if sorted(tuple(row) for row in old) != sorted(lines):
            raise LedgerError("Reference already used")
        return existing

    for account in accounts:
        change = sum(amount for i, amount in lines if i == account.id)
        new_balance = get_balance(db, account.id) + change
        if not account.allow_negative and new_balance < 0:
            raise LedgerError("Insufficient funds")

    transaction = LedgerTransaction(
        reference=reference, description=description
    )
    db.add(transaction)
    db.flush()
    for account_id, amount in lines:
        db.add(LedgerLine(
            transaction_id=transaction.id,
            account_id=account_id,
            amount_kobo=amount,
        ))
    db.flush()
    return transaction


PROTECT_SQL = [
    """
    CREATE OR REPLACE FUNCTION block_ledger_changes() RETURNS trigger AS $$
    BEGIN
        RAISE EXCEPTION 'Ledger records cannot be changed';
    END;
    $$ LANGUAGE plpgsql
    """,
    """
    CREATE OR REPLACE TRIGGER protect_lines
    BEFORE UPDATE OR DELETE ON ledger_lines
    FOR EACH ROW EXECUTE FUNCTION block_ledger_changes()
    """,
    """
    CREATE OR REPLACE TRIGGER protect_transactions
    BEFORE UPDATE OR DELETE ON ledger_transactions
    FOR EACH ROW EXECUTE FUNCTION block_ledger_changes()
    """,
]


def protect_ledger(engine):
    with engine.begin() as connection:
        for statement in PROTECT_SQL:
            connection.execute(text(statement))