"""便签管理器：查看全部便签、找回隐藏的便签、恢复已删除的便签。"""
from __future__ import annotations

from datetime import datetime, timedelta

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gtk, Pango  # noqa: E402

from .store import PALETTE, Note  # noqa: E402


def fmt_time(ts: float) -> str:
    dt = datetime.fromtimestamp(ts)
    today = datetime.now().date()
    if dt.date() == today:
        return f"今天 {dt:%H:%M}"
    if dt.date() == today - timedelta(days=1):
        return f"昨天 {dt:%H:%M}"
    if dt.year == today.year:
        return f"{dt.month}月{dt.day}日 {dt:%H:%M}"
    return f"{dt:%Y-%m-%d %H:%M}"


def color_dot(color: str) -> Gtk.Label:
    """用彩色圆点字符表示便签颜色（不依赖 python3-gi-cairo）。"""
    rgba = Gdk.RGBA()
    rgba.parse(PALETTE.get(color, PALETTE["yellow"])[2])
    # 比标题栏颜色再深一些，在白色背景上更醒目
    r, g, b = (int(c * 255 * 0.85) for c in (rgba.red, rgba.green, rgba.blue))
    label = Gtk.Label()
    label.set_markup(f'<span foreground="#{r:02x}{g:02x}{b:02x}" size="x-large">●</span>')
    label.set_valign(Gtk.Align.CENTER)
    return label


class ManagerWindow(Gtk.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="便签管理器")
        self.app = app
        self.set_default_size(460, 560)
        self.connect("delete-event", lambda *a: self.hide() or True)

        hb = Gtk.HeaderBar()
        hb.set_show_close_button(True)
        btn_new = Gtk.Button.new_from_icon_name("list-add-symbolic", Gtk.IconSize.BUTTON)
        btn_new.set_tooltip_text("新建便签")
        btn_new.connect("clicked", lambda b: self.app.new_note())
        hb.pack_start(btn_new)
        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        hb.set_custom_title(Gtk.StackSwitcher(stack=self.stack))
        self.set_titlebar(hb)

        # 便签页
        self.notes_list, notes_page = self._list_page("还没有便签\n点击左上角 ＋ 新建一张")
        bar = Gtk.ActionBar()
        b_show = Gtk.Button(label="全部显示")
        b_show.connect("clicked", lambda b: self.app.show_all_notes())
        b_hide = Gtk.Button(label="全部隐藏")
        b_hide.connect("clicked", lambda b: self.app.hide_all_notes())
        bar.pack_start(b_show)
        bar.pack_start(b_hide)
        b_quit = Gtk.Button(label="退出程序")
        b_quit.set_tooltip_text("关闭所有便签窗口并退出（内容已自动保存）")
        b_quit.connect("clicked", lambda b: self.app.quit_app())
        bar.pack_end(b_quit)
        self.chk_autostart = Gtk.CheckButton(label="开机启动")
        self.chk_autostart.set_active(self.app.autostart_enabled())
        self.chk_autostart.connect("toggled", lambda c: self.app.set_autostart(c.get_active()))
        bar.pack_end(self.chk_autostart)
        notes_page.pack_end(bar, False, False, 0)
        self.stack.add_titled(notes_page, "notes", "便签")

        # 废纸篓页
        self.trash_list, trash_page = self._list_page("废纸篓是空的")
        tbar = Gtk.ActionBar()
        self.b_empty = Gtk.Button(label="清空废纸篓")
        self.b_empty.get_style_context().add_class("destructive-action")
        self.b_empty.connect("clicked", self._on_empty_trash)
        tbar.pack_end(self.b_empty)
        tip = Gtk.Label(label="删除的便签会保留在这里，直到你清空")
        tip.get_style_context().add_class("dim-label")
        tbar.pack_start(tip)
        trash_page.pack_end(tbar, False, False, 0)
        self.stack.add_titled(trash_page, "trash", "废纸篓")
        self.add(self.stack)

        self.refresh()

    def _list_page(self, placeholder: str):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        sw = Gtk.ScrolledWindow()
        sw.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        lb = Gtk.ListBox()
        lb.set_selection_mode(Gtk.SelectionMode.NONE)
        ph = Gtk.Label(label=placeholder)
        ph.set_justify(Gtk.Justification.CENTER)
        ph.get_style_context().add_class("dim-label")
        ph.show()
        lb.set_placeholder(ph)
        lb.connect("row-activated", self._on_row_activated)
        sw.add(lb)
        page.pack_start(sw, True, True, 0)
        return lb, page

    # ---------- 刷新 ----------
    def refresh(self) -> None:
        for lb in (self.notes_list, self.trash_list):
            for child in lb.get_children():
                lb.remove(child)
        active = sorted(self.app.store.active(), key=lambda n: n.updated, reverse=True)
        trashed = sorted(self.app.store.trashed(), key=lambda n: n.deleted_at or 0, reverse=True)
        for n in active:
            self.notes_list.add(self._row(n, trash=False))
        for n in trashed:
            self.trash_list.add(self._row(n, trash=True))
        self.stack.child_set_property(self.stack.get_child_by_name("notes"), "title",
                                      f"便签 ({len(active)})")
        self.stack.child_set_property(self.stack.get_child_by_name("trash"), "title",
                                      f"废纸篓 ({len(trashed)})")
        self.b_empty.set_sensitive(bool(trashed))
        self.notes_list.show_all()
        self.trash_list.show_all()

    def _row(self, note: Note, trash: bool) -> Gtk.ListBoxRow:
        row = Gtk.ListBoxRow()
        row.note_id = note.id
        row.set_activatable(not trash)
        box = Gtk.Box(spacing=12)
        for side in ("top", "bottom"):
            getattr(box, f"set_margin_{side}")(8)
        box.set_margin_start(12)
        box.set_margin_end(8)
        box.pack_start(color_dot(note.color), False, False, 0)

        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        title = Gtk.Label(label=note.title(), xalign=0)
        title.set_ellipsize(Pango.EllipsizeMode.END)
        title.set_max_width_chars(28)
        if not trash and not note.visible:
            title.get_style_context().add_class("dim-label")
        if trash:
            sub = f"删除于 {fmt_time(note.deleted_at or note.updated)}"
        else:
            parts = [fmt_time(note.updated), "显示中" if note.visible else "已隐藏"]
            if note.pinned:
                parts.append("置顶")
            sub = " · ".join(parts)
        subtitle = Gtk.Label(label=sub, xalign=0)
        subtitle.get_style_context().add_class("dim-label")
        subtitle.get_style_context().add_class("manager-subtitle")
        texts.pack_start(title, False, False, 0)
        texts.pack_start(subtitle, False, False, 0)
        box.pack_start(texts, True, True, 0)

        def btn(label=None, icon=None, tooltip=None, cb=None, style=None):
            b = Gtk.Button.new_from_icon_name(icon, Gtk.IconSize.BUTTON) if icon else Gtk.Button(label=label)
            b.set_valign(Gtk.Align.CENTER)
            if tooltip:
                b.set_tooltip_text(tooltip)
            if style:
                b.get_style_context().add_class(style)
            b.connect("clicked", lambda _b: cb())
            box.pack_end(b, False, False, 0)

        if trash:
            btn(label="永久删除", style="destructive-action", cb=lambda: self._confirm_purge(note))
            btn(label="恢复", cb=lambda: self.app.restore_note(note))
        else:
            btn(icon="user-trash-symbolic", tooltip="删除（移入废纸篓）",
                cb=lambda: self.app.delete_note(note))
            if note.visible:
                btn(label="隐藏", cb=lambda: self.app.hide_note(note))
            else:
                btn(label="显示", style="suggested-action", cb=lambda: self.app.show_note(note))
        row.add(box)
        return row

    def _on_row_activated(self, lb, row):
        note = self.app.store.get(getattr(row, "note_id", ""))
        if note and not note.deleted:
            self.app.show_note(note)

    # ---------- 确认对话框 ----------
    def _confirm(self, text: str, secondary: str) -> bool:
        dlg = Gtk.MessageDialog(transient_for=self, modal=True, message_type=Gtk.MessageType.WARNING,
                                buttons=Gtk.ButtonsType.NONE, text=text)
        dlg.format_secondary_text(secondary)
        dlg.add_button("取消", Gtk.ResponseType.CANCEL)
        ok = dlg.add_button("删除", Gtk.ResponseType.OK)
        ok.get_style_context().add_class("destructive-action")
        resp = dlg.run()
        dlg.destroy()
        return resp == Gtk.ResponseType.OK

    def _confirm_purge(self, note: Note) -> None:
        if self._confirm("永久删除这张便签？", f"“{note.title()}”将无法恢复。"):
            self.app.purge_note(note)

    def _on_empty_trash(self, *args) -> None:
        n = len(self.app.store.trashed())
        if n and self._confirm("清空废纸篓？", f"{n} 张便签将被永久删除，无法恢复。"):
            self.app.empty_trash()
