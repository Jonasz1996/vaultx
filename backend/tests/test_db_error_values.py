"""Backlog 232: een foutmelding van PostgreSQL met een waarde komt zonder die waarde in het journaal.

SQLAlchemy verbergt de parameters van de query al (backlog 219, test_db_errors_private.py), maar
PostgreSQL zet bij een conflict, een verwijzing die niet bestaat, een rij die een regel breekt of
invoer van het verkeerde type de waarde zelf in zijn melding. Die wordt ``***``; tabel, kolom en
regel blijven. Zie docs/wat-ziet-de-server.md#logs.
"""

from __future__ import annotations

import io
import logging

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.core import logging as vx_logging
from app.core.db import get_engine
from app.core.logging import _RedactDbValuesFilter, scrub_db_values

SECRET = "iemand.geheim@example.com"


def logged(exc: BaseException, logger_name: str = "app.test232") -> str:
    """Logt de fout zoals een taak of uvicorn het doet en geeft wat in het journaal komt."""
    out = io.StringIO()
    handler = logging.StreamHandler(out)
    handler.setFormatter(logging.Formatter("%(levelname)s %(name)s %(message)s"))
    handler.addFilter(_RedactDbValuesFilter())
    logger = logging.getLogger(logger_name)
    logger.addHandler(handler)
    logger.propagate = False
    try:
        logger.error("Exception in ASGI application", exc_info=exc)
        logger.warning("taak mislukt: %s", exc)
    finally:
        logger.removeHandler(handler)
        logger.propagate = True
    return out.getvalue()


async def db_error(*statements: tuple[str, dict]) -> DBAPIError:
    with pytest.raises(DBAPIError) as caught:
        async with get_engine().connect() as conn:
            for sql, params in statements:
                await conn.execute(text(sql), params)
    return caught.value


async def test_unique_conflict_hides_the_value():
    exc = await db_error(
        ("CREATE TEMP TABLE vx_t232 (email text NOT NULL)", {}),
        ("CREATE UNIQUE INDEX vx_t232_email ON vx_t232 (lower(email))", {}),
        ("INSERT INTO vx_t232 VALUES (:e)", {"e": SECRET}),
        ("INSERT INTO vx_t232 VALUES (:e)", {"e": SECRET.upper()}),
    )
    assert SECRET in str(exc).lower()  # PostgreSQL noemt de waarde echt
    out = logged(exc)
    assert SECRET not in out.lower()
    assert "Key (lower(email))=(***) already exists" in out
    assert 'unique constraint "vx_t232_email"' in out


async def test_missing_reference_hides_the_value():
    exc = await db_error(
        ("CREATE TEMP TABLE vx_p232 (id text PRIMARY KEY)", {}),
        ("CREATE TEMP TABLE vx_c232 (parent text REFERENCES vx_p232 (id))", {}),
        ("INSERT INTO vx_c232 VALUES (:e)", {"e": SECRET}),
    )
    out = logged(exc)
    assert SECRET not in out
    assert 'Key (parent)=(***) is not present in table "vx_p232"' in out


async def test_failing_row_hides_the_values():
    exc = await db_error(
        ("CREATE TEMP TABLE vx_r232 (email text, n int CHECK (n > 0))", {}),
        ("INSERT INTO vx_r232 VALUES (:e, -1)", {"e": SECRET}),
    )
    out = logged(exc)
    assert SECRET not in out
    assert "Failing row contains (***)" in out
    assert 'violates check constraint "vx_r232_n_check"' in out


async def test_wrong_type_hides_the_value():
    exc = await db_error(("SELECT CAST(:e AS uuid)", {"e": SECRET}))
    out = logged(exc, "uvicorn.error")
    assert SECRET not in out
    assert 'invalid input syntax for type uuid: "***"' in out


@pytest.mark.parametrize(
    ("message", "clean"),
    [
        # Een uitsluitingsregel noemt twee waarden.
        (
            "DETAIL:  Key (room, during)=(a, [1,2)) conflicts with existing key (room, during)=(a, [1,3)).",
            "DETAIL:  Key (room, during)=(***) conflicts with existing key (room, during)=(***).",
        ),
        # Haakjes en punten in de waarde zelf.
        (
            "DETAIL:  Key (url)=(https://a.example/(x).y) already exists.",
            "DETAIL:  Key (url)=(***) already exists.",
        ),
        (
            'invalid input value for enum link_status: "geheim"',
            'invalid input value for enum link_status: "***"',
        ),
        # Niets van een databasefout: blijft zoals het is.
        ("Monkey (bananen)=(3) gegeten", "Monkey (bananen)=(3) gegeten"),
        ("tabel vault_items: 3 rijen", "tabel vault_items: 3 rijen"),
    ],
)
def test_scrub_db_values(message: str, clean: str) -> None:
    assert scrub_db_values(message) == clean


def test_configure_logging_adds_the_filter():
    assert any(isinstance(f, _RedactDbValuesFilter) for f in vx_logging._stdout_handler().filters)
    vx_logging.configure_logging("INFO")
    assert any(isinstance(f, _RedactDbValuesFilter) for f in logging.getLogger("uvicorn.error").filters)
