"""Taken op de achtergrond (ntfy, pushrelay): drain hangt nooit op een taak van een andere loop."""

from __future__ import annotations

import asyncio
import gc
import warnings

import pytest

from app import main
from app.core.background import Background
from app.services import ntfy, push_relay


async def _forever() -> None:
    await asyncio.Event().wait()


async def test_a_task_of_a_closed_loop_never_blocks_drain() -> None:
    """Bugfix 8/12: zo'n taak raakt nooit klaar, en drain draaide er eeuwig rond aan 100 % CPU."""
    bg = Background("test")
    other = asyncio.new_event_loop()
    stale = other.create_task(_forever())
    stale._log_destroy_pending = False  # type: ignore[attr-defined]
    other.close()
    bg.tasks.add(stale)
    mine = bg.spawn(asyncio.sleep(0.01))

    async with asyncio.timeout(2):
        await bg.drain()
    assert mine is not None and mine.done()
    assert bg.tasks == set()
    stale.get_coro().close()


async def test_drain_waits_for_tasks_started_along_the_way() -> None:
    bg = Background("test")
    seen: list[str] = []

    async def second() -> None:
        await asyncio.sleep(0.01)
        seen.append("tweede")

    async def first() -> None:
        await asyncio.sleep(0.01)
        bg.spawn(second())
        seen.append("eerste")

    bg.spawn(first())
    await bg.drain()
    assert seen == ["eerste", "tweede"] and not bg.tasks


async def test_a_failing_task_does_not_stop_drain_and_is_not_logged_as_lost() -> None:
    bg = Background("test")

    async def boom() -> None:
        raise RuntimeError("stuk")

    loop = asyncio.get_running_loop()
    reported: list[dict] = []
    previous = loop.get_exception_handler()
    loop.set_exception_handler(lambda _loop, context: reported.append(context))
    try:
        bg.spawn(boom())
        bg.spawn(asyncio.sleep(0.01))
        await bg.drain()
        gc.collect()
        await asyncio.sleep(0)
    finally:
        loop.set_exception_handler(previous)
    assert not bg.tasks
    assert not [c for c in reported if "never retrieved" in str(c.get("message"))]


def test_without_a_loop_nothing_starts_and_nothing_is_left_dangling() -> None:
    bg = Background("test")
    with warnings.catch_warnings():
        warnings.simplefilter("error", RuntimeWarning)
        assert bg.spawn(_forever()) is None
        gc.collect()
    assert not bg.tasks


async def test_shutdown_gives_notifications_a_bounded_time(monkeypatch, caplog) -> None:
    """Afsluiten wacht op ntfy en de pushrelay, maar hoogstens DRAIN_SECONDS."""
    monkeypatch.setattr(main, "DRAIN_SECONDS", 0.05)
    task = push_relay._background.spawn(_forever())
    assert task is not None
    try:
        async with asyncio.timeout(2):
            await main._drain_background()
        assert "not all notifications" in caplog.text
        assert not task.done()
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    await ntfy.drain()
    await push_relay.drain()
