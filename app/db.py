import uuid

from sqlalchemy import String, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

from .config import settings

engine = create_engine(
    f"sqlite:///{settings.data_dir / 'baby.db'}",
    connect_args={"check_same_thread": False},
)


@event.listens_for(engine, "connect")
def _sqlite_pragmas(dbapi_conn, _record):
    cur = dbapi_conn.cursor()
    cur.execute("PRAGMA journal_mode=WAL")
    cur.execute("PRAGMA foreign_keys=ON")
    cur.close()


SessionLocal = sessionmaker(engine, expire_on_commit=False)


def new_uid() -> str:
    return uuid.uuid4().hex


class Base(DeclarativeBase):
    # Every record has a permanent unique id: backups are restored by it, so nothing that already exists is overwritten
    uid: Mapped[str] = mapped_column(String(32), default=new_uid, index=True, unique=True)


def init_db() -> None:
    from . import models  # noqa: F401  (register tables)

    Base.metadata.create_all(engine)
    _add_missing_columns()


def _add_missing_columns() -> None:
    """Tiny auto-migration: add columns that exist in the models but not yet in the database."""
    from sqlalchemy import inspect, text

    insp = inspect(engine)
    with engine.begin() as conn:
        for table in Base.metadata.sorted_tables:
            existing = {c["name"] for c in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name in existing:
                    continue
                coltype = col.type.compile(dialect=engine.dialect)
                default = col.default.arg if col.default is not None and not callable(col.default.arg) else None
                if isinstance(default, bool):
                    default = int(default)
                ddl = f'ALTER TABLE "{table.name}" ADD COLUMN "{col.name}" {coltype}'
                if default is not None:
                    ddl += " DEFAULT " + (f"'{default}'" if isinstance(default, str) else str(default))
                conn.execute(text(ddl))
        # Existing records get their unique id once (and any row inserted without one)
        for table in Base.metadata.sorted_tables:
            if "uid" in table.columns:
                conn.execute(text(f'UPDATE "{table.name}" SET uid = lower(hex(randomblob(16))) WHERE coalesce(uid, :e) = :e'),
                             {"e": ""})
                conn.execute(text(f'CREATE UNIQUE INDEX IF NOT EXISTS "ix_{table.name}_uid" ON "{table.name}" (uid)'))
