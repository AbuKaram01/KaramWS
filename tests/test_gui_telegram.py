# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The Telegram tab, its sign-in window, the Preferences group and the window's two tabs (needs GTK and a display)."""

import itertools
import time
from datetime import date, datetime, timedelta, timezone
from datetime import time as day_time

import pytest

pytest.importorskip("gi")

import karamws.gui  # noqa: F401,E402  (pins the GTK versions)
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from karamws import APP_ID  # noqa: E402
from karamws.config import AppConfig, update_saved_config  # noqa: E402
from karamws.core.history import new_entry  # noqa: E402
from karamws.gui.application import Application  # noqa: E402
from karamws.gui.date_row import DateRow  # noqa: E402
from karamws.gui.file_types import FileTypesDialog, FileTypesRow  # noqa: E402
from karamws.gui.tabs.base import Host  # noqa: E402
from karamws.gui.tabs.telegram_tab import TelegramTab  # noqa: E402
from karamws.gui.telegram_login import TelegramLoginDialog  # noqa: E402
from karamws.gui.telegram_results import TelegramResults  # noqa: E402
from karamws.gui.window import ARTICLES_TAB, TELEGRAM_TAB, MainWindow  # noqa: E402
from karamws.telegram import ArchiveEvent, ArchiveStats, EventKind, SaveMode  # noqa: E402
from karamws.telegram.client import session_files  # noqa: E402
from karamws.telegram.formats import ALL_FORMATS, GROUPS, TypeSelection  # noqa: E402
from karamws.telegram.period import CHOICES  # noqa: E402
from karamws.telegram.credentials import (  # noqa: E402
    Credentials,
    credentials_file,
    load_credentials,
    save_credentials,
)
from test_telegram_account import FakeAuthClient  # noqa: E402
from telegram_support import FakeMessage, SignedInClient, document_media, photo_media  # noqa: E402

if Gdk.Display.get_default() is None:
    pytest.skip("needs a display (run under xvfb-run)", allow_module_level=True)

Adw.init()
HASH = "0123456789abcdef0123456789abcdef"
_app_numbers = itertools.count(1)


def pump(condition=lambda: False, timeout=5.0):
    """Run the GTK main loop until ``condition()`` holds or ``timeout`` seconds pass; True when it holds."""
    end = time.monotonic() + timeout
    while not condition() and time.monotonic() < end:
        GLib.MainContext.default().iteration(False)
        time.sleep(0.005)
    return condition()


def walk(widget, kind):
    child = widget.get_first_child()
    while child is not None:
        if isinstance(child, kind):
            yield child
        yield from walk(child, kind)
        child = child.get_next_sibling()


def button_labelled(root, label):
    return next(button for button in walk(root, Gtk.Button) if button.get_label() == label)


def sign_in_for_real():
    """What a finished sign-in leaves on disk: the credentials and a session file."""
    save_credentials(Credentials(1234567, HASH))
    session_files()[0].parent.mkdir(parents=True, exist_ok=True)
    session_files()[0].write_bytes(b"session")


class Recorder:
    """What the tab asks of the window: toasts, desktop notifications and folders to open."""

    def __init__(self):
        self.toasts, self.finished, self.folders = [], [], []

    def host(self):
        return Host(self.toasts.append, lambda title, body: self.finished.append((title, body)), self.folders.append)


@pytest.fixture
def make_tab():
    """A Telegram tab in a window of its own, given a fake client; returns (tab, recorder)."""
    windows = []

    def make(client=None):
        recorder = Recorder()
        tab = TelegramTab(recorder.host(), client_factory=lambda credentials: client or SignedInClient())
        window = Adw.Window(content=tab, default_width=520, default_height=700)
        window.present()
        windows.append(window)
        return tab, recorder

    yield make
    for window in windows:
        window.destroy()


def account_text(tab):
    return tab._account_row.get_subtitle()


# --- the account ---

def test_without_the_api_id_and_hash_the_tab_sends_the_user_to_preferences(make_tab):
    tab, _recorder = make_tab()
    assert account_text(tab) == "Add your API ID and hash in Preferences first."
    assert tab._account_button.get_label() == "Preferences"


def test_with_the_api_id_and_hash_but_no_session_the_tab_offers_to_sign_in(make_tab):
    save_credentials(Credentials(1234567, HASH))
    tab, _recorder = make_tab()
    assert account_text(tab) == "Not signed in." and tab._account_button.get_label() == "Sign In…"


def test_a_saved_session_is_checked_and_the_account_is_named(make_tab):
    sign_in_for_real()
    tab, _recorder = make_tab()
    assert pump(lambda: account_text(tab).startswith("Signed in as"))
    assert account_text(tab) == "Signed in as Ali Karam (@ali)" and tab._account_button.get_label() == "Sign Out"


def test_a_saved_session_that_telegram_no_longer_accepts_counts_as_not_signed_in(make_tab):
    sign_in_for_real()
    tab, _recorder = make_tab(SignedInClient(authorized=False))
    assert pump(lambda: account_text(tab) == "Not signed in.")
    assert tab._account_button.get_label() == "Sign In…"


def test_when_telegram_cannot_be_reached_the_session_is_kept_and_the_user_can_still_sign_out(make_tab):
    sign_in_for_real()
    client = SignedInClient()

    async def offline():
        raise ConnectionError("no network")

    client.connect = offline
    tab, _recorder = make_tab(client)
    assert pump(lambda: "Could not reach Telegram" in account_text(tab))
    assert tab._account_button.get_label() == "Sign Out" and session_files()[0].exists()


def test_signing_out_forgets_the_session_on_this_computer(make_tab):
    sign_in_for_real()
    client = SignedInClient()
    tab, _recorder = make_tab(client)
    assert pump(lambda: account_text(tab).startswith("Signed in as"))
    tab._sign_out()
    assert pump(lambda: account_text(tab) == "Not signed in.")
    assert client.logged_out and not session_files()[0].exists()


# --- starting a run ---

def test_start_without_the_api_id_and_hash_says_what_to_do(make_tab):
    tab, recorder = make_tab()
    tab._channel.set_text("news_channel")
    tab._action_button.emit("clicked")
    assert recorder.toasts == ["Add your API ID and hash in Preferences first."] and not tab.running


def test_start_without_a_session_asks_the_user_to_sign_in_first(make_tab):
    save_credentials(Credentials(1234567, HASH))
    tab, recorder = make_tab()
    tab._channel.set_text("news_channel")
    tab._action_button.emit("clicked")
    assert recorder.toasts == ["Sign in to Telegram first."] and not tab.running
    assert pump(lambda: isinstance(tab.get_root().get_visible_dialog(), TelegramLoginDialog))


def test_a_channel_that_cannot_be_a_channel_is_flagged_and_explained(make_tab):
    sign_in_for_real()
    tab, recorder = make_tab()
    tab._channel.set_text("not a channel!")
    tab._action_button.emit("clicked")
    assert tab._channel.has_css_class("error") and "does not look like" in recorder.toasts[-1] and not tab.running
    tab._channel.set_text("news_channel")  # typing again clears the flag
    assert not tab._channel.has_css_class("error")


def test_what_to_save_hides_the_file_filters_for_text_and_is_remembered(make_tab):
    tab, _recorder = make_tab()
    assert tab._filters.get_visible()
    tab._mode.set_selected(1)  # text only
    assert not tab._filters.get_visible() and AppConfig.load().telegram_mode == "text"
    tab._mode.set_selected(2)  # files only
    assert tab._filters.get_visible() and AppConfig.load().telegram_mode == "files"
    again, _recorder = make_tab()
    assert again._selected_mode() is SaveMode.FILES


def test_the_folder_of_the_archives_is_remembered(make_tab, tmp_path):
    tab, _recorder = make_tab()
    tab._on_folder_chosen(tmp_path)
    assert AppConfig.load().telegram_output_dir == str(tmp_path)
    again, _recorder = make_tab()
    assert again._output_dir == tmp_path


# --- the time period ---

CUSTOM_INDEX = [choice.key for choice in CHOICES].index("custom")
WEEK_INDEX = [choice.key for choice in CHOICES].index("week")


def local_midnight(day):
    """What the tab means by the start of a day: midnight on the clock of this computer, in UTC."""
    return datetime.combine(day, day_time.min).astimezone(timezone.utc)


def test_the_time_period_starts_as_all_time_and_the_two_days_are_not_shown(make_tab):
    tab, _recorder = make_tab()
    assert tab._period.get_selected() == 0 and tab._period.get_selected_item().get_string() == "All time"
    assert not tab._first_day.get_visible() and not tab._last_day.get_visible()
    assert tab._build_settings() is None  # nothing typed yet, but only the channel is missing...
    tab._channel.set_text("news_channel")
    settings = tab._build_settings()
    assert settings.since is None and settings.until is None  # ...and all time puts no limit on the archive


def test_a_custom_range_shows_the_two_days_and_the_choices_are_remembered(make_tab):
    tab, _recorder = make_tab()
    tab._period.set_selected(CUSTOM_INDEX)
    assert tab._first_day.get_visible() and tab._last_day.get_visible()
    assert AppConfig.load().telegram_period == "custom"
    tab._first_day.set_date(date(2026, 1, 3))
    tab._last_day.set_date(date(2026, 1, 9))
    tab._on_days_changed(date(2026, 1, 9))  # what picking a day in the calendar does
    saved = AppConfig.load()
    assert (saved.telegram_period_from, saved.telegram_period_to) == ("2026-01-03", "2026-01-09")

    again, _recorder = make_tab()
    assert again._selected_period() == "custom" and again._first_day.get_visible()
    assert (again._first_day.date, again._last_day.date) == (date(2026, 1, 3), date(2026, 1, 9))


def test_the_two_days_of_a_new_custom_range_are_the_last_week(make_tab):
    tab, _recorder = make_tab()
    assert tab._last_day.date == date.today() and tab._first_day.date == date.today() - timedelta(days=7)


def test_a_saved_period_that_means_nothing_falls_back_to_all_time_and_to_the_default_days(make_tab):
    update_saved_config(telegram_period="fortnight", telegram_period_from="soon", telegram_period_to="")
    tab, _recorder = make_tab()
    assert tab._selected_period() == "all" and tab._last_day.date == date.today()


def test_a_custom_range_is_given_to_the_archiver_as_whole_days(make_tab):
    tab, _recorder = make_tab()
    tab._channel.set_text("news_channel")
    tab._period.set_selected(CUSTOM_INDEX)
    tab._first_day.set_date(date(2026, 1, 3))
    tab._last_day.set_date(date(2026, 1, 5))
    settings = tab._build_settings()
    assert settings.since == local_midnight(date(2026, 1, 3))
    assert settings.until == local_midnight(date(2026, 1, 6))  # the whole of the 5th is in


def test_a_last_period_counts_back_from_the_moment_the_run_starts(make_tab):
    tab, _recorder = make_tab()
    tab._channel.set_text("news_channel")
    tab._period.set_selected(WEEK_INDEX)
    assert not tab._first_day.get_visible()
    before = datetime.now(timezone.utc)
    settings = tab._build_settings()
    after = datetime.now(timezone.utc)
    assert before - timedelta(days=7) <= settings.since <= after - timedelta(days=7) and settings.until is None


def test_a_custom_range_that_ends_before_it_starts_is_explained_and_not_run(make_tab):
    sign_in_for_real()
    tab, recorder = make_tab()
    tab._channel.set_text("news_channel")
    tab._period.set_selected(CUSTOM_INDEX)
    tab._first_day.set_date(date(2026, 1, 9))
    tab._last_day.set_date(date(2026, 1, 3))
    tab._action_button.emit("clicked")
    assert recorder.toasts[-1] == "The time period ends before it starts." and not tab.running


def test_a_run_saves_only_the_messages_of_the_chosen_days(make_tab, tmp_path):
    # Midday and the evening of the days around the range, so that the result is the same in every time zone.
    messages = [
        FakeMessage(id=1, text="too early", date=datetime(2026, 1, 8, 12, tzinfo=timezone.utc)),
        FakeMessage(id=2, text="inside", date=datetime(2026, 1, 10, 20, tzinfo=timezone.utc)),
        FakeMessage(id=3, text="too late", date=datetime(2026, 1, 13, 12, tzinfo=timezone.utc)),
    ]
    tab, _recorder, _client = started_tab(make_tab, tmp_path, messages)
    tab._period.set_selected(CUSTOM_INDEX)
    tab._first_day.set_date(date(2026, 1, 10))
    tab._last_day.set_date(date(2026, 1, 11))
    tab._action_button.emit("clicked")
    assert pump(lambda: not tab.running)
    written = (tmp_path / "news_channel" / "messages.txt").read_text(encoding="utf-8")
    assert "inside" in written and "too early" not in written and "too late" not in written
    assert tab._results.stats.messages == 1


# --- the date row ---

def test_a_date_row_shows_its_day_and_tells_when_the_user_picks_another():
    picked = []
    row = DateRow("From", date(2026, 1, 3), picked.append)
    assert row.date == date(2026, 1, 3) and row._button.get_label() == "2026-01-03"
    row._calendar.select_day(GLib.DateTime.new_local(2026, 1, 9, 0, 0, 0))
    row._calendar.emit("day-selected")  # what a click on a day in the calendar does
    assert row.date == date(2026, 1, 9) and row._button.get_label() == "2026-01-09" and picked == [date(2026, 1, 9)]
    row._calendar.emit("day-selected")  # the same day again (moving through the months does this): nothing new
    assert picked == [date(2026, 1, 9)]


def test_setting_the_day_of_a_date_row_moves_the_calendar_and_is_not_a_choice_of_the_user():
    picked = []
    row = DateRow("To", date(2026, 1, 3), picked.append)
    row.set_date(date(2026, 2, 14))
    chosen = row._calendar.get_date()
    assert (chosen.get_year(), chosen.get_month(), chosen.get_day_of_month()) == (2026, 2, 14)
    assert row.date == date(2026, 2, 14) and row._button.get_label() == "2026-02-14" and picked == []


# --- the file types ---

def format_named(label):
    return next(format_ for format_ in ALL_FORMATS if format_.label == label)


def dialog_row(dialog, label):
    """The row, the box to tick and the format of one line of the list."""
    return next((row, check, format_) for _group, row, check, format_ in dialog._format_rows if format_.label == label)


def test_the_list_has_a_group_for_every_kind_and_a_line_for_every_format_with_nothing_ticked():
    dialog = FileTypesDialog(TypeSelection(), lambda: None)
    assert [group.get_title() for group in dialog._groups] == [title for title, _formats in GROUPS]
    assert len(dialog._format_rows) == len(ALL_FORMATS)
    assert not any(check.get_active() or check.get_inconsistent() for _g, _r, check, _f in dialog._format_rows)
    assert not dialog._mine.get_visible()  # nothing of the user's own yet
    row, _check, _format = dialog_row(dialog, "JPEG (photos)")
    assert row.get_subtitle() == ".jpg  .jpeg"


def test_ticking_formats_chooses_them_all_and_tells_what_changed():
    told = []
    selection = TypeSelection()
    dialog = FileTypesDialog(selection, lambda: told.append(selection.selected))
    dialog_row(dialog, "PDF")[1].set_active(True)
    dialog_row(dialog, "JPEG (photos)")[1].set_active(True)
    assert selection.selected == frozenset({"pdf", "jpg", "jpeg"}) and len(told) == 2
    dialog_row(dialog, "PDF")[1].set_active(False)
    assert selection.selected == frozenset({"jpg", "jpeg"}) and told[-1] == frozenset({"jpg", "jpeg"})


def test_a_format_with_only_some_extensions_chosen_is_shown_partly_ticked_and_ticking_it_completes_it():
    selection = TypeSelection({"epub"})
    dialog = FileTypesDialog(selection, lambda: None)
    _row, check, format_ = dialog_row(dialog, "E-books")
    assert check.get_inconsistent() and not selection.is_checked(format_)
    check.set_active(True)
    assert selection.is_checked(format_) and not check.get_inconsistent()


def test_what_is_already_chosen_is_ticked_when_the_list_opens():
    dialog = FileTypesDialog(TypeSelection({"pdf", "mp4", "m4v"}), lambda: None)
    assert dialog_row(dialog, "PDF")[1].get_active() and dialog_row(dialog, "MP4")[1].get_active()
    assert not dialog_row(dialog, "MKV")[1].get_active()


def test_a_type_that_is_not_in_the_list_can_be_typed_and_stays_offered():
    told = []
    selection = TypeSelection()
    dialog = FileTypesDialog(selection, lambda: told.append(1))
    dialog._add.set_text("djvu, pdf")
    dialog._add.emit("apply")
    assert selection.selected == frozenset({"djvu", "pdf"}) and selection.extras == ("djvu",) and told == [1]
    assert dialog._mine.get_visible() and [row.get_title() for row, _n, _c in dialog._extra_rows] == [".djvu"]
    assert dialog._extra_rows[0][2].get_active() and dialog_row(dialog, "PDF")[1].get_active()
    assert dialog._add.get_text() == ""  # ready for the next one


def test_something_that_cannot_be_a_file_type_is_not_added_and_what_was_typed_stays_to_correct():
    told = []
    selection = TypeSelection()
    dialog = FileTypesDialog(selection, lambda: told.append(1))
    dialog._add.set_text("a/b")
    dialog._add.emit("apply")
    assert selection.selected == frozenset() and told == [] and dialog._add.get_text() == "a/b"


def test_an_added_type_can_be_unticked_and_removed():
    selection = TypeSelection({"djvu"})
    dialog = FileTypesDialog(selection, lambda: None)
    _row, name, check = dialog._extra_rows[0]
    check.set_active(False)
    assert selection.selected == frozenset() and selection.extras == ("djvu",)
    dialog._forget(name)
    assert selection.extras == () and dialog._extra_rows == [] and not dialog._mine.get_visible()


def test_clear_unticks_everything_so_every_kind_of_file_is_saved_again():
    told = []
    selection = TypeSelection({"pdf", "mp4", "m4v", "djvu"})
    dialog = FileTypesDialog(selection, lambda: told.append(1))
    dialog._clear()
    assert selection.selected == frozenset() and told == [1] and selection.extras == ("djvu",)
    assert not any(check.get_active() for _g, _r, check, _f in dialog._format_rows)
    assert not dialog._extra_rows[0][2].get_active()


def test_the_search_keeps_the_matching_formats_and_hides_the_groups_left_empty():
    dialog = FileTypesDialog(TypeSelection({"djvu"}), lambda: None)
    dialog._search.set_text("mp3")
    dialog._search.emit("search-changed")  # the entry says so a moment after the typing; here, at once
    assert [format_.label for _g, row, _c, format_ in dialog._format_rows if row.get_visible()] == ["MP3"]
    assert [group.get_title() for group in dialog._groups if group.get_visible()] == ["Audio"]
    assert not dialog._extra_rows[0][0].get_visible()  # ".djvu" is not what was searched for
    dialog._search.set_text("MP")  # any part of a name or of an extension, whatever the case
    dialog._search.emit("search-changed")
    visible = {format_.label for _g, row, _c, format_ in dialog._format_rows if row.get_visible()}
    assert {"MP3", "MP4", "Other images"} <= visible and "PDF" not in visible  # "Other images" has bmp
    dialog._search.set_text(".pdf")
    dialog._search.emit("search-changed")
    assert [format_.label for _g, row, _c, format_ in dialog._format_rows if row.get_visible()] == ["PDF"]
    dialog._search.set_text("")
    dialog._search.emit("search-changed")
    assert all(row.get_visible() for _g, row, _c, _f in dialog._format_rows) and dialog._extra_rows[0][0].get_visible()


def test_the_row_of_the_form_says_what_is_chosen_and_follows_the_list():
    told = []
    row = FileTypesRow(TypeSelection(), lambda: told.append(1))
    assert row.get_title() == "File types" and row.get_subtitle() == "All types" and row.selected == frozenset()
    row.selection.set_checked(format_named("MP3"), True)
    row._changed()  # what the list does after a tick
    assert row.get_subtitle() == "mp3" and told == [1] and row.selected == frozenset({"mp3"})


def test_the_file_types_are_in_the_only_some_files_part_of_the_form(make_tab):
    tab, _recorder = make_tab()
    assert tab._file_types.get_title() == "File types" and tab._file_types.get_subtitle() == "All types"
    assert tab._build_settings() is None  # no channel yet
    tab._channel.set_text("news_channel")
    assert tab._build_settings().extensions == frozenset()  # nothing chosen: every kind of file


def test_the_chosen_file_types_go_to_the_archiver_only_when_files_are_saved(make_tab):
    tab, _recorder = make_tab()
    tab._channel.set_text("news_channel")
    tab._file_types.selection.set_checked(format_named("PDF"), True)
    tab._file_types.selection.add("djvu")
    assert tab._build_settings().extensions == frozenset({"pdf", "djvu"})
    tab._mode.set_selected(1)  # text only: the types mean nothing
    assert tab._selected_mode().saves_files is False and tab._build_settings().extensions == frozenset()


def test_the_file_types_and_the_ones_the_user_added_are_remembered(make_tab):
    tab, _recorder = make_tab()
    tab._file_types.selection.set_checked(format_named("MP4"), True)
    tab._file_types.selection.add("djvu, epub")
    tab._file_types._changed()
    saved = AppConfig.load()
    assert saved.telegram_file_types == "djvu,epub,m4v,mp4" and saved.telegram_extra_types == "djvu"
    again, _recorder = make_tab()
    assert again._file_types.selected == frozenset({"djvu", "epub", "m4v", "mp4"})
    assert again._file_types.selection.extras == ("djvu",) and again._file_types.get_subtitle() == "mp4, djvu, epub"


def test_a_run_saves_only_the_files_of_the_chosen_types(make_tab, tmp_path):
    messages = [
        FakeMessage(id=1, text="report", media=document_media("report.pdf", size=3)),
        FakeMessage(id=2, text="holiday", media=document_media("holiday.mp4", size=4)),
        FakeMessage(id=3, text="a book", media=document_media("book.epub", size=5)),
    ]
    tab, _recorder, _client = started_tab(make_tab, tmp_path, messages)
    tab._file_types.selection.set_checked(format_named("PDF"), True)
    tab._file_types.selection.add("epub")
    tab._action_button.emit("clicked")
    assert pump(lambda: not tab.running)
    assert sorted(path.name for path in (tmp_path / "news_channel" / "files").iterdir()) == ["book.epub", "report.pdf"]


# --- the words ---

def test_the_words_of_the_text_are_asked_for_when_texts_are_saved_and_the_file_filters_when_files_are(make_tab):
    tab, _recorder = make_tab()
    assert tab._text_filters.get_visible() and tab._filters.get_visible()  # text and files
    tab._mode.set_selected(1)  # text only
    assert tab._text_filters.get_visible() and not tab._filters.get_visible()
    tab._mode.set_selected(2)  # files only
    assert not tab._text_filters.get_visible() and tab._filters.get_visible()


def test_the_words_are_typed_in_the_part_of_the_form_for_the_texts(make_tab):
    tab, _recorder = make_tab()
    assert tab._text_filters.get_title() == "Only some texts"
    assert tab._words.get_title().startswith("Text has one of these words")
    assert tab._name.get_title().startswith("File name has one of these words")


def test_what_is_typed_is_read_as_a_list_of_words_and_phrases_for_what_it_limits(make_tab):
    tab, _recorder = make_tab()
    tab._channel.set_text("news_channel")
    tab._words.set_text("sale\u060c free shipping; sale")
    tab._name.set_text("report, invoice")
    settings = tab._build_settings()
    assert settings.text_words == ("sale", "free shipping") and settings.name_words == ("report", "invoice")
    tab._mode.set_selected(1)  # text only: nothing to say about file names
    assert tab._build_settings().text_words == ("sale", "free shipping") and tab._build_settings().name_words == ()
    tab._mode.set_selected(2)  # files only: nothing to say about texts
    assert tab._build_settings().text_words == () and tab._build_settings().name_words == ("report", "invoice")


def test_nothing_typed_means_no_limit(make_tab):
    tab, _recorder = make_tab()
    tab._channel.set_text("news_channel")
    tab._words.set_text(" , ;")
    settings = tab._build_settings()
    assert settings.text_words == () and settings.name_words == ()


def test_a_run_saves_only_the_texts_with_the_words(make_tab, tmp_path):
    messages = [
        FakeMessage(id=1, text="Big SALE today"),
        FakeMessage(id=2, text="Nothing special"),
        FakeMessage(id=3, text="the sale ends"),
    ]
    tab, _recorder, _client = started_tab(make_tab, tmp_path, messages)
    tab._mode.set_selected(1)  # text only
    tab._words.set_text("sale")
    tab._action_button.emit("clicked")
    assert pump(lambda: not tab.running)
    written = (tmp_path / "news_channel" / "messages.txt").read_text(encoding="utf-8")
    assert "Big SALE today" in written and "the sale ends" in written and "Nothing special" not in written
    assert tab._results.stats.texts == 2


# --- a run, from the button to the files ---

def started_tab(make_tab, tmp_path, messages, **client_options):
    sign_in_for_real()
    client = SignedInClient(messages)
    for name, value in client_options.items():
        setattr(client, name, value)
    tab, recorder = make_tab(client)
    assert pump(lambda: account_text(tab).startswith("Signed in as"))
    tab._on_folder_chosen(tmp_path)
    tab._channel.set_text("@news_channel")
    return tab, recorder, client


def test_a_run_saves_the_text_and_the_files_and_the_tab_shows_how_it_went(make_tab, tmp_path):
    messages = [
        FakeMessage(id=1, text="first", media=photo_media()),
        FakeMessage(id=2, text="second", media=document_media("report.pdf", size=30)),
    ]
    tab, recorder, _client = started_tab(make_tab, tmp_path, messages)
    tab._action_button.emit("clicked")
    assert tab.running and tab._action_button.get_label() == "Stop" and not tab._form.get_sensitive()
    assert pump(lambda: not tab.running)
    folder = tmp_path / "news_channel"
    assert sorted(path.name for path in (folder / "files").iterdir()) == ["photo_1.jpg", "report.pdf"]
    assert "first" in (folder / "messages.txt").read_text(encoding="utf-8")
    assert tab._action_button.get_label() == "Start" and tab._form.get_sensitive()
    assert tab._results.stats.files == 2 and tab._results.row_count == 2
    assert tab._results._status.get_text().startswith("Done · Messages 2 · Texts 2 · Files 2")
    assert tab._results._open_button.get_visible()
    tab._results._open_button.emit("clicked")
    assert recorder.folders == [str(folder)]


def test_a_text_only_run_shows_no_file_counts_and_makes_no_files_folder(make_tab, tmp_path):
    tab, _recorder, _client = started_tab(make_tab, tmp_path, [FakeMessage(id=1, text="hello", media=photo_media())])
    tab._mode.set_selected(1)
    tab._action_button.emit("clicked")
    assert pump(lambda: not tab.running)
    assert "Files" not in tab._results._status.get_text() and not (tmp_path / "news_channel" / "files").exists()


def test_a_run_ends_with_a_desktop_notification_when_the_user_asked_for_one(make_tab, tmp_path):
    update_saved_config(notify_when_done=True)
    tab, recorder, _client = started_tab(make_tab, tmp_path, [FakeMessage(id=1, text="hello")])
    tab._action_button.emit("clicked")
    assert pump(lambda: not tab.running)
    assert recorder.finished == [("KaramWS: Done", "Messages 1 · Texts 1 · Files 0 · Skipped 0 · Failed 0")]
    update_saved_config(notify_when_done=False)
    tab._action_button.emit("clicked")
    assert pump(lambda: not tab.running) and len(recorder.finished) == 1


def test_a_channel_telegram_does_not_know_ends_the_run_with_the_reason(make_tab, tmp_path):
    tab, _recorder, _client = started_tab(make_tab, tmp_path, [FakeMessage(id=1, text="hello")])
    tab._channel.set_text("@no_such_channel")
    tab._action_button.emit("clicked")
    assert pump(lambda: not tab.running)
    status = tab._results._status.get_text()
    assert status.startswith("Stopped by an error") and "no channel called" in status


def test_the_stop_button_ends_a_run_and_keeps_what_was_saved(make_tab, tmp_path):
    messages = [FakeMessage(id=n, text=f"message {n}", media=document_media(f"f{n}.pdf", size=5)) for n in range(1, 40)]
    tab, _recorder, client = started_tab(make_tab, tmp_path, messages, download_delay=0.05)
    tab._action_button.emit("clicked")
    assert pump(lambda: tab._results.stats.messages >= 1 or tab._results.stats.files >= 1)
    tab._action_button.emit("clicked")  # Stop
    assert not tab._action_button.get_sensitive() and tab._results._status.get_text() == "Stopping…"
    assert pump(lambda: not tab.running)
    assert tab._results._status.get_text().startswith("Stopped · ")
    assert not [p for p in (tmp_path / "news_channel" / "files").glob("*.part")]  # nothing half-downloaded


def test_closing_the_window_stops_a_run(make_tab, tmp_path):
    messages = [FakeMessage(id=n, media=document_media(f"f{n}.pdf", size=5)) for n in range(1, 40)]
    tab, _recorder, _client = started_tab(make_tab, tmp_path, messages, download_delay=0.05)
    tab._action_button.emit("clicked")
    tab.cancel()
    assert pump(lambda: not tab.running)


# --- the results ---

def test_the_results_list_keeps_only_the_latest_rows_and_the_counts_are_always_current():
    results = TelegramResults(on_open_folder=lambda: None)
    results.start(SaveMode.FILES)
    for number in range(1, 351):
        results.handle(ArchiveEvent(EventKind.SAVED, f"file{number}.pdf", "1.0 KB", ArchiveStats(files=number)))
    results.handle(ArchiveEvent(EventKind.PROGRESS, stats=ArchiveStats(messages=500, files=350)))
    assert results.row_count == 300 and results.stats.messages == 500
    assert "Messages 500" in results._status.get_text() and "Files 350" in results._status.get_text()


def test_starting_again_clears_the_old_rows():
    results = TelegramResults(on_open_folder=lambda: None)
    results.start(SaveMode.BOTH)
    results.handle(ArchiveEvent(EventKind.FAILED, "a.pdf", "disk full", ArchiveStats(failed=1)))
    assert results.row_count == 1
    results.start(SaveMode.BOTH)
    assert results.row_count == 0 and results.stats == ArchiveStats()


# --- signing in ---

@pytest.fixture
def make_login():
    dialogs = []

    def make(client, signed_in):
        window = Adw.Window(default_width=520, default_height=700)
        window.present()
        dialog = TelegramLoginDialog(Credentials(1234567, HASH), signed_in, client_factory=lambda: client)
        dialog.present(window)
        dialogs.append((window, dialog))
        return dialog

    yield make
    for window, dialog in dialogs:
        dialog.force_close()
        window.destroy()


def visible_page(dialog):
    return dialog._stack.get_visible_child_name()


def test_signing_in_goes_from_the_phone_to_the_code_and_then_is_done(make_login):
    accounts = []
    client = FakeAuthClient()
    dialog = make_login(client, accounts.append)
    assert visible_page(dialog) == "phone"
    dialog._phone.set_text("+20 100 123 4567")
    button_labelled(dialog, "Send Code").emit("clicked")
    assert pump(lambda: visible_page(dialog) == "code")
    dialog._code.set_text("12345")
    button_labelled(dialog, "Sign In").emit("clicked")
    assert pump(lambda: len(accounts) == 1)
    assert accounts[0].name == "Ali Karam" and ("send_code", "+201001234567") in client.calls


def test_an_account_with_a_password_gets_a_third_step(make_login):
    accounts = []
    dialog = make_login(FakeAuthClient(password_needed=True), accounts.append)
    dialog._phone.set_text("+201001234567")
    dialog._send_code()
    assert pump(lambda: visible_page(dialog) == "code")
    dialog._code.set_text("12345")
    dialog._enter_code()
    assert pump(lambda: visible_page(dialog) == "password")
    dialog._password.set_text("secret")
    dialog._enter_password()
    assert pump(lambda: len(accounts) == 1)


def test_a_wrong_code_is_explained_and_can_be_corrected(make_login):
    accounts = []
    dialog = make_login(FakeAuthClient(), accounts.append)
    dialog._phone.set_text("+201001234567")
    dialog._send_code()
    assert pump(lambda: visible_page(dialog) == "code")
    dialog._code.set_text("00000")
    dialog._enter_code()
    assert pump(lambda: dialog._error.get_visible())
    assert "code is not right" in dialog._error.get_text() and accounts == [] and visible_page(dialog) == "code"
    dialog._code.set_text("12345")
    dialog._enter_code()
    assert pump(lambda: len(accounts) == 1)


def test_a_wrong_password_is_explained(make_login):
    dialog = make_login(FakeAuthClient(password_needed=True), lambda account: None)
    dialog._phone.set_text("+201001234567")
    dialog._send_code()
    assert pump(lambda: visible_page(dialog) == "code")
    dialog._code.set_text("12345")
    dialog._enter_code()
    assert pump(lambda: visible_page(dialog) == "password")
    dialog._password.set_text("wrong")
    dialog._enter_password()
    assert pump(lambda: dialog._error.get_visible()) and "password is not right" in dialog._error.get_text()


def test_empty_fields_are_asked_for_before_telegram_is_bothered(make_login):
    client = FakeAuthClient()
    dialog = make_login(client, lambda account: None)
    dialog._send_code()
    assert dialog._error.get_text() == "Enter your phone number." and client.calls == []
    dialog._show("code")
    dialog._enter_code()
    assert dialog._error.get_text() == "Enter the code Telegram sent you."
    dialog._show("password")
    dialog._enter_password()
    assert dialog._error.get_text() == "Enter the password."


def test_while_a_step_runs_the_buttons_wait_and_a_slow_answer_is_not_lost(make_login):
    client = FakeAuthClient()
    original = client.send_code_request

    async def slow(phone):
        import asyncio

        await asyncio.sleep(0.2)
        return await original(phone)

    client.send_code_request = slow
    dialog = make_login(client, lambda account: None)
    dialog._phone.set_text("+201001234567")
    dialog._send_code()
    assert not button_labelled(dialog, "Send Code").get_sensitive() and dialog._spinner.get_visible()
    assert pump(lambda: visible_page(dialog) == "code") and button_labelled(dialog, "Sign In").get_sensitive()


def test_the_phone_can_be_changed_after_asking_for_the_code(make_login):
    dialog = make_login(FakeAuthClient(), lambda account: None)
    dialog._phone.set_text("+201001234567")
    dialog._send_code()
    assert pump(lambda: visible_page(dialog) == "code")
    button_labelled(dialog, "Use Another Number").emit("clicked")
    assert visible_page(dialog) == "phone" and not dialog._error.get_visible()


# --- Preferences ---

def preferences_dialog():
    from karamws.core.history import HistoryStore
    from karamws.gui.browser_download import BrowserDownloads
    from karamws.gui.preferences import PreferencesDialog

    return PreferencesDialog(BrowserDownloads(), HistoryStore())


def test_valid_credentials_typed_in_preferences_are_saved():
    dialog = preferences_dialog()
    dialog._api_id.set_text("1234567")
    dialog._api_hash.set_text(HASH.upper())
    dialog._save_credentials()
    assert load_credentials() == Credentials(1234567, HASH)


@pytest.mark.parametrize(
    ("api_id", "api_hash", "flagged"),
    [("abc", HASH, "id"), ("123", "tooshort", "hash"), ("0", HASH, "id")],
)
def test_wrong_credentials_are_flagged_and_not_saved(api_id, api_hash, flagged):
    dialog = preferences_dialog()
    dialog._api_id.set_text(api_id)
    dialog._api_hash.set_text(api_hash)
    dialog._save_credentials()
    row = dialog._api_id if flagged == "id" else dialog._api_hash
    assert row.has_css_class("error") and load_credentials() is None
    row.set_text(row.get_text() + "1")  # typing again clears the flag
    assert not row.has_css_class("error")


def test_nothing_is_saved_until_both_the_id_and_the_hash_are_typed():
    dialog = preferences_dialog()
    dialog._api_id.set_text("1234567")
    dialog._save_credentials()
    assert not credentials_file().exists()


def test_emptying_both_fields_removes_the_saved_credentials():
    save_credentials(Credentials(42, HASH))
    dialog = preferences_dialog()
    assert dialog._api_id.get_text() == "42" and dialog._api_hash.get_text() == HASH
    dialog._api_id.set_text("")
    dialog._api_hash.set_text("")
    dialog._save_credentials()
    assert load_credentials() is None


# --- the window and its two tabs ---

@pytest.fixture
def make_window():
    created = []

    def make():
        app = Application()
        app.set_application_id(f"{APP_ID}.Test{next(_app_numbers)}")  # a bus that already has one cannot take another
        app.set_flags(Gio.ApplicationFlags.NON_UNIQUE)
        assert app.register(None)
        window = MainWindow(app)
        window.present()
        created.append(window)
        return app, window

    yield make
    for window in created:
        window.destroy()


def test_the_window_has_an_articles_tab_and_a_telegram_tab_and_opens_on_articles(make_window):
    _app, window = make_window()
    assert window._stack.get_child_by_name(ARTICLES_TAB) is window._articles
    assert window._stack.get_child_by_name(TELEGRAM_TAB) is window._telegram
    assert window.visible_tab == ARTICLES_TAB
    titles = [window._stack.get_page(child).get_title() for child in (window._articles, window._telegram)]
    assert titles == ["Articles", "Telegram"]


def test_the_tab_that_was_open_is_remembered_for_the_next_start(make_window):
    _app, window = make_window()
    window.show_tab(TELEGRAM_TAB)
    assert AppConfig.load().last_tab == TELEGRAM_TAB
    _app, again = make_window()
    assert again.visible_tab == TELEGRAM_TAB


def test_a_saved_tab_that_does_not_exist_falls_back_to_articles(make_window):
    update_saved_config(last_tab="nonsense")
    _app, window = make_window()
    assert window.visible_tab == ARTICLES_TAB


def test_using_an_entry_of_the_history_shows_the_articles_tab(make_window, tmp_path):
    _app, window = make_window()
    window.show_tab(TELEGRAM_TAB)
    entry = new_entry(("https://a.com/1", "https://b.com/2"), str(tmp_path), 2, 0, 0, "done")
    assert window._use_history_entry(entry) is True
    assert window.visible_tab == ARTICLES_TAB and window._articles._form.links == ("https://a.com/1", "https://b.com/2")


def test_the_main_menu_is_still_the_same_for_both_tabs(make_window):
    _app, window = make_window()
    header = next(walk(window, Adw.HeaderBar))
    assert isinstance(header.get_title_widget(), Adw.ViewSwitcherTitle)
    menu_buttons = list(walk(header, Gtk.MenuButton))  # the header's, not the date pickers inside the tab
    assert len(menu_buttons) == 1 and menu_buttons[0].get_menu_model().get_n_items() == 5


def test_changing_the_credentials_in_preferences_is_noticed_by_the_telegram_tab(make_window):
    _app, window = make_window()
    assert window._telegram._account_row.get_subtitle() == "Add your API ID and hash in Preferences first."
    save_credentials(Credentials(1234567, HASH))
    window.telegram_settings_changed()
    assert window._telegram._account_row.get_subtitle() == "Not signed in."


# --- the words the tab shows ---

def test_the_welcome_guide_tells_about_the_telegram_tab():
    from karamws.gui.welcome import _FEATURES

    assert [title for _icon, title, _text in _FEATURES][:2] == ["One link, one article", "Telegram channels"]


def test_what_each_event_shows_in_the_results_list():
    from karamws.gui.telegram_presentation import describe_archive_event

    saved = describe_archive_event(ArchiveEvent(EventKind.SAVED, "report.pdf", "1.5 MB"))
    failed = describe_archive_event(ArchiveEvent(EventKind.FAILED, "x.mp4", "Could not write the file: disk full"))
    notice = describe_archive_event(ArchiveEvent(EventKind.NOTICE, "Telegram asked to wait 30 seconds."))
    assert (saved.title, saved.subtitle, saved.icon_name) == ("report.pdf", "1.5 MB", "object-select-symbolic")
    assert failed.icon_name == "dialog-warning-symbolic" and "disk full" in failed.subtitle
    assert notice.title.startswith("Telegram asked to wait")
    assert describe_archive_event(ArchiveEvent(EventKind.PROGRESS)) is None  # counts only: no row


@pytest.mark.parametrize(
    ("mode", "shown"),
    [
        (SaveMode.BOTH, "Messages 40 · Texts 38 · Files 5 · Skipped 2 · Failed 1"),
        (SaveMode.TEXT, "Messages 40 · Texts 38"),
        (SaveMode.FILES, "Messages 40 · Files 5 · Skipped 2 · Failed 1"),
    ],
)
def test_the_counts_name_only_what_the_mode_saves(mode, shown):
    from karamws.gui.telegram_presentation import summarize_stats

    assert summarize_stats(ArchiveStats(messages=40, texts=38, files=5, skipped=2, failed=1), mode) == shown


def test_how_a_run_ended_is_told_in_one_line_and_in_the_notification():
    from karamws.gui.telegram_presentation import finish_headline, finish_notification
    from karamws.telegram import ArchiveResult, Outcome

    stats = ArchiveStats(messages=3, texts=3)
    done = ArchiveResult(Outcome.DONE, stats)
    stopped = ArchiveResult(Outcome.STOPPED, stats)
    failed = ArchiveResult(Outcome.FAILED, stats, "Could not reach Telegram. Check the internet connection.")
    assert [finish_headline(result) for result in (done, stopped)] == ["Done", "Stopped"]
    assert finish_headline(failed) == "Stopped by an error: Could not reach Telegram. Check the internet connection."
    assert finish_notification(done, SaveMode.TEXT) == ("KaramWS: Done", "Messages 3 · Texts 3")
