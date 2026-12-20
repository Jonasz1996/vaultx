"""Testknoppen ("Verbinding testen") wachten nooit eindeloos: na TEST_TIMEOUT seconden een
duidelijke fout, bv. "Geen verbinding met https://authentik.example.com (time-out na 10 s)"."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable
from typing import TypeVar

from app.core.errors import UpstreamError
from app.core.i18n import _

TEST_TIMEOUT = 10.0
T = TypeVar("T")


class TestTimeout(UpstreamError):
    code = "timeout"


def timeout_message(target: str, seconds: float = TEST_TIMEOUT) -> str:
    return _("No connection with {target} (timeout after {seconds} s)", target=target, seconds=f"{seconds:g}")


async def within(aw: Awaitable[T], target: str, seconds: float = TEST_TIMEOUT) -> T:
    """``aw`` afwachten, maar hoogstens ``seconds``; anders TestTimeout met het adres erin."""
    try:
        return await asyncio.wait_for(aw, seconds)
    except TimeoutError:
        raise TestTimeout(timeout_message(target, seconds)) from None
