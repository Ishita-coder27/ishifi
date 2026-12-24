from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from .config import DATABASE_URL, IS_DEV


class Base(DeclarativeBase):
    pass


if DATABASE_URL.startswith("sqlite"):
    engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
else:
    # Discard idle connections closed by the provider. Avoid session-scoped
    # prepared statements when using a transaction pooler.
    options = {"connect_timeout": 15, "prepare_threshold": None}
    if not IS_DEV:
        # The bundled libpq/OpenSSL build may have no default CA directory.
        import certifi
        options.update(sslmode="verify-full", sslrootcert=certifi.where())
    engine = create_engine(
        DATABASE_URL, connect_args=options, hide_parameters=True,
        pool_pre_ping=True, pool_recycle=240, pool_size=5, max_overflow=5,
    )
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
