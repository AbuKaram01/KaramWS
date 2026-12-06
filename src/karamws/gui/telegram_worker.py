# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Runs one archive of a channel on the Telegram thread and reports back on the GTK main loop."""

import asyncio
from collections.abc import Callable

from ..telegram import ArchiveEvent, Archiver, ArchiveResult, ArchiveSettings, ArchiveStats, Outcome
from ..telegram.client import new_client, state_dir
from ..telegram.credentials import Credentials
from ..telegram.problems import describe_error
from ..telegram.runner import AsyncThread
from ..telegram.state import StateStore
from .dispatch import run_on_main_thread


class ArchiveWorker:
    """One run. ``on_event`` gets every event and ``on_finished`` the result, both on the main thread."""

    def __init__(
        self,
        credentials: Credentials,
        settings: ArchiveSettings,
        on_event: Callable[[ArchiveEvent], None],
        on_finished: Callable[[ArchiveResult], None],
        client_factory: Callable[[Credentials], object] = new_client,
    ):
        self._credentials = credentials
        self._settings = settings
        self._on_event = on_event
        self._on_finished = on_finished
        self._client_factory = client_factory
        self._thread: AsyncThread | None = None
        self._stop = asyncio.Event()  # Python 3.10+ binds an Event to its loop only when it is first awaited
        self.cancelled = False

    def start(self) -> None:
        self._thread = AsyncThread()
        self._thread.submit(self._run()).add_done_callback(self._deliver)

    def _deliver(self, future) -> None:
        """Hand the result to the main thread, whatever way the run ended (it can have been cancelled)."""
        try:
            result = future.result()
        except BaseException:  # noqa: BLE001 - nothing may keep the window waiting for a result
            result = None
        run_on_main_thread(self._finish, result)

    def cancel(self) -> None:
        """Ask the run to stop: the downloads under way are cancelled and what was saved stays saved."""
        self.cancelled = True
        if self._thread is not None:
            self._thread.call_soon(self._stop.set)

    async def _run(self) -> ArchiveResult:
        client = self._client_factory(self._credentials)
        try:
            await client.connect()
            if not await client.is_user_authorized():
                return ArchiveResult(Outcome.FAILED, ArchiveStats(), "You are not signed in to Telegram.")
            archiver = Archiver(
                client, self._settings, StateStore(state_dir()), self._emit, self._stop,
            )
            return await archiver.run()
        except Exception as error:  # the archiver reports what it understands; this is for what happens around it
            return ArchiveResult(Outcome.FAILED, ArchiveStats(), describe_error(error))
        finally:
            await client.disconnect()

    def _emit(self, event: ArchiveEvent) -> None:
        run_on_main_thread(self._on_event, event)

    def _finish(self, result: ArchiveResult | None) -> None:
        if self._thread is not None:
            self._thread.close()
            self._thread = None
        self._on_finished(result or ArchiveResult(Outcome.STOPPED, ArchiveStats()))

