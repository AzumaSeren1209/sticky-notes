import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from stickynotes.store import Note, Store, normalize_formats  # noqa: E402


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_roundtrip_chinese(self):
        s = Store(self.dir)
        s.load()
        s.add(Note(text="你好，世界\n第二行 😀", color="pink", x=10, y=20, pinned=True))
        s.save()
        s2 = Store(self.dir)
        s2.load()
        self.assertEqual(len(s2.notes), 1)
        n = s2.notes[0]
        self.assertEqual((n.text, n.color, n.x, n.y, n.pinned), ("你好，世界\n第二行 😀", "pink", 10, 20, True))
        self.assertIn("你好", (self.dir / "notes.json").read_text(encoding="utf-8"))

    def test_corrupt_file_recovers_from_backup(self):
        s = Store(self.dir)
        s.load()
        s.add(Note(text="v1"))
        s.save()
        s.notes[0].text = "v2"
        s.save()  # notes.json.bak 现在是 v1
        (self.dir / "notes.json").write_text("{坏掉的", encoding="utf-8")
        s2 = Store(self.dir)
        s2.load()
        self.assertEqual(s2.notes[0].text, "v1")
        self.assertIsNotNone(s2.load_warning)
        self.assertTrue(list(self.dir.glob("notes.json.corrupt-*")))

    def test_delete_restore_purge(self):
        s = Store(self.dir)
        empty = s.add(Note(text="  "))
        full = s.add(Note(text="重要"))
        self.assertFalse(s.delete(empty))        # 空白便签直接删除
        self.assertIsNone(s.get(empty.id))
        self.assertTrue(s.delete(full))          # 有内容的进废纸篓
        self.assertEqual(s.trashed(), [full])
        s.restore(full)
        self.assertEqual(s.active(), [full])
        self.assertTrue(full.visible)
        s.delete(full)
        s.empty_trash()
        self.assertEqual(s.notes, [])

    def test_invalid_fields_sanitized(self):
        (self.dir / "notes.json").write_text(json.dumps({"notes": [
            {"text": "a", "color": "rainbow", "width": 5, "x": "oops", "unknown": 1}, "garbage"]}))
        s = Store(self.dir)
        s.load()
        n = s.notes[0]
        self.assertEqual(n.color, "yellow")
        self.assertGreaterEqual(n.width, 160)
        self.assertIsNone(n.x)

    def test_daily_snapshot(self):
        s = Store(self.dir)
        s.add(Note(text="x"))
        s.save()
        s.save()
        self.assertEqual(len(list((self.dir / "backups").glob("notes-*.json"))), 1)

    def test_formats_roundtrip_and_sanitization(self):
        s = Store(self.dir)
        s.load()
        s.add(Note(
            text="你好，世界\n第二行 😀",
            formats={"bold": [[0, 2], [6, 9]], "strike": [[3, 5], [10, 11]]},
        ))
        s.save()
        s2 = Store(self.dir)
        s2.load()
        self.assertEqual(s2.notes[0].formats, {"bold": [[0, 2], [6, 9]], "strike": [[3, 5], [10, 11]]})

        # 旧版数据不含 formats 字段，以及非法格式字段都能安全清理
        self.assertEqual(Note.from_dict({"text": "旧便签"}).formats, {})
        cleaned = normalize_formats({
            "bold": [[5, 8], [-2, 3], [2, 6], [9, 9], ["bad", 1], [100, 200]],
            "strike": [[1, 2], [2, 4]],
            "unknown": [[0, 1]],
        }, text_len=7)
        self.assertEqual(cleaned, {"bold": [[0, 7]], "strike": [[1, 4]]})


if __name__ == "__main__":
    unittest.main()
