"""Backlog 219: een databasefout zet de waarden van de query niet in het journaal.

Een onverwachte fout komt met traceback in `journalctl -u cf-vaultx`. SQLAlchemy zet daar standaard
de parameters van de query bij: e-mailadressen, adressen en tekst van links, IP-adressen. Enkel met
VAULTX_DATABASE_ECHO (debuggen) blijven ze zichtbaar. Zie docs/wat-ziet-de-server.md#logs.
"""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.core.config import get_settings
from app.core.db import get_engine


async def test_database_error_hides_values():
    assert not get_settings().database_echo
    secret = "iemand@example.com"
    with pytest.raises(DBAPIError) as caught:
        async with get_engine().connect() as conn:
            # Deling door nul: de fout zelf noemt de waarde niet, enkel SQLAlchemy zou ze bijzetten.
            await conn.execute(text("SELECT 1 / 0 WHERE CAST(:who AS text) IS NOT NULL"), {"who": secret})
    message = str(caught.value)
    assert "division by zero" in message
    assert secret not in message
    assert "parameters hidden" in message  # "[SQL parameters hidden due to hide_parameters=True]"
