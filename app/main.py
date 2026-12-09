from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import Base, engine, get_db
from app.models import User
from app.schemas import RegisterRequest, UserResponse
from app.security import hash_password
from app.auth import router as auth_router
from app.ledger import protect_ledger
from app.destinations import router as money_router
from app.salary import router as salary_router
from app.webhooks import router as webhook_router
from app.kyc import router as kyc_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(engine)
    with engine.begin() as conn:
        conn.execute(text(
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS kyc_status VARCHAR(20) DEFAULT 'not_started'"))
        conn.execute(
            text("ALTER TABLE users ADD COLUMN IF NOT EXISTS kyc_id_type VARCHAR(10)"))
        conn.execute(
            text("ALTER TABLE users ADD COLUMN IF NOT EXISTS kyc_id_masked VARCHAR(20)"))
        conn.execute(text(
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS is_admin BOOLEAN DEFAULT FALSE"))
    protect_ledger(engine)
    yield

app = FastAPI(title="PaySplit API", lifespan=lifespan)
app.include_router(auth_router)
app.include_router(money_router)
app.include_router(salary_router)
app.include_router(webhook_router)
app.include_router(kyc_router)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/health/db")
def health_db():
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))
    return {"database": "ok"}


@app.post("/auth/register", status_code=201, response_model=UserResponse)
def register(data: RegisterRequest, db: Session = Depends(get_db)):
    user = User(
        first_name=data.first_name,
        last_name=data.last_name,
        email=data.email.lower(),
        password_hash=hash_password(data.password),
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Email already registered")
    return user
