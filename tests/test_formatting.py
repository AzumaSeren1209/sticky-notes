import sys
import unittest
from pathlib import Path

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gtk  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from stickynotes.app import build_css  # noqa: E402
from stickynotes.note_window import NoteWindow  # noqa: E402
from stickynotes.store import Note  # noqa: E402


class DummyApp:
    def __init__(self):
        self.saved = 0
        self.changes = []

    def schedule_save(self):
        self.saved += 1

    def note_text_changed(self, note, text, formats=None):
        note.text = text
        if formats is not None:
            note.formats = formats
        self.changes.append((text, formats))

    def set_pinned(self, note, pinned):
        note.pinned = pinned

    def hide_note(self, note):
        note.visible = False

    def new_note(self, near=None):
        pass

    def delete_note(self, note):
        pass

    def set_color(self, note, color):
        note.color = color

    def show_manager(self):
        pass

    def quit_app(self):
        pass


class FormattingTest(unittest.TestCase):
    def setUp(self):
        self.app = DummyApp()
        self.note = Note(text="买牛奶\n写周报\n寄快递")
        self.win = NoteWindow(self.app, self.note)

    def tearDown(self):
        self.win.destroy()

    def _select(self, start: int, end: int) -> None:
        b = self.win.buffer
        b.select_range(b.get_iter_at_offset(start), b.get_iter_at_offset(end))

    def test_css_is_valid(self):
        provider = Gtk.CssProvider()
        errors = []
        provider.connect("parsing-error", lambda _p, _s, err: errors.append(err.message))
        provider.load_from_data(build_css())
        self.assertEqual(errors, [])

    def test_popover_configuration(self):
        pop = self.win._sel_popover
        self.assertFalse(pop.get_modal())
        self.assertTrue(pop.get_no_show_all())
        self.assertFalse(pop.get_visible())
        self.assertFalse(self.win.btn_bold.get_can_focus())
        self.assertFalse(self.win.btn_strike.get_can_focus())

    def test_load_persisted_formats(self):
        note = Note(text="第一项\n第二项", formats={"bold": [[0, 3]], "strike": [[4, 7]]})
        win = NoteWindow(self.app, note)
        try:
            self.assertEqual(win.get_formats(), {"bold": [[0, 3]], "strike": [[4, 7]]})
        finally:
            win.destroy()

    def test_bold_and_strike_buttons_and_partial_toggle(self):
        # 选中“买牛奶”并点击划去按钮
        self._select(0, 3)
        self.win.btn_strike.clicked()
        self.assertEqual(self.note.formats, {"strike": [[0, 3]]})
        self.assertTrue(self.win.btn_strike.get_active())
        self.assertFalse(self.win.btn_bold.get_active())

        # 继续在相同选区点击加粗按钮（叠加两种样式）
        self.win.btn_bold.clicked()
        self.assertEqual(self.note.formats, {"bold": [[0, 3]], "strike": [[0, 3]]})
        self.assertTrue(self.win.btn_bold.get_active())
        self.assertTrue(self.win.btn_strike.get_active())

        # 选中包含已加粗与未加粗的跨度 [1, 6)：先统一加粗，再点一次统一取消加粗
        self._select(1, 6)
        self.win._sync_toolbar_state()
        self.assertFalse(self.win.btn_bold.get_active())
        self.win.btn_bold.clicked()
        self.assertEqual(self.note.formats["bold"], [[0, 6]])
        self.assertTrue(self.win.btn_bold.get_active())

        self.win.btn_bold.clicked()
        self.assertEqual(self.note.formats["bold"], [[0, 1]])
        self.assertFalse(self.win.btn_bold.get_active())

        # 再次选中 [0, 3) 取消划去
        self._select(0, 3)
        self.win._sync_toolbar_state()
        self.assertTrue(self.win.btn_strike.get_active())
        self.win.btn_strike.clicked()
        self.assertNotIn("strike", self.note.formats)
        self.assertFalse(self.win.btn_strike.get_active())

    def test_undo_redo_formats_and_text(self):
        # 1. 给“写周报”[4, 7) 加划去
        self._select(4, 7)
        self.assertTrue(self.win.toggle_format("strike"))
        self.assertEqual(self.note.formats, {"strike": [[4, 7]]})

        # 2. 再给“买牛奶”[0, 3) 加粗
        self._select(0, 3)
        self.assertTrue(self.win.toggle_format("bold"))
        self.assertEqual(self.note.formats, {"bold": [[0, 3]], "strike": [[4, 7]]})

        # 3. 撤销加粗
        self.win.undo()
        self.assertEqual(self.note.formats, {"strike": [[4, 7]]})

        # 4. 撤销划去
        self.win.undo()
        self.assertEqual(self.note.formats, {})

        # 5. 重做划去和加粗
        self.win.redo()
        self.assertEqual(self.note.formats, {"strike": [[4, 7]]})
        self.win.redo()
        self.assertEqual(self.note.formats, {"bold": [[0, 3]], "strike": [[4, 7]]})

        # 6. 修改文字后撤销，格式也一并恢复
        self.win.buffer.insert(self.win.buffer.get_end_iter(), "\n新增")
        self.assertTrue(self.note.text.endswith("\n新增"))
        self.win.undo()
        self.assertEqual(self.note.text, "买牛奶\n写周报\n寄快递")
        self.assertEqual(self.note.formats, {"bold": [[0, 3]], "strike": [[4, 7]]})

    def test_toggle_without_selection_is_noop(self):
        self.win.buffer.place_cursor(self.win.buffer.get_start_iter())
        self.assertFalse(self.win.toggle_format("bold"))
        self.assertFalse(self.win.toggle_format("strike"))
        self.assertEqual(self.note.formats, {})

    def test_frame_press_ignores_child_textview_events(self):
        drag_calls = []
        self.win.begin_move_drag = lambda *a: drag_calls.append(("move", a))
        self.win.begin_resize_drag = lambda *a: drag_calls.append(("resize", a))
        self.win.show_all()
        while Gtk.events_pending():
            Gtk.main_iteration()
        frame = self.win.get_child()
        text_win = self.win.view.get_window(Gtk.TextWindowType.TEXT)
        self.assertIsNotNone(frame.get_window())
        self.assertIsNotNone(text_win)
        self.assertNotEqual(frame.get_window(), text_win)

        # 来自 TextView 的点击事件冒泡到外层 frame 时，不得触发窗口拖动或缩放
        raw_tv = Gdk.Event.new(Gdk.EventType.BUTTON_PRESS)
        ev = raw_tv.button
        ev.window = text_win
        ev.button = 1
        ev.x = 20.0
        ev.y = 20.0
        ev.x_root = 20.0
        ev.y_root = 20.0
        ev.time = 100
        self.assertFalse(self.win._on_frame_press(frame, ev))
        self.assertEqual(drag_calls, [])

        # 直接点击 frame 边缘时仍可正常缩放
        raw_border = Gdk.Event.new(Gdk.EventType.BUTTON_PRESS)
        ev_border = raw_border.button
        ev_border.window = frame.get_window()
        ev_border.button = 1
        ev_border.x = 2.0
        ev_border.y = 80.0
        ev_border.x_root = 2.0
        ev_border.y_root = 80.0
        ev_border.time = 110
        self.assertTrue(self.win._on_frame_press(frame, ev_border))
        self.assertEqual(len(drag_calls), 1)
        self.assertEqual(drag_calls[0][0], "resize")


if __name__ == "__main__":
    unittest.main()
