"""单张便签窗口：无边框、可拖动、可调整大小、可置顶、自带撤销与选中格式工具栏。"""
from __future__ import annotations

import time

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk, Pango  # noqa: E402

from .store import (  # noqa: E402
    COLORS,
    FORMAT_TAGS,
    MIN_HEIGHT,
    MIN_WIDTH,
    PALETTE,
    Note,
    copy_formats,
    normalize_formats,
)

BORDER = 5          # 窗口四周可用于调整大小的边距
CORNER = 16         # 角落区域大小
UNDO_GAP = 1.0      # 停顿超过这么多秒，下一次输入记为新的撤销步骤
UNDO_LIMIT = 200

_EDGE_CURSORS = {
    Gdk.WindowEdge.NORTH_WEST: "nw-resize", Gdk.WindowEdge.NORTH: "n-resize",
    Gdk.WindowEdge.NORTH_EAST: "ne-resize", Gdk.WindowEdge.WEST: "w-resize",
    Gdk.WindowEdge.EAST: "e-resize", Gdk.WindowEdge.SOUTH_WEST: "sw-resize",
    Gdk.WindowEdge.SOUTH: "s-resize", Gdk.WindowEdge.SOUTH_EAST: "se-resize",
}


def icon_button(icon: str, tooltip: str, toggle: bool = False) -> Gtk.Button:
    btn = Gtk.ToggleButton() if toggle else Gtk.Button()
    btn.set_image(Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.MENU))
    btn.set_relief(Gtk.ReliefStyle.NONE)
    btn.set_can_focus(False)          # 点按钮不抢走文字输入焦点
    btn.set_tooltip_text(tooltip)
    btn.set_valign(Gtk.Align.CENTER)
    return btn


def clamp_to_screen(x: int, y: int, w: int, h: int) -> tuple[int, int, int, int]:
    """确保窗口落在某个显示器的工作区内（换显示器 / 分辨率变化后仍能找到便签）。"""
    display = Gdk.Display.get_default()
    if display is None:
        return x, y, w, h
    mon = display.get_monitor_at_point(x + w // 2, y + min(h, 40) // 2)
    if mon is None:
        return x, y, w, h
    wa = mon.get_workarea()
    w = max(MIN_WIDTH, min(w, wa.width))
    h = max(MIN_HEIGHT, min(h, wa.height))
    x = min(max(x, wa.x), wa.x + wa.width - w)
    y = min(max(y, wa.y), wa.y + wa.height - h)
    return x, y, w, h


class NoteWindow(Gtk.Window):
    def __init__(self, app, note: Note):
        super().__init__(title="便签")
        if isinstance(app, Gtk.Application):
            self.set_application(app)
        self.app = app
        self.note = note
        self._color_class: str | None = None
        self._menu: Gtk.Menu | None = None
        self._undo: list[tuple[str, dict[str, list[list[int]]]]] = []
        self._redo: list[tuple[str, dict[str, list[list[int]]]]] = []
        self._last_edit = 0.0
        self._restoring = False
        self._prev_state: tuple[str, dict[str, list[list[int]]]] = (
            note.text, copy_formats(note.formats)
        )
        self._mouse_selecting = False
        self._syncing_toolbar = False
        self._sel_update_id = 0

        self.set_decorated(False)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_default_size(note.width, note.height)
        self.get_style_context().add_class("note-window")
        self.connect("delete-event", self._on_delete_event)
        self.connect("configure-event", self._on_configure)
        self.connect("key-press-event", self._on_key)
        self.connect("notify::is-active", self._on_active_changed)
        self.connect("hide", lambda *a: self._hide_selection_toolbar())
        self.connect("destroy", self._on_destroy)

        # 外层 EventBox：四周 BORDER 像素用于调整大小
        frame = Gtk.EventBox()
        frame.get_style_context().add_class("note-frame")
        frame.add_events(Gdk.EventMask.POINTER_MOTION_MASK | Gdk.EventMask.BUTTON_PRESS_MASK
                         | Gdk.EventMask.LEAVE_NOTIFY_MASK)
        frame.connect("motion-notify-event", self._on_frame_motion)
        frame.connect("button-press-event", self._on_frame_press)
        frame.connect("leave-notify-event", lambda w, e: self._set_cursor(w, None))
        self.add(frame)

        vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        for side in ("top", "bottom", "start", "end"):
            getattr(vbox, f"set_margin_{side}")(BORDER)
        frame.add(vbox)

        # 标题栏：拖动区域 + 按钮
        header = Gtk.EventBox()
        header.get_style_context().add_class("note-header")
        header.connect("button-press-event", self._on_header_press)
        hbox = Gtk.Box(spacing=2)
        header.add(hbox)

        btn_new = icon_button("list-add-symbolic", "新建便签 (Ctrl+N)")
        btn_new.connect("clicked", lambda b: self.app.new_note(near=self))
        hbox.pack_start(btn_new, False, False, 0)
        hbox.pack_start(Gtk.Box(), True, True, 0)  # 空白处用于拖动

        self.btn_pin = icon_button("view-pin-symbolic", "置顶显示", toggle=True)
        self.btn_pin.set_active(note.pinned)
        self.btn_pin.connect("toggled", lambda b: self.app.set_pinned(self.note, b.get_active()))
        hbox.pack_start(self.btn_pin, False, False, 0)

        self.btn_menu = icon_button("view-more-symbolic", "更多操作")
        self.btn_menu.connect("clicked", lambda b: self._popup_menu(None))
        hbox.pack_start(self.btn_menu, False, False, 0)

        btn_close = icon_button("window-close-symbolic", "隐藏便签 (Ctrl+W)\n可在便签管理器中找回")
        btn_close.connect("clicked", lambda b: self.app.hide_note(self.note))
        hbox.pack_start(btn_close, False, False, 0)
        vbox.pack_start(header, False, False, 0)

        # 正文
        sw = Gtk.ScrolledWindow()
        sw.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.view = Gtk.TextView()
        self.view.get_style_context().add_class("note-text")
        self.view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.view.set_left_margin(8)
        self.view.set_right_margin(8)
        self.view.set_top_margin(6)
        self.view.set_bottom_margin(6)
        self.view.set_pixels_inside_wrap(2)
        self.view.set_pixels_below_lines(3)
        self.buffer = self.view.get_buffer()
        self._tags = {
            "bold": self.buffer.create_tag("bold", weight=Pango.Weight.BOLD),
            "strike": self.buffer.create_tag("strike", strikethrough=True),
        }
        self.buffer.set_text(note.text)
        self._apply_formats(note.formats)
        self.buffer.place_cursor(self.buffer.get_end_iter())
        self.buffer.connect("changed", self._on_changed)
        self.buffer.connect("notify::has-selection", self._on_selection_changed)
        self.buffer.connect("mark-set", self._on_mark_set)
        self.view.connect("button-press-event", self._on_view_button_press)
        self.view.connect("button-release-event", self._on_view_button_release)
        self.view.connect("focus-out-event", self._on_view_focus_out)
        self.view.connect("populate-popup", lambda *a: self._hide_selection_toolbar())
        sw.add(self.view)
        sw.get_vadjustment().connect("value-changed", self._on_scroll_changed)
        vbox.pack_start(sw, True, True, 0)

        # 选中文字后弹出的浮动格式选框（加粗 / 划去）
        self._build_selection_toolbar()

        # 底部：右下角调整大小手柄
        footer = Gtk.Box()
        grip = Gtk.EventBox()
        grip.set_size_request(16, 14)
        grip.set_tooltip_text("拖动调整大小")
        grip.add(Gtk.Label(label="◢"))
        grip.get_style_context().add_class("note-grip")
        grip.connect("realize", lambda w: self._set_cursor(w, "se-resize"))
        grip.connect("button-press-event", self._on_grip_press)
        footer.pack_end(grip, False, False, 0)
        vbox.pack_start(footer, False, False, 0)

        self.apply_color()

    # ---------- 外观 ----------
    def apply_color(self) -> None:
        ctx = self.get_style_context()
        if self._color_class:
            ctx.remove_class(self._color_class)
        self._color_class = f"color-{self.note.color}"
        ctx.add_class(self._color_class)

    def set_pinned_ui(self, pinned: bool) -> None:
        if self.btn_pin.get_active() != pinned:
            self.btn_pin.set_active(pinned)
        self.set_keep_above(pinned)

    def show_note(self, focus: bool = False) -> None:
        n = self.note
        if n.x is not None and n.y is not None:
            x, y, w, h = clamp_to_screen(n.x, n.y, n.width, n.height)
            self.resize(w, h)
            self.move(x, y)
        self.show_all()
        self.set_keep_above(n.pinned)
        self.present()
        if focus:
            self.view.grab_focus()

    # ---------- 拖动 / 调整大小 ----------
    def _set_cursor(self, widget: Gtk.Widget, name: str | None) -> bool:
        win = widget.get_window()
        if win is not None:
            win.set_cursor(Gdk.Cursor.new_from_name(widget.get_display(), name) if name else None)
        return False

    def _edge_at(self, widget: Gtk.Widget, x: float, y: float):
        a = widget.get_allocation()
        left, right = x < CORNER, x > a.width - CORNER
        top, bottom = y < CORNER, y > a.height - CORNER
        on_l, on_r = x <= BORDER, x >= a.width - BORDER
        on_t, on_b = y <= BORDER, y >= a.height - BORDER
        if (on_t and left) or (on_l and top):
            return Gdk.WindowEdge.NORTH_WEST
        if (on_t and right) or (on_r and top):
            return Gdk.WindowEdge.NORTH_EAST
        if (on_b and left) or (on_l and bottom):
            return Gdk.WindowEdge.SOUTH_WEST
        if (on_b and right) or (on_r and bottom):
            return Gdk.WindowEdge.SOUTH_EAST
        if on_t:
            return Gdk.WindowEdge.NORTH
        if on_b:
            return Gdk.WindowEdge.SOUTH
        if on_l:
            return Gdk.WindowEdge.WEST
        if on_r:
            return Gdk.WindowEdge.EAST
        return None

    def _on_frame_motion(self, widget, event):
        if event.window != widget.get_window():
            return False
        edge = self._edge_at(widget, event.x, event.y)
        return self._set_cursor(widget, _EDGE_CURSORS.get(edge))

    def _on_frame_press(self, widget, event):
        if event.window != widget.get_window():
            return False
        if event.button != 1 or event.type != Gdk.EventType.BUTTON_PRESS:
            return False
        self._hide_selection_toolbar()
        edge = self._edge_at(widget, event.x, event.y)
        if edge is None:
            self.begin_move_drag(event.button, int(event.x_root), int(event.y_root), event.time)
        else:
            self.begin_resize_drag(edge, event.button, int(event.x_root), int(event.y_root), event.time)
        return True

    def _on_header_press(self, widget, event):
        if event.type != Gdk.EventType.BUTTON_PRESS:
            return False
        self._hide_selection_toolbar()
        if event.button == 1:
            self.begin_move_drag(event.button, int(event.x_root), int(event.y_root), event.time)
            return True
        if event.button == 3:
            self._popup_menu(event)
            return True
        return False

    def _on_grip_press(self, widget, event):
        if event.button == 1 and event.type == Gdk.EventType.BUTTON_PRESS:
            self._hide_selection_toolbar()
            self.begin_resize_drag(Gdk.WindowEdge.SOUTH_EAST, event.button,
                                   int(event.x_root), int(event.y_root), event.time)
            return True
        return False

    def _on_configure(self, widget, event):
        if self.get_visible():
            x, y = self.get_position()
            w, h = self.get_size()
            n = self.note
            if (x, y, w, h) != (n.x, n.y, n.width, n.height):
                n.x, n.y, n.width, n.height = x, y, w, h
                self.app.schedule_save()
            if self._sel_popover.get_visible():
                self._schedule_selection_toolbar()
        return False

    def _on_delete_event(self, *args):
        # 窗口被系统关闭（如 Alt+F4）时只隐藏，不删除
        self._hide_selection_toolbar()
        self.app.hide_note(self.note)
        return True

    def _on_active_changed(self, *args) -> None:
        if not self.is_active():
            self._mouse_selecting = False
            self._hide_selection_toolbar()

    def _on_destroy(self, *args) -> None:
        if self._sel_update_id:
            GLib.source_remove(self._sel_update_id)
            self._sel_update_id = 0

    # ---------- 选中文字浮动格式选框 ----------
    def _build_selection_toolbar(self) -> None:
        pop = Gtk.Popover.new(self.view)
        pop.set_modal(False)
        pop.set_constrain_to(Gtk.PopoverConstraint.WINDOW)
        pop.set_position(Gtk.PositionType.TOP)
        pop.set_can_focus(False)
        pop.set_no_show_all(True)
        pop.get_style_context().add_class("selection-toolbar")

        box = Gtk.Box(spacing=2)

        def fmt_btn(markup: str, tooltip: str, tag_name: str) -> Gtk.ToggleButton:
            btn = Gtk.ToggleButton()
            lbl = Gtk.Label()
            lbl.set_markup(markup)
            btn.add(lbl)
            btn.set_relief(Gtk.ReliefStyle.NONE)
            btn.set_can_focus(False)
            btn.set_tooltip_text(tooltip)
            btn.connect("toggled", self._on_format_button_toggled, tag_name)
            return btn

        self.btn_bold = fmt_btn("<b>B</b> 加粗", "加粗 (Ctrl+B)", "bold")
        self.btn_strike = fmt_btn("<s>S</s> 划去", "划去 (Ctrl+Shift+X)", "strike")
        sep = Gtk.Separator(orientation=Gtk.Orientation.VERTICAL)

        box.pack_start(self.btn_bold, False, False, 0)
        box.pack_start(sep, False, False, 0)
        box.pack_start(self.btn_strike, False, False, 0)
        box.show_all()
        pop.add(box)
        self._sel_popover = pop

    def _on_format_button_toggled(self, btn: Gtk.ToggleButton, tag_name: str) -> None:
        if self._syncing_toolbar:
            return
        self.toggle_format(tag_name)

    def _on_view_button_press(self, widget, event):
        if event.button == 1:
            self._mouse_selecting = True
            self._hide_selection_toolbar()
        elif event.button == 3:
            self._hide_selection_toolbar()
        return False

    def _on_view_button_release(self, widget, event):
        if event.button == 1:
            self._mouse_selecting = False
            self._schedule_selection_toolbar()
        return False

    def _on_view_focus_out(self, widget, event):
        self._mouse_selecting = False
        self._hide_selection_toolbar()
        return False

    def _on_scroll_changed(self, adj) -> None:
        if self._sel_popover.get_visible():
            self._schedule_selection_toolbar()

    def _on_selection_changed(self, buf, pspec) -> None:
        if not buf.get_has_selection():
            self._hide_selection_toolbar()
        elif not self._mouse_selecting:
            self._schedule_selection_toolbar()

    def _on_mark_set(self, buf, location, mark) -> None:
        if mark.get_name() not in ("insert", "selection_bound"):
            return
        if not buf.get_has_selection():
            self._hide_selection_toolbar()
        elif not self._mouse_selecting:
            self._schedule_selection_toolbar()

    def _schedule_selection_toolbar(self) -> None:
        if self._sel_update_id:
            GLib.source_remove(self._sel_update_id)
        self._sel_update_id = GLib.idle_add(self._update_selection_toolbar)

    def _hide_selection_toolbar(self) -> None:
        if self._sel_update_id:
            GLib.source_remove(self._sel_update_id)
            self._sel_update_id = 0
        if self._sel_popover.get_visible():
            self._sel_popover.hide()

    def _sync_toolbar_state(self) -> None:
        bounds = self.buffer.get_selection_bounds()
        bold_on = bool(bounds) and self._range_has_tag(bounds[0], bounds[1], self._tags["bold"])
        strike_on = bool(bounds) and self._range_has_tag(bounds[0], bounds[1], self._tags["strike"])
        self._syncing_toolbar = True
        try:
            if self.btn_bold.get_active() != bold_on:
                self.btn_bold.set_active(bold_on)
            if self.btn_strike.get_active() != strike_on:
                self.btn_strike.set_active(strike_on)
        finally:
            self._syncing_toolbar = False

    def _selection_pointing_rect(self) -> tuple[Gdk.Rectangle, Gtk.PositionType] | None:
        bounds = self.buffer.get_selection_bounds()
        if not bounds:
            return None
        start, end = bounds
        anchor_end = end.copy()
        if anchor_end.starts_line() and anchor_end.get_offset() > start.get_offset():
            anchor_end.backward_char()

        start_loc = self.view.get_iter_location(start)
        end_loc = self.view.get_iter_location(anchor_end)
        vis = self.view.get_visible_rect()
        if vis.width <= 0 or vis.height <= 0:
            return None

        if start_loc.y == end_loc.y:
            bx1 = min(start_loc.x, end_loc.x)
            bx2 = max(start_loc.x + start_loc.width, end_loc.x + end_loc.width)
            by = start_loc.y
            bh = max(1, start_loc.height)
            pos = Gtk.PositionType.TOP
        else:
            insert_it = self.buffer.get_iter_at_mark(self.buffer.get_insert())
            if insert_it.equal(end):
                # 向下框选：定位在选区末行下方，避免遮挡上方已选文字
                line_start = anchor_end.copy()
                line_start.set_line_offset(0)
                ls_loc = self.view.get_iter_location(line_start)
                bx1 = min(ls_loc.x, end_loc.x)
                bx2 = max(ls_loc.x, end_loc.x + end_loc.width)
                by = end_loc.y
                bh = max(1, end_loc.height)
                pos = Gtk.PositionType.BOTTOM
            else:
                # 向上框选：定位在选区首行上方
                line_end = start.copy()
                if not line_end.ends_line():
                    line_end.forward_to_line_end()
                le_loc = self.view.get_iter_location(line_end)
                if le_loc.y != start_loc.y:
                    bx1, bx2 = start_loc.x, vis.x + vis.width
                else:
                    bx1 = min(start_loc.x, le_loc.x)
                    bx2 = max(start_loc.x + start_loc.width, le_loc.x + le_loc.width)
                by = start_loc.y
                bh = max(1, start_loc.height)
                pos = Gtk.PositionType.TOP

        if by + bh < vis.y or by > vis.y + vis.height:
            return None

        clamped_x1 = max(vis.x, min(bx1, vis.x + vis.width))
        clamped_x2 = max(clamped_x1, min(bx2, vis.x + vis.width))
        clamped_y = max(vis.y, min(by, vis.y + vis.height - 1))
        clamped_y2 = max(clamped_y + 1, min(by + bh, vis.y + vis.height))

        wx, wy = self.view.buffer_to_window_coords(Gtk.TextWindowType.WIDGET, clamped_x1, clamped_y)
        rect = Gdk.Rectangle()
        rect.x = wx
        rect.y = wy
        rect.width = max(1, clamped_x2 - clamped_x1)
        rect.height = max(1, clamped_y2 - clamped_y)
        return rect, pos

    def _update_selection_toolbar(self) -> bool:
        self._sel_update_id = 0
        if (self._mouse_selecting or not self.get_visible() or not self.view.get_mapped()
                or not self.view.has_focus() or not self.buffer.get_has_selection()):
            self._hide_selection_toolbar()
            return GLib.SOURCE_REMOVE

        target = self._selection_pointing_rect()
        if target is None:
            self._hide_selection_toolbar()
            return GLib.SOURCE_REMOVE

        rect, pos = target
        self._sync_toolbar_state()
        self._sel_popover.set_position(pos)
        self._sel_popover.set_pointing_to(rect)
        if not self._sel_popover.get_visible():
            self._sel_popover.show()
        return GLib.SOURCE_REMOVE

    # ---------- 菜单 ----------
    def _popup_menu(self, event) -> None:
        self._hide_selection_toolbar()
        menu = Gtk.Menu()

        def add(label, cb, sensitive=True):
            item = Gtk.MenuItem(label=label)
            item.set_sensitive(sensitive)
            item.connect("activate", lambda i: cb())
            menu.append(item)

        add("新建便签\tCtrl+N", lambda: self.app.new_note(near=self))
        menu.append(Gtk.SeparatorMenuItem())
        for cid in COLORS:
            name = PALETTE[cid][0]
            mark = "✓ " if cid == self.note.color else "    "
            add(f"{mark}● {name}", lambda c=cid: self.app.set_color(self.note, c))
        menu.append(Gtk.SeparatorMenuItem())
        pin = Gtk.CheckMenuItem(label="置顶显示")
        pin.set_active(self.note.pinned)
        pin.connect("toggled", lambda i: self.app.set_pinned(self.note, i.get_active()))
        menu.append(pin)
        add("撤销\tCtrl+Z", self.undo, bool(self._undo))
        add("重做\tCtrl+Shift+Z", self.redo, bool(self._redo))
        menu.append(Gtk.SeparatorMenuItem())
        add("隐藏便签\tCtrl+W", lambda: self.app.hide_note(self.note))
        add("删除便签（可在废纸篓恢复）", lambda: self.app.delete_note(self.note))
        menu.append(Gtk.SeparatorMenuItem())
        add("便签管理器…", self.app.show_manager)
        add("退出便签程序", self.app.quit_app)
        menu.show_all()
        menu.attach_to_widget(self, None)
        self._menu = menu
        if event is None:
            menu.popup_at_widget(self.btn_menu, Gdk.Gravity.SOUTH_EAST, Gdk.Gravity.NORTH_EAST, None)
        else:
            menu.popup_at_pointer(event)

    # ---------- 键盘 ----------
    def _on_key(self, widget, event):
        state = event.state & Gtk.accelerator_get_default_mod_mask()
        ctrl = Gdk.ModifierType.CONTROL_MASK
        shift = Gdk.ModifierType.SHIFT_MASK
        key = Gdk.keyval_to_lower(event.keyval)
        if key == Gdk.KEY_Escape and self._sel_popover.get_visible():
            self._hide_selection_toolbar()
            return True
        if state == ctrl:
            if key == Gdk.KEY_n:
                self.app.new_note(near=self)
            elif key == Gdk.KEY_w:
                self.app.hide_note(self.note)
            elif key == Gdk.KEY_z:
                self.undo()
            elif key == Gdk.KEY_y:
                self.redo()
            elif key == Gdk.KEY_b:
                return self.toggle_format("bold")
            else:
                return False
            return True
        if state == ctrl | shift:
            if key == Gdk.KEY_z:
                self.redo()
                return True
            if key == Gdk.KEY_x:
                return self.toggle_format("strike")
        return False

    # ---------- 文字、格式与撤销 ----------
    def get_text(self) -> str:
        b = self.buffer
        return b.get_text(b.get_start_iter(), b.get_end_iter(), True)

    @staticmethod
    def _range_has_tag(start: Gtk.TextIter, end: Gtk.TextIter, tag: Gtk.TextTag) -> bool:
        if start.equal(end) or not start.has_tag(tag):
            return False
        probe = start.copy()
        if probe.forward_to_tag_toggle(tag) and probe.compare(end) < 0:
            return False
        return True

    def get_formats(self) -> dict[str, list[list[int]]]:
        b = self.buffer
        result: dict[str, list[list[int]]] = {}
        for name in FORMAT_TAGS:
            tag = self._tags[name]
            spans: list[list[int]] = []
            it = b.get_start_iter()
            while not it.is_end():
                if not it.has_tag(tag):
                    if not it.forward_to_tag_toggle(tag) or it.is_end():
                        break
                start = it.get_offset()
                if not it.forward_to_tag_toggle(tag):
                    end = b.get_end_iter().get_offset()
                    if end > start:
                        spans.append([start, end])
                    break
                end = it.get_offset()
                if end > start:
                    spans.append([start, end])
            if spans:
                result[name] = spans
        return result

    def _apply_formats(self, formats: dict[str, list[list[int]]]) -> None:
        b = self.buffer
        start_all, end_all = b.get_start_iter(), b.get_end_iter()
        for tag in self._tags.values():
            b.remove_tag(tag, start_all, end_all)
        cleaned = normalize_formats(formats, b.get_char_count())
        for name, spans in cleaned.items():
            tag = self._tags[name]
            for s, e in spans:
                b.apply_tag(tag, b.get_iter_at_offset(s), b.get_iter_at_offset(e))

    def _current_state(self) -> tuple[str, dict[str, list[list[int]]]]:
        return self.get_text(), self.get_formats()

    def _push_undo(self, state: tuple[str, dict[str, list[list[int]]]]) -> None:
        self._undo.append((state[0], copy_formats(state[1])))
        del self._undo[:-UNDO_LIMIT]
        self._redo.clear()

    def toggle_format(self, tag_name: str) -> bool:
        tag = self._tags.get(tag_name)
        if tag is None:
            return False
        bounds = self.buffer.get_selection_bounds()
        if not bounds:
            self._sync_toolbar_state()
            return False
        start, end = bounds
        if start.equal(end):
            self._sync_toolbar_state()
            return False
        self._push_undo(self._prev_state)
        self._last_edit = 0.0
        if self._range_has_tag(start, end, tag):
            self.buffer.remove_tag(tag, start, end)
        else:
            self.buffer.apply_tag(tag, start, end)
        text, formats = self._current_state()
        self._prev_state = (text, copy_formats(formats))
        self.app.note_text_changed(self.note, text, formats)
        self._sync_toolbar_state()
        return True

    def _on_changed(self, buf):
        if self._restoring:
            return
        text, formats = self._current_state()
        now = time.monotonic()
        if now - self._last_edit > UNDO_GAP or not self._undo:
            self._push_undo(self._prev_state)
        else:
            self._redo.clear()
        self._last_edit = now
        self._prev_state = (text, copy_formats(formats))
        self.app.note_text_changed(self.note, text, formats)

    def _restore_state(self, state: tuple[str, dict[str, list[list[int]]]]) -> None:
        text, formats = state
        old = self.get_text()
        same_text = (old == text)
        prefix = 0
        if not same_text:
            while prefix < min(len(old), len(text)) and old[prefix] == text[prefix]:
                prefix += 1
        self._restoring = True
        try:
            if not same_text:
                self.buffer.set_text(text)
            self._apply_formats(formats)
        finally:
            self._restoring = False
        if not same_text:
            cursor = prefix + max(0, len(text) - len(old))
            self.buffer.place_cursor(self.buffer.get_iter_at_offset(cursor))
            self.view.scroll_mark_onscreen(self.buffer.get_insert())
        restored_formats = self.get_formats()
        self._prev_state = (text, copy_formats(restored_formats))
        self._last_edit = 0.0
        self.app.note_text_changed(self.note, text, restored_formats)
        self._sync_toolbar_state()

    def undo(self) -> None:
        if self._undo:
            self._redo.append(self._current_state())
            self._restore_state(self._undo.pop())

    def redo(self) -> None:
        if self._redo:
            self._undo.append(self._current_state())
            self._restore_state(self._redo.pop())
