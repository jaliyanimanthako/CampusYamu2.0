"""The open line to each browser: GET /v1/site/live sends the site status (announcements, maintenance, paused
features) the moment it changes, so an announcement shows without a refresh.

One check for everyone: while at least one browser listens, the status is read from the database every CHECK_SECONDS
(the admin API is another process, so it can't tell us). The read also refreshes the cache of GET /v1/site. Waiting
lines cost no thread and no database call; a ping every PING_SECONDS keeps proxies from closing them.

The lines never end by themselves, and Uvicorn waits for open connections before it stops: `close()` ends them, called
from the stop signal (api/__main__.py). Everything here runs on the event loop, except `close_from_signal`."""

from __future__ import annotations

import asyncio
import json
import logging
import random
from typing import Any, AsyncIterator, Awaitable, Callable

from campusyamu.core import settings

CHECK_SECONDS = 3.0
PING_SECONDS = 20.0
MAX_LINES = 1000                      # more get 503 and rely on the page's own check every two minutes
log = logging.getLogger(__name__)


class LiveSite:
    def __init__(self, read: Callable[[], Awaitable[dict[str, Any] | None]], check: float = CHECK_SECONDS,
                 ping: float = PING_SECONDS, max_lines: int | None = None) -> None:
        self._read = read              # the current status, freshly read; None = it could not be read
        self.check, self.ping = check, ping
        self.max_lines = int(settings.get("api.live.max_lines", MAX_LINES)) if max_lines is None else max_lines
        self.lines = 0
        self.closing = False
        self._text: str | None = None
        self._changed = asyncio.Event()
        self._task: asyncio.Task | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

    def full(self) -> bool:
        return self.closing or self.lines >= self.max_lines

    def _wake(self) -> None:
        self._changed.set()
        self._changed = asyncio.Event()

    async def _watch(self) -> None:
        while self.lines and not self.closing:
            try:
                status = await self._read()
            except Exception as exc:
                log.warning("live site status not read: %s", exc)
                status = None
            if status is not None:                         # a failed read changes nothing: the last status stays
                text = json.dumps(status, ensure_ascii=False, sort_keys=True)
                if text != self._text:
                    self._text = text
                    self._wake()
            await asyncio.sleep(self.check)

    async def events(self) -> AsyncIterator[str]:
        """One browser's line: the status now, then again at every change."""

        self._loop = asyncio.get_running_loop()
        self.lines += 1
        try:
            if self._task is None or self._task.done():
                self._text = None                          # nobody listened for a while: read before sending
                self._task = asyncio.create_task(self._watch())
            # reconnect after a random wait, so a restart isn't followed by everyone at the same moment
            yield f"retry: {random.randint(2000, 10000)}\n\n"
            sent = None
            while not self.closing:
                changed = self._changed                    # taken before the text: no change can slip in between
                if self._text is not None and self._text != sent:
                    sent = self._text
                    yield f"event: site\ndata: {sent}\n\n"
                    continue
                try:
                    await asyncio.wait_for(changed.wait(), self.ping)
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
        finally:
            self.lines -= 1

    def close(self) -> None:
        self.closing = True
        self._wake()

    def close_from_signal(self) -> None:
        self.closing = True
        if self._loop is not None and not self._loop.is_closed():
            self._loop.call_soon_threadsafe(self.close)

    async def stop(self) -> None:
        self.close()
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)


__all__ = ["LiveSite"]
