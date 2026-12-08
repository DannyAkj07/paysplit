from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session

from app.config import settings

url = settings.database_url.replace(
    "postgresql://", "postgresql+psycopg://", 1)
engine = create_engine(url, pool_pre_ping=True)

class Base(DeclarativeBase):
    pass

def get_db():
    with Session(engine) as session:
        yield session
