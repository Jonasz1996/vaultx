"""Database-engine en sessiebeheer (SQLAlchemy 2, async, psycopg 3)."""

from collections.abc import AsyncIterator

from sqlalchemy import MetaData
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from app.core.config import get_settings

# Vaste naamgeving voor constraints zodat Alembic-migraties voorspelbaar blijven.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


_engine: AsyncEngine | None = None
_sessionmaker: async_sessionmaker[AsyncSession] | None = None


def get_engine() -> AsyncEngine:
    global _engine, _sessionmaker
    if _engine is None:
        settings = get_settings()
        _engine = create_async_engine(
            settings.database_url,
            pool_size=settings.database_pool_size,
            pool_pre_ping=True,
            echo=settings.database_echo,
            # Een databasefout komt met traceback in het journaal van de node. Zonder dit staan
            # daar ook de waarden van de query bij (e-mailadressen, adressen en tekst van links,
            # IP-adressen). Enkel met database_echo (debuggen) blijven ze zichtbaar.
            hide_parameters=not settings.database_echo,
        )
        _sessionmaker = async_sessionmaker(_engine, expire_on_commit=False)
    return _engine


def get_sessionmaker() -> async_sessionmaker[AsyncSession]:
    get_engine()
    assert _sessionmaker is not None
    return _sessionmaker


async def dispose_engine() -> None:
    global _engine, _sessionmaker
    if _engine is not None:
        await _engine.dispose()
    _engine = None
    _sessionmaker = None


async def get_db() -> AsyncIterator[AsyncSession]:
    """FastAPI-dependency: één databasesessie per request.

    Services bepalen zelf de transactiegrens en committen expliciet, samen met
    de bijhorende auditregel. Wat niet gecommit is, wordt bij afsluiten teruggedraaid.
    """
    async with get_sessionmaker()() as session:
        yield session
