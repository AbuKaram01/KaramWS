# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Archiving Telegram channels: no GUI and no printing, so a window or a test can drive it the same way.

The program's own windows live in ``karamws.gui``. Here are the channel archiver, the sign-in steps, and where the
credentials, the session and the progress of each channel are kept.
"""

from .archiver import Archiver
from .models import ArchiveEvent, ArchiveResult, ArchiveSettings, ArchiveStats, EventKind, Outcome, SaveMode

__all__ = [
    "ArchiveEvent",
    "ArchiveResult",
    "ArchiveSettings",
    "ArchiveStats",
    "Archiver",
    "EventKind",
    "Outcome",
    "SaveMode",
]
