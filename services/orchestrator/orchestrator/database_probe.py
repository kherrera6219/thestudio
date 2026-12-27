"""database_probe.py: asks the database, over and over, whether it still answers.

The question has its own connection and its own single thread. A busy pool is not mistaken
for a database that is away, a slow answer never holds up the event loop, and a question
that hangs is never joined by a second one.
"""

from __future__ import annotations

import asyncio
import logging
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any, Final

from . import storage_core
from .settings import Settings

LOGGER = logging.getLogger(__name__)

# Together with the 2 s between two checks, an outage shows within about 4 s.
PROBE_SECONDS: Final[float] = 2.0


class DatabaseProbe:
    """One long-lived connection to the address that the storage calls use."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._thread = ThreadPoolExecutor(max_workers=1, thread_name_prefix="db-probe")
        self._asked: Future[None] | None = None
        self._conn: Any = None
        # Connections in the pool may be dead: at the start, and after every loss.
        self._pool_in_doubt = True

    async def check(self) -> None:
        """Return when the database and the pool in front of it answer; raise otherwise."""
        if self._asked is not None and not self._asked.done():
            raise TimeoutError("the database still has not answered the last check")
        self._asked = self._thread.submit(self._ask)
        try:
            await asyncio.wait_for(asyncio.wrap_future(self._asked), timeout=PROBE_SECONDS)
        except TimeoutError as exc:
            raise TimeoutError("the database did not answer in time") from exc

    def close(self) -> None:
        self._thread.submit(self._drop)
        self._thread.shutdown(wait=False)

    def _drop(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def _ask(self) -> None:
        if self._conn is not None:
            try:
                storage_core.check_answers(self._conn)
            except Exception:
                # The server may have restarted between two checks, so ask once more on a new
                # connection. The pool's connections went the same way.
                self._drop()
                self._pool_in_doubt = True
        if self._conn is None:
            conn = storage_core.open_connection(self._settings.postgres_url)
            storage_core.check_answers(conn)
            self._conn = conn
        if self._pool_in_doubt:
            storage_core.renew_connection_pool(self._settings)
            self._pool_in_doubt = False
