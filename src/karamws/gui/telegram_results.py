# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Live progress of an archive: a status line with the counts, and one row per file saved or failed."""

from collections.abc import Callable

from gi.repository import Adw, Gtk

from ..telegram import ArchiveEvent, ArchiveResult, ArchiveStats, SaveMode
from .results import build_row
from .telegram_presentation import describe_archive_event, finish_headline, summarize_stats

_MAX_VISIBLE_ROWS = 300
_LIST_MIN_HEIGHT = 200
_STARTING_MESSAGE = "Connecting to Telegram…"
_STOPPING_MESSAGE = "Stopping…"


class TelegramResults(Gtk.Box):
    def __init__(self, on_open_folder: Callable[[], None]):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=12, vexpand=True)
        self._mode = SaveMode.BOTH
        self._stats = ArchiveStats()
        self._rows: list[Adw.ActionRow] = []

        self._spinner = Gtk.Spinner()
        self._status = Gtk.Label(xalign=0, hexpand=True, wrap=True)
        self._open_button = Gtk.Button(label="Open Folder", valign=Gtk.Align.CENTER)
        self._open_button.connect("clicked", lambda _button: on_open_folder())
        self._list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["boxed-list"])

        status_line = Gtk.Box(spacing=12)
        for widget in (self._spinner, self._status, self._open_button):
            status_line.append(widget)
        self.append(status_line)
        self.append(
            Gtk.ScrolledWindow(
                child=self._list, vexpand=True, min_content_height=_LIST_MIN_HEIGHT,
                hscrollbar_policy=Gtk.PolicyType.NEVER,
            )
        )
        self.set_visible(False)

    @property
    def stats(self) -> ArchiveStats:
        """The counts as the last event reported them."""
        return self._stats

    @property
    def row_count(self) -> int:
        return len(self._rows)

    def start(self, mode: SaveMode) -> None:
        self._mode = mode
        self._stats = ArchiveStats()
        for row in self._rows:
            self._list.remove(row)
        self._rows.clear()
        self._status.set_text(_STARTING_MESSAGE)
        self._spinner.set_visible(True)
        self._spinner.start()
        self._open_button.set_visible(False)
        self.set_visible(True)

    def handle(self, event: ArchiveEvent) -> None:
        self._stats = event.stats
        row = describe_archive_event(event)
        if row is not None:
            widget = build_row(row)
            self._list.prepend(widget)
            self._rows.append(widget)
            if len(self._rows) > _MAX_VISIBLE_ROWS:
                self._list.remove(self._rows.pop(0))
        self._status.set_text(summarize_stats(self._stats, self._mode))

    def show_stopping(self) -> None:
        self._status.set_text(_STOPPING_MESSAGE)

    def finish(self, result: ArchiveResult) -> None:
        self._stats = result.stats
        self._spinner.stop()
        self._spinner.set_visible(False)
        self._status.set_text(f"{finish_headline(result)} · {summarize_stats(result.stats, self._mode)}")
        self._open_button.set_visible(result.stats.texts > 0 or result.stats.files > 0)
