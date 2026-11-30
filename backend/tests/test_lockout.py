"""Uitsluitingsteller: atomair in SQL, ook bij gelijktijdige foute pogingen."""

from __future__ import annotations

import asyncio

from sqlalchemy import select

from app.core.db import get_sessionmaker
from app.models import User
from app.services.lockout import count_failure
from tests.test_password_login import create


async def _carol_id():
    async with get_sessionmaker()() as db:
        return (await db.execute(select(User.id).where(User.username == "carol"))).scalar_one()


async def _fail_once(uid, max_failed=100) -> bool:
    async with get_sessionmaker()() as db:
        user = await db.get(User, uid)
        await asyncio.sleep(0)  # iedereen leest eerst de oude waarde
        locked = await count_failure(db, user, max_failed=max_failed, lockout_minutes=15)
        user.display_name = user.display_name  # een andere wijziging mag de teller niet overschrijven
        await db.commit()
        return locked


async def test_concurrent_failures_all_count(admin):
    await create(admin)
    uid = await _carol_id()
    await asyncio.gather(*(_fail_once(uid) for _ in range(8)))
    async with get_sessionmaker()() as db:
        assert (await db.get(User, uid)).failed_logins == 8


async def test_locks_on_the_limit_and_resets_counter(admin):
    await create(admin)
    uid = await _carol_id()
    results = [await _fail_once(uid, max_failed=3) for _ in range(3)]
    assert results == [False, False, True]
    async with get_sessionmaker()() as db:
        user = await db.get(User, uid)
        assert user.failed_logins == 0 and user.locked_until is not None
