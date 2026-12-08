"""Taken op de achtergrond (ntfy, pushrelay): starten zonder de request op te houden, en afwachten.

Een taak hoort bij de event loop waarop ze startte. :meth:`Background.drain` wacht enkel op de
taken van de lopende loop. Een taak van een andere loop die al dicht is (een ``asyncio.run`` in de
CLI, een TestClient) raakt nooit meer klaar: vroeger bleef ``drain`` daar eeuwig op hangen, aan
100 % CPU. Zo'n taak valt nu weg.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Coroutine
from typing import Any

log = logging.getLogger(__name__)


class Background:
    def __init__(self, name: str) -> None:
        self.name = name
        self.tasks: set[asyncio.Task[Any]] = set()

    def spawn(self, coro: Coroutine[Any, Any, Any]) -> asyncio.Task[Any] | None:
        """Start de coroutine op de lopende loop. Zonder loop gebeurt er niets: dan wordt ze
        gesloten, zodat Python niet klaagt over een coroutine die nooit liep."""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            coro.close()
            return None
        task = loop.create_task(coro)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        return task

    async def drain(self) -> None:
        """Wachten tot de taken van deze loop klaar zijn, ook die ze onderweg nog starten.

        Begrens het met ``asyncio.timeout``: de taken zelf lopen dan gewoon door.
        """
        loop = asyncio.get_running_loop()
        while True:
            mine: list[asyncio.Task[Any]] = []
            for task in list(self.tasks):
                owner = task.get_loop()
                if owner is loop:
                    mine.append(task)
                elif owner.is_closed():
                    self.tasks.discard(task)
            if not mine:
                return
            done, _ = await asyncio.wait(mine)
            for task in done:
                if not task.cancelled():
                    # Opgehaald: anders logt asyncio later "Task exception was never retrieved".
                    task.exception()
