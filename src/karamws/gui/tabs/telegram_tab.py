# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The Telegram tab: sign in once, name a channel, and save its messages and files."""

import threading
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from gi.repository import Adw, Gtk

from ...config import AppConfig, update_saved_config
from ...telegram import ArchiveResult, ArchiveSettings, SaveMode
from ...telegram.auth import Account, current_account, sign_out
from ...telegram.channel import ChannelError
from ...telegram.client import has_session, new_client
from ...telegram.credentials import Credentials, load_credentials
from ...telegram.layout import output_paths
from ...telegram.formats import TypeSelection, join_types, split_types
from ...telegram.period import CHOICES, CUSTOM, known_key, parse_day, period_bounds
from ...telegram.words import read_words
from ...telegram.problems import describe_error
from ...telegram.runner import AsyncThread
from ..date_row import DateRow
from ..dispatch import run_on_main_thread
from ..file_types import FileTypesRow
from ..folders import choose_folder, saved_telegram_dir
from ..presentation import display_path
from ..telegram_login import TelegramLoginDialog
from ..telegram_presentation import finish_notification
from ..telegram_results import TelegramResults
from ..telegram_worker import ArchiveWorker
from .base import Host, show_start, show_stop, tab_page

_MODES = (SaveMode.BOTH, SaveMode.TEXT, SaveMode.FILES)
_MODE_LABELS = ("Text and files", "Text only", "Files only")
_PERIOD_KEYS = tuple(choice.key for choice in CHOICES)
_PERIOD_LABELS = tuple(choice.label for choice in CHOICES)
_NO_CREDENTIALS = "Add your API ID and hash in Preferences first."


class TelegramTab(Adw.Bin):
    """Saves a channel's messages into a text file and its attachments into a folder.

    ``client_factory`` makes the Telegram client from the credentials; tests pass a fake one.
    """

    def __init__(self, host: Host, client_factory: Callable[[Credentials], object] = new_client):
        super().__init__()
        self._host = host
        self._client_factory = client_factory
        self._worker: ArchiveWorker | None = None
        self._busy_account = False
        self._account_check = 0  # which check of the account is the latest: an older answer is ignored
        self._archive_folder: Path | None = None
        self._last_mode = SaveMode.BOTH
        config = AppConfig.load()
        self._output_dir = saved_telegram_dir(config)

        self._account_row = Adw.ActionRow(title="Telegram account", use_markup=False)
        self._account_button = Gtk.Button(valign=Gtk.Align.CENTER)
        self._account_button.connect("clicked", lambda _button: self._account_action())
        self._account_row.add_suffix(self._account_button)
        self._account_action: Callable[[], None] = lambda: None

        self._mode = Adw.ComboRow(title="What to save", model=Gtk.StringList.new(list(_MODE_LABELS)))
        self._mode.set_selected(_MODES.index(_mode_named(config.telegram_mode)))
        self._mode.connect("notify::selected", self._on_mode_changed)
        self._channel = Adw.EntryRow(title="Channel (username, link or number)")
        self._channel.connect("changed", lambda row: row.remove_css_class("error"))
        self._period = Adw.ComboRow(
            title="Time period", subtitle="Only the messages sent in this period are saved",
            model=Gtk.StringList.new(list(_PERIOD_LABELS)),
        )
        self._period.set_selected(_PERIOD_KEYS.index(known_key(config.telegram_period)))
        self._period.connect("notify::selected", self._on_period_changed)
        today = date.today()
        self._first_day = DateRow(
            "From", parse_day(config.telegram_period_from) or today - timedelta(days=7), self._on_days_changed,
        )
        self._last_day = DateRow("To", parse_day(config.telegram_period_to) or today, self._on_days_changed)
        self._file_types = FileTypesRow(
            TypeSelection(split_types(config.telegram_file_types), split_types(config.telegram_extra_types)),
            self._on_types_changed,
        )
        self._name = Adw.EntryRow(title="File name has one of these words (separated by commas)")
        self._filters = Adw.ExpanderRow(title="Only some files", subtitle="Optional")
        self._filters.add_row(self._file_types)
        self._filters.add_row(self._name)
        self._words = Adw.EntryRow(title="Text has one of these words or phrases (separated by commas)")
        self._text_filters = Adw.ExpanderRow(title="Only some texts", subtitle="Optional")
        self._text_filters.add_row(self._words)
        self._resume = Adw.SwitchRow(
            title="Continue from where it stopped", subtitle="Skip what an earlier run already saved", active=True,
        )
        self._folder = Adw.ActionRow(title="Save to", use_markup=False)
        self._folder.add_suffix(self._folder_button())
        self._show_folder()

        self._form = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        self._form.append(_group(self._account_row))
        self._form.append(_group(
            self._mode, self._channel, self._period, self._first_day, self._last_day, self._text_filters, self._filters,
            self._resume,
        ))
        self._form.append(_group(self._folder))

        self._results = TelegramResults(on_open_folder=self._open_folder)
        self._action_button = Gtk.Button(halign=Gtk.Align.CENTER)
        self._action_button.connect("clicked", lambda _button: self._on_action_clicked())
        show_start(self._action_button)
        self.set_child(tab_page([self._form, self._action_button, self._results]))

        self._on_mode_changed()
        self._show_period_rows()
        self.refresh_account()

    @property
    def running(self) -> bool:
        return self._worker is not None

    def cancel(self) -> None:
        """Stop the archive that is running, if any (used when the window is closed)."""
        if self._worker is not None:
            self._worker.cancel()

    # --- The account ---

    def refresh_account(self) -> None:
        """Look at the credentials and the session and say who is signed in. Call it after Preferences changed."""
        if self._worker is not None or self._busy_account:
            return
        credentials = load_credentials()
        if credentials is None:
            self._show_account(_NO_CREDENTIALS, "Preferences", lambda: self.activate_action("app.preferences", None))
        elif not has_session():
            self._show_account("Not signed in.", "Sign In…", self._sign_in)
        else:
            self._show_account("Checking your account…", None, None)
            self._account_check += 1
            self._check_account(credentials, self._account_check)

    def _check_account(self, credentials: Credentials, check: int) -> None:
        runner = AsyncThread()

        async def ask():
            return await current_account(self._client_factory(credentials))

        runner.submit(ask()).add_done_callback(
            lambda future: run_on_main_thread(self._account_checked, check, future, runner)
        )

    def _account_checked(self, check: int, future, runner: AsyncThread) -> None:
        threading.Thread(target=runner.close, name="telegram-check-close", daemon=True).start()
        if check != self._account_check:
            return
        try:
            account = future.result()
        except Exception as error:  # noqa: BLE001 - offline, say: the saved session may still be fine
            reason = describe_error(error)
            self._show_account(f"Signed in. (Could not check right now: {reason})", "Sign Out", self._confirm_sign_out)
            return
        if account is None:
            self._show_account("Not signed in.", "Sign In…", self._sign_in)
        else:
            self._show_signed_in(account)

    def _show_signed_in(self, account: Account) -> None:
        who = f"{account.name} ({account.detail})" if account.detail else account.name
        self._show_account(f"Signed in as {who}", "Sign Out", self._confirm_sign_out)

    def _show_account(self, text: str, button: str | None, action: Callable[[], None] | None) -> None:
        self._account_row.set_subtitle(text)
        self._account_button.set_visible(button is not None)
        if button is not None:
            self._account_button.set_label(button)
            self._account_action = action

    def _sign_in(self) -> None:
        credentials = load_credentials()
        if credentials is None:
            self._host.notify(_NO_CREDENTIALS)
            return
        TelegramLoginDialog(
            credentials, self._show_signed_in, client_factory=lambda: self._client_factory(credentials),
        ).present(self.get_root())

    def _confirm_sign_out(self) -> None:
        dialog = Adw.AlertDialog(
            heading="Sign out of Telegram?",
            body="KaramWS forgets this account on this computer. The archives you saved stay where they are.",
        )
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("sign-out", "Sign Out")
        dialog.set_response_appearance("sign-out", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.connect("response", lambda _dialog, response: self._sign_out() if response == "sign-out" else None)
        dialog.present(self.get_root())

    def _sign_out(self) -> None:
        credentials = load_credentials()
        if credentials is None:
            return
        self._busy_account = True
        self._show_account("Signing out…", None, None)
        runner = AsyncThread()

        async def leave():
            await sign_out(self._client_factory(credentials))

        runner.submit(leave()).add_done_callback(lambda future: run_on_main_thread(self._signed_out, runner))

    def _signed_out(self, runner: AsyncThread) -> None:
        threading.Thread(target=runner.close, name="telegram-signout-close", daemon=True).start()
        self._busy_account = False
        self.refresh_account()

    # --- The form ---

    def _selected_mode(self) -> SaveMode:
        return _MODES[self._mode.get_selected()]

    def _on_mode_changed(self, *_args) -> None:
        mode = self._selected_mode()
        self._filters.set_visible(mode.saves_files)
        self._text_filters.set_visible(mode.saves_text)
        update_saved_config(telegram_mode=mode.value)

    def _selected_period(self) -> str:
        return _PERIOD_KEYS[self._period.get_selected()]

    def _show_period_rows(self) -> None:
        """The two days are only asked for when the period is a custom range."""
        custom = self._selected_period() == CUSTOM
        self._first_day.set_visible(custom)
        self._last_day.set_visible(custom)

    def _on_period_changed(self, *_args) -> None:
        self._show_period_rows()
        update_saved_config(telegram_period=self._selected_period())

    def _on_types_changed(self) -> None:
        selection = self._file_types.selection
        update_saved_config(
            telegram_file_types=join_types(selection.selected), telegram_extra_types=join_types(selection.extras),
        )

    def _on_days_changed(self, _day: date) -> None:
        update_saved_config(
            telegram_period_from=self._first_day.date.isoformat(), telegram_period_to=self._last_day.date.isoformat(),
        )

    def _folder_button(self) -> Gtk.Button:
        button = Gtk.Button(
            icon_name="folder-open-symbolic", valign=Gtk.Align.CENTER, tooltip_text="Choose a folder",
            css_classes=["flat"],
        )
        button.connect(
            "clicked", lambda _button: choose_folder(self, self._on_folder_chosen, "Save Telegram Archives To"),
        )
        return button

    def _on_folder_chosen(self, folder: Path) -> None:
        self._output_dir = folder
        self._show_folder()
        update_saved_config(telegram_output_dir=str(folder))

    def _show_folder(self) -> None:
        self._folder.set_subtitle(display_path(self._output_dir, Path.home()))

    def _build_settings(self) -> ArchiveSettings | None:
        """Read the form; None (with the reason shown to the user) when something is missing."""
        mode = self._selected_mode()
        channel = self._channel.get_text().strip()
        try:
            text_path, files_dir = output_paths(self._output_dir, channel, mode)
        except ChannelError as error:
            self._channel.add_css_class("error")
            self._channel.grab_focus()
            self._host.notify(str(error))
            return None
        since, until = period_bounds(
            self._selected_period(), self._first_day.date, self._last_day.date, datetime.now(timezone.utc),
        )
        settings = ArchiveSettings(
            channel=channel,
            mode=mode,
            text_path=text_path,
            files_dir=files_dir,
            extensions=self._file_types.selected if mode.saves_files else frozenset(),
            name_words=read_words(self._name.get_text()) if mode.saves_files else (),
            text_words=read_words(self._words.get_text()) if mode.saves_text else (),
            resume=self._resume.get_active(),
            since=since,
            until=until,
        )
        problem = settings.problem()
        if problem:
            self._host.notify(problem)
            return None
        return settings

    # --- Running an archive ---

    def _on_action_clicked(self) -> None:
        if self._worker is None:
            self._start()
        else:
            self._stop()

    def _start(self) -> None:
        credentials = load_credentials()
        if credentials is None:
            self._host.notify(_NO_CREDENTIALS)
            return
        if not has_session():
            self._host.notify("Sign in to Telegram first.")
            self._sign_in()
            return
        settings = self._build_settings()
        if settings is None:
            return
        self._last_mode = settings.mode
        self._archive_folder = (settings.text_path or settings.files_dir).parent
        self._form.set_sensitive(False)
        self._results.start(settings.mode)
        show_stop(self._action_button)
        self._worker = ArchiveWorker(
            credentials, settings, self._results.handle, self._on_finished, client_factory=self._client_factory,
        )
        self._worker.start()

    def _stop(self) -> None:
        self._worker.cancel()
        self._action_button.set_sensitive(False)
        self._results.show_stopping()

    def _on_finished(self, result: ArchiveResult) -> None:
        self._worker = None
        self._form.set_sensitive(True)
        show_start(self._action_button)
        self._results.finish(result)
        if AppConfig.load().notify_when_done:
            self._host.notify_finished(*finish_notification(result, self._last_mode))
        self.refresh_account()  # a failure may have ended the session

    def _open_folder(self) -> None:
        if self._archive_folder is not None:
            self._host.open_folder(str(self._archive_folder))


def _mode_named(name: str) -> SaveMode:
    return next((mode for mode in _MODES if mode.value == name), SaveMode.BOTH)


def _group(*rows: Gtk.Widget) -> Adw.PreferencesGroup:
    group = Adw.PreferencesGroup()
    for row in rows:
        group.add(row)
    return group
