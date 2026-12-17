"""应用主体：单实例、自动保存、窗口管理、托盘（可选）、开机启动。"""
from __future__ import annotations

import os
import signal
import sys
import time
from pathlib import Path

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk  # noqa: E402

from .manager import ManagerWindow  # noqa: E402
from .note_window import NoteWindow, clamp_to_screen  # noqa: E402
from .store import DEFAULT_HEIGHT, DEFAULT_WIDTH, PALETTE, Note, Store  # noqa: E402

AppIndicator = None
for _ns in ("AyatanaAppIndicator3", "AppIndicator3"):
    try:
        gi.require_version(_ns, "0.1")
        AppIndicator = __import__("gi.repository", fromlist=[_ns]).__dict__[_ns]
        break
    except (ValueError, ImportError, KeyError):
        continue

APP_ID = "io.github.ziyuan.StickyNotes"
PROJECT_DIR = Path(__file__).resolve().parent.parent
ICON_PATH = PROJECT_DIR / "data" / "sticky-notes.svg"
SAVE_DELAY_MS = 400


def autostart_path() -> Path:
    if sys.platform == "win32":
        return Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs/Startup/StickyNotes.cmd"
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return Path(base) / "autostart" / "sticky-notes.desktop"


def launch_command() -> str:
    installed = Path.home() / ".local" / "bin" / "sticky-notes"
    if installed.exists():
        return str(installed)
    return f'"{sys.executable}" "{PROJECT_DIR / "run.py"}"'


def build_css() -> bytes:
    css = ["""
    .note-frame { border: 1px solid rgba(0,0,0,0.20); }
    .note-header { border-radius: 6px; padding: 1px 2px; }
    .note-header button {
        background: none; background-image: none; border: none; box-shadow: none;
        min-height: 22px; min-width: 22px; padding: 1px 3px; border-radius: 5px;
        color: rgba(0,0,0,0.50); -gtk-icon-shadow: none; text-shadow: none;
    }
    .note-header button:hover { background-color: rgba(0,0,0,0.09); color: rgba(0,0,0,0.85); }
    .note-header button:checked { background-color: rgba(0,0,0,0.16); color: rgba(0,0,0,0.90); }
    .note-frame scrolledwindow, .note-frame viewport { background: transparent; border: none; }
    .note-text, .note-text text {
        background-color: transparent; color: #33302a; caret-color: #33302a;
        font-family: "Noto Sans CJK SC", "Noto Sans SC", "WenQuanYi Micro Hei", sans-serif;
        font-size: 12pt;
    }
    .note-text text selection { background-color: rgba(0,0,0,0.18); color: #000; }
    .note-grip { color: rgba(0,0,0,0.28); font-size: 8pt; }
    .manager-subtitle { font-size: 9pt; }
    popover.background.selection-toolbar {
        background-color: #2f2f33;
        border: 1px solid rgba(255,255,255,0.14);
        border-radius: 8px;
        padding: 3px 4px;
        box-shadow: 0 4px 12px rgba(0,0,0,0.26);
    }
    popover.background.selection-toolbar button {
        background: none; background-image: none; border: none; box-shadow: none;
        border-radius: 5px; min-height: 24px; min-width: 24px; padding: 2px 7px;
        color: #f3f3f5; text-shadow: none; -gtk-icon-shadow: none;
        font-family: "Noto Sans CJK SC", "Noto Sans SC", "WenQuanYi Micro Hei", sans-serif;
        font-size: 9.5pt;
    }
    popover.background.selection-toolbar button:hover {
        background-color: rgba(255,255,255,0.14); color: #ffffff;
    }
    popover.background.selection-toolbar button:checked {
        background-color: rgba(255,255,255,0.24); color: #ffe082;
    }
    popover.background.selection-toolbar separator {
        background-color: rgba(255,255,255,0.18); margin: 4px 2px;
    }
    """]
    for cid, (_name, bg, hdr) in PALETTE.items():
        css.append(f"window.color-{cid}, .color-{cid} .note-frame {{ background-color: {bg}; }}\n"
                   f".color-{cid} .note-header {{ background-color: {hdr}; }}\n")
    return "".join(css).encode()


class StickyApp(Gtk.Application):
    def __init__(self, data_dir: str | None = None, app_id: str | None = None):
        super().__init__(application_id=app_id or os.environ.get("STICKY_NOTES_APP_ID", APP_ID),
                         flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        self.store = Store(data_dir)
        self.windows: dict[str, NoteWindow] = {}
        self.manager: ManagerWindow | None = None
        self.indicator = None
        self._save_id = 0
        self._refresh_id = 0
        self._started = False
        self._quitting = False

    # ---------- 生命周期 ----------
    def do_startup(self):
        Gtk.Application.do_startup(self)
        provider = Gtk.CssProvider()
        provider.load_from_data(build_css())
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), provider,
                                                 Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        if ICON_PATH.exists():
            Gtk.Window.set_default_icon_from_file(str(ICON_PATH))
        self.store.load()
        self.hold()  # 所有窗口都隐藏时程序也继续运行
        for sig in (() if sys.platform == "win32" else (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)):
            GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig, self._on_signal)
        self._setup_indicator()

    def do_command_line(self, cmdline):
        args = cmdline.get_arguments()[1:]
        if not self._started:
            self._started = True
            self._initial_show(args)
        elif "--new" in args:
            self.new_note()
        else:  # 再次启动：打开管理器，方便找回隐藏的便签
            self.show_manager()
        return 0

    def _initial_show(self, args: list[str]) -> None:
        visible = [n for n in self.store.active() if n.visible]
        for n in visible:
            self._window_for(n).show_note()
        if "--new" in args:
            self.new_note()
        elif "--manager" in args:
            self.show_manager()
        elif not visible and "--autostart" not in args:
            if self.store.active():
                self.show_manager()
            else:
                self.new_note()
        if self.store.load_warning:
            dlg = Gtk.MessageDialog(message_type=Gtk.MessageType.WARNING, buttons=Gtk.ButtonsType.OK,
                                    text="便签数据提示")
            dlg.format_secondary_text(self.store.load_warning)
            dlg.run()
            dlg.destroy()
            self.store.load_warning = None

    def _on_signal(self):
        self.quit_app()
        return GLib.SOURCE_REMOVE

    def quit_app(self) -> None:
        if self._quitting:
            return
        self._quitting = True
        self.flush_save()
        for w in list(self.windows.values()):
            w.destroy()
        self.windows.clear()
        if self.manager:
            self.manager.destroy()
        self.release()
        self.quit()

    def do_shutdown(self):
        self.flush_save()
        Gtk.Application.do_shutdown(self)

    # ---------- 保存 ----------
    def schedule_save(self) -> None:
        if self._save_id:
            GLib.source_remove(self._save_id)
        self._save_id = GLib.timeout_add(SAVE_DELAY_MS, self._do_save)

    def _do_save(self):
        self._save_id = 0
        try:
            self.store.save()
        except OSError as e:
            print(f"[sticky-notes] 保存失败: {e}", file=sys.stderr)
        return GLib.SOURCE_REMOVE

    def flush_save(self) -> None:
        if self._save_id:
            GLib.source_remove(self._save_id)
            self._save_id = 0
        self._do_save()

    def schedule_refresh(self) -> None:
        if self.manager and not self._refresh_id:
            self._refresh_id = GLib.timeout_add(250, self._do_refresh)

    def _do_refresh(self):
        self._refresh_id = 0
        if self.manager:
            self.manager.refresh()
        return GLib.SOURCE_REMOVE

    # ---------- 便签操作 ----------
    def _window_for(self, note: Note) -> NoteWindow:
        win = self.windows.get(note.id)
        if win is None:
            win = NoteWindow(self, note)
            self.windows[note.id] = win
        return win

    def _new_position(self, near: NoteWindow | None, w: int, h: int) -> tuple[int, int]:
        if near is not None and near.note.x is not None:
            x, y = near.note.x + 32, near.note.y + 32
        else:
            display = Gdk.Display.get_default()
            mon = display.get_primary_monitor() or display.get_monitor(0)
            wa = mon.get_workarea()
            step = 28 * (len([n for n in self.store.active() if n.visible]) % 8)
            x = wa.x + wa.width - w - 80 - step
            y = wa.y + 60 + step
        x, y, _w, _h = clamp_to_screen(x, y, w, h)
        return x, y

    def new_note(self, near: NoteWindow | None = None) -> Note:
        color = near.note.color if near else self.store.settings.get("last_color", "yellow")
        w = near.note.width if near else DEFAULT_WIDTH
        h = near.note.height if near else DEFAULT_HEIGHT
        x, y = self._new_position(near, w, h)
        note = self.store.add(Note(color=color, x=x, y=y, width=w, height=h))
        self._window_for(note).show_note(focus=True)
        self.schedule_save()
        self.schedule_refresh()
        return note

    def note_text_changed(self, note: Note, text: str,
                          formats: dict[str, list[list[int]]] | None = None) -> None:
        note.text = text
        if formats is not None:
            note.formats = formats
        note.updated = time.time()
        self.schedule_save()
        self.schedule_refresh()

    def show_note(self, note: Note) -> None:
        note.visible = True
        self._window_for(note).show_note(focus=True)
        self.schedule_save()
        self.schedule_refresh()

    def hide_note(self, note: Note) -> None:
        win = self.windows.get(note.id)
        if win:
            win.hide()
        note.visible = False
        self.schedule_save()
        self.schedule_refresh()

    def show_all_notes(self) -> None:
        for n in self.store.active():
            n.visible = True
            self._window_for(n).show_note()
        self.schedule_save()
        self.schedule_refresh()

    def hide_all_notes(self) -> None:
        for n in self.store.active():
            self.hide_note(n)

    def delete_note(self, note: Note) -> None:
        win = self.windows.pop(note.id, None)
        if win:
            win.destroy()
        self.store.delete(note)
        self.schedule_save()
        self.schedule_refresh()

    def restore_note(self, note: Note) -> None:
        self.store.restore(note)
        self._window_for(note).show_note(focus=True)
        self.schedule_save()
        self.schedule_refresh()

    def purge_note(self, note: Note) -> None:
        self.store.purge(note)
        self.schedule_save()
        self.schedule_refresh()

    def empty_trash(self) -> None:
        self.store.empty_trash()
        self.schedule_save()
        self.schedule_refresh()

    def set_color(self, note: Note, color: str) -> None:
        note.color = color
        self.store.settings["last_color"] = color
        win = self.windows.get(note.id)
        if win:
            win.apply_color()
        self.schedule_save()
        self.schedule_refresh()

    def set_pinned(self, note: Note, pinned: bool) -> None:
        if note.pinned == pinned:
            return
        note.pinned = pinned
        win = self.windows.get(note.id)
        if win:
            win.set_pinned_ui(pinned)
        self.schedule_save()
        self.schedule_refresh()

    # ---------- 管理器 / 托盘 / 开机启动 ----------
    def show_manager(self) -> None:
        if self.manager is None:
            self.manager = ManagerWindow(self)
        self.manager.refresh()
        self.manager.show_all()
        self.manager.present()

    def _setup_indicator(self) -> None:
        if AppIndicator is None:
            return
        try:
            ind = AppIndicator.Indicator.new("sticky-notes", "accessories-text-editor",
                                             AppIndicator.IndicatorCategory.APPLICATION_STATUS)
            if ICON_PATH.exists():
                ind.set_icon_full(str(ICON_PATH), "便签")
            ind.set_status(AppIndicator.IndicatorStatus.ACTIVE)
            menu = Gtk.Menu()
            for label, cb in (("新建便签", self.new_note), ("便签管理器", self.show_manager),
                              ("显示全部便签", self.show_all_notes), ("隐藏全部便签", self.hide_all_notes),
                              (None, None), ("退出", self.quit_app)):
                item = Gtk.SeparatorMenuItem() if label is None else Gtk.MenuItem(label=label)
                if cb:
                    item.connect("activate", lambda i, c=cb: c())
                menu.append(item)
            menu.show_all()
            ind.set_menu(menu)
            self.indicator = (ind, menu)
        except Exception as e:  # 托盘只是锦上添花，失败不影响使用
            print(f"[sticky-notes] 托盘不可用: {e}", file=sys.stderr)

    @staticmethod
    def autostart_enabled() -> bool:
        return autostart_path().exists()

    @staticmethod
    def set_autostart(enabled: bool) -> None:
        path = autostart_path()
        if enabled and sys.platform == "win32":
            path.parent.mkdir(parents=True, exist_ok=True)
            launcher = str(PROJECT_DIR / "StickyNotes.cmd").replace("%", "%%")
            path.write_text(f'@echo off\nchcp 65001 >nul\n"{launcher}" --autostart\n', encoding="utf-8")
            return
        if enabled:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                "[Desktop Entry]\nType=Application\nName=便签\nComment=桌面便签\n"
                f"Exec={launch_command()} --autostart\nIcon={ICON_PATH}\n"
                "X-GNOME-Autostart-enabled=true\nX-GNOME-Autostart-Delay=3\n",
                encoding="utf-8")
        else:
            path.unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    GLib.set_prgname("sticky-notes")
    GLib.set_application_name("便签")
    app = StickyApp()
    return app.run(argv if argv is not None else sys.argv)
