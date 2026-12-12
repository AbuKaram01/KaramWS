# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The main window: the header with its tab switcher and menu, and the two tabs (Articles and Telegram)."""

from gi.repository import Adw, Gio, GObject, Gtk

from .. import winsupport
from ..config import AppConfig, update_saved_config
from ..core.history import HistoryEntry, TelegramHistoryEntry
from .history_dialog import HistoryDialog
from .tabs.articles_tab import ArticlesTab
from .tabs.base import Host
from .tabs.telegram_tab import TelegramTab

_WINDOW_WIDTH = 560
_WINDOW_HEIGHT = 780
_NOTIFICATION_ID = "job-finished"

ARTICLES_TAB = "articles"
TELEGRAM_TAB = "telegram"

# The entries of the header-bar menu as (label, application action). The application defines the actions.
_MENU_ITEMS = [
    ("History", "app.history"),
    ("Preferences", "app.preferences"),
    ("Welcome Guide", "app.welcome"),
    ("About", "app.about"),
    ("Quit", "app.quit"),
]


class MainWindow(Adw.ApplicationWindow):
    def __init__(self, application: Adw.Application):
        super().__init__(
            application=application,
            title="KaramWS",
            default_width=_WINDOW_WIDTH,
            default_height=_WINDOW_HEIGHT,
        )
        self._history_dialog: HistoryDialog | None = None

        host = Host(self.show_toast, self._notify_finished, self._open_folder)
        self._articles = ArticlesTab(host, application.history, self._refresh_history_dialog)
        self._telegram = TelegramTab(
            host, history=application.history, on_history_recorded=self._refresh_history_dialog,
        )

        self._stack = Adw.ViewStack()
        self._stack.add_titled_with_icon(self._articles, ARTICLES_TAB, "Articles", "text-x-generic-symbolic")
        self._stack.add_titled_with_icon(self._telegram, TELEGRAM_TAB, "Telegram", "mail-send-symbolic")
        saved_tab = AppConfig.load().last_tab
        self._stack.set_visible_child_name(saved_tab if saved_tab in (ARTICLES_TAB, TELEGRAM_TAB) else ARTICLES_TAB)
        self._stack.connect("notify::visible-child-name", self._on_tab_changed)

        self._toasts = Adw.ToastOverlay(child=self._build_layout())
        self.set_content(self._toasts)
        self.connect("close-request", self._on_close_request)
        # GTK 4 has no icon API on Windows: the title bar and the taskbar get the icon of the program otherwise.
        self.connect("map", lambda *_: winsupport.apply_icon_to_own_windows())

    # --- Building ---

    def _build_layout(self) -> Adw.ToolbarView:
        switcher_title = Adw.ViewSwitcherTitle(stack=self._stack, title="KaramWS")
        header = self._build_header(switcher_title)
        # On a narrow window the switcher leaves the header and takes a bar at the bottom.
        switcher_bar = Adw.ViewSwitcherBar(stack=self._stack)
        switcher_title.bind_property("title-visible", switcher_bar, "reveal", GObject.BindingFlags.SYNC_CREATE)
        view = Adw.ToolbarView(content=self._stack)
        view.add_top_bar(header)
        view.add_bottom_bar(switcher_bar)
        return view

    @staticmethod
    def _build_header(switcher_title: Adw.ViewSwitcherTitle) -> Adw.HeaderBar:
        menu = Gio.Menu()
        for label, action in _MENU_ITEMS:
            menu.append(label, action)
        menu_button = Gtk.MenuButton(icon_name="open-menu-symbolic", tooltip_text="Main Menu", primary=True)
        menu_button.set_menu_model(menu)
        header = Adw.HeaderBar(title_widget=switcher_title)
        header.pack_end(menu_button)
        return header

    # --- Used by the application's menu actions ---

    @property
    def visible_tab(self) -> str:
        return self._stack.get_visible_child_name()

    def show_tab(self, name: str) -> None:
        self._stack.set_visible_child_name(name)

    def show_toast(self, message: str) -> None:
        self._toasts.add_toast(Adw.Toast(title=message))

    def show_history(self) -> None:
        """Open the history of finished jobs (the one already open stays)."""
        if self._history_dialog is None:
            dialog = HistoryDialog(self.get_application().history, self._use_history_entry, self._open_folder)
            dialog.connect("closed", lambda _dialog: setattr(self, "_history_dialog", None))
            self._history_dialog = dialog
            dialog.present(self)

    def telegram_settings_changed(self) -> None:
        """Preferences may have changed the API ID and hash: the Telegram tab looks again at who is signed in."""
        self._telegram.refresh_account()

    # --- Tabs ---

    def _on_tab_changed(self, *_args) -> None:
        name = self.visible_tab
        update_saved_config(last_tab=name)
        if name == TELEGRAM_TAB:
            self._telegram.refresh_account()

    def _use_history_entry(self, entry: HistoryEntry | TelegramHistoryEntry) -> bool:
        """Put an entry of the history back where it came from (and show that tab): the links in the Articles tab,
        a channel as one to add or edit in the Telegram tab."""
        if isinstance(entry, TelegramHistoryEntry):
            if not self._telegram.use_history_entry(entry):
                return False
            self.show_tab(TELEGRAM_TAB)
            return True
        if not self._articles.use_history_entry(entry):
            return False
        self.show_tab(ARTICLES_TAB)
        return True

    def _refresh_history_dialog(self) -> None:
        if self._history_dialog is not None:
            self._history_dialog.refresh()

    # --- Telling the user ---

    def _notify_finished(self, title: str, body: str) -> None:
        """Tell the user, with a desktop notification, that the job ended while the window is not in front."""
        if self.is_active():
            return
        # GLib has no notification backend on Windows, so a Windows toast is used there.
        if winsupport.send_toast(title, body):
            return
        notification = Gio.Notification.new(title)
        notification.set_body(body)
        # Clicking the notification brings the window forward.
        notification.set_default_action("app.show-window")
        self.get_application().send_notification(_NOTIFICATION_ID, notification)

    def _open_folder(self, folder: str) -> None:
        Gtk.FileLauncher.new(Gio.File.new_for_path(folder)).launch(self, None, None)

    def _on_close_request(self, _window: Gtk.Window) -> bool:
        self._articles.cancel()
        self._telegram.cancel()
        return False
