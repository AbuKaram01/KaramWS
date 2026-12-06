# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""What the Telegram tab shows for what the archiver reports: pure functions, so they can be tested without a window."""

from ..telegram import ArchiveEvent, ArchiveResult, ArchiveStats, EventKind, Outcome, SaveMode
from .presentation import EventRow

_ICONS = {
    EventKind.SAVED: "object-select-symbolic",
    EventKind.FAILED: "dialog-warning-symbolic",
    EventKind.NOTICE: "preferences-system-time-symbolic",
}


def describe_archive_event(event: ArchiveEvent) -> EventRow | None:
    """The row for an event, or None when it only carries new counts (it has no row)."""
    if event.kind is EventKind.PROGRESS:
        return None
    return EventRow(event.title, event.detail, _ICONS[event.kind])


def summarize_stats(stats: ArchiveStats, mode: SaveMode) -> str:
    """The counts, naming only what the mode saves: ``Messages 40 · Texts 38 · Files 5 · Skipped 0 · Failed 1``."""
    parts = [f"Messages {stats.messages}"]
    if mode.saves_text:
        parts.append(f"Texts {stats.texts}")
    if mode.saves_files:
        parts.extend([f"Files {stats.files}", f"Skipped {stats.skipped}", f"Failed {stats.failed}"])
    return " · ".join(parts)


def finish_headline(result: ArchiveResult) -> str:
    if result.outcome is Outcome.FAILED:
        return f"Stopped by an error: {result.error}"
    return "Stopped" if result.outcome is Outcome.STOPPED else "Done"


def finish_notification(result: ArchiveResult, mode: SaveMode) -> tuple[str, str]:
    """The title and the text of the desktop notification shown when an archive ends."""
    return f"KaramWS: {finish_headline(result)}", summarize_stats(result.stats, mode)
