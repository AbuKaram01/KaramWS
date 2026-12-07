# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""KaramWS (Karam Web Scraper): saves web articles as Markdown files from their links, and the messages and files
of Telegram channels.

Everything runs on your own computer. The article engine is in ``karamws.core``, the Telegram archiver in
``karamws.telegram`` and the graphical interface in ``karamws.gui``.
"""

__version__ = "0.1.0"

# The application ID: the D-Bus name and icon name on Linux, the notification and taskbar identity on Windows.
APP_ID = "io.github.AbuKaram01.KaramWS"
