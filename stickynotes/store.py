"""本地数据存储：便签内容、位置、颜色等保存在一个 JSON 文件中。

可靠性措施：
- 先写临时文件并 fsync，再原子替换，避免写到一半断电导致文件损坏；
- 每次覆盖前把旧文件复制为 notes.json.bak；
- 每天保留一份快照（backups/notes-YYYY-MM-DD.json），最多保留 BACKUP_KEEP 份；
- 读取失败时保留损坏文件副本，并自动尝试从 .bak 恢复。
"""
from __future__ import annotations

import json
import os
import shutil
import time
import uuid
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime
from pathlib import Path

SCHEMA_VERSION = 1
DEFAULT_WIDTH = 260
DEFAULT_HEIGHT = 240
MIN_WIDTH = 160
MIN_HEIGHT = 120
BACKUP_KEEP = 7

# 颜色 id -> (中文名, 便签底色, 标题栏颜色)
PALETTE = {
    "yellow": ("柠檬黄", "#fff4a8", "#f6e47a"),
    "pink": ("樱花粉", "#ffdbe4", "#f8c2d0"),
    "green": ("薄荷绿", "#d9f5d6", "#bde8b8"),
    "blue": ("天空蓝", "#d6ecff", "#b7dafb"),
    "purple": ("薰衣草", "#e8deff", "#d4c4fb"),
    "gray": ("云朵灰", "#eef0f2", "#dadfe3"),
}
COLORS = list(PALETTE)
FORMAT_TAGS = ("bold", "strike")


def normalize_formats(raw, text_len: int) -> dict[str, list[list[int]]]:
    """清理并合并格式区间，保证所有 [start, end] 落在 [0, text_len] 内且有序不重叠。"""
    if not isinstance(raw, dict) or text_len <= 0:
        return {}
    result: dict[str, list[list[int]]] = {}
    for tag in FORMAT_TAGS:
        spans = raw.get(tag)
        if not isinstance(spans, list):
            continue
        cleaned: list[tuple[int, int]] = []
        for item in spans:
            if not isinstance(item, (list, tuple)) or len(item) != 2:
                continue
            try:
                s, e = int(item[0]), int(item[1])
            except (TypeError, ValueError):
                continue
            s = max(0, min(s, text_len))
            e = max(0, min(e, text_len))
            if s < e:
                cleaned.append((s, e))
        if not cleaned:
            continue
        cleaned.sort()
        merged: list[list[int]] = [[cleaned[0][0], cleaned[0][1]]]
        for s, e in cleaned[1:]:
            if s <= merged[-1][1]:
                if e > merged[-1][1]:
                    merged[-1][1] = e
            else:
                merged.append([s, e])
        result[tag] = merged
    return result


def copy_formats(formats: dict[str, list[list[int]]]) -> dict[str, list[list[int]]]:
    return {tag: [list(span) for span in spans] for tag, spans in formats.items() if spans}


def default_data_dir() -> Path:
    env = os.environ.get("STICKY_NOTES_DATA")
    if env:
        return Path(env).expanduser()
    if os.name == "nt":
        return Path(os.environ["LOCALAPPDATA"]) / "sticky-notes"
    base = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return Path(base) / "sticky-notes"


@dataclass
class Note:
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    text: str = ""
    formats: dict[str, list[list[int]]] = field(default_factory=dict)
    color: str = "yellow"
    x: int | None = None
    y: int | None = None
    width: int = DEFAULT_WIDTH
    height: int = DEFAULT_HEIGHT
    visible: bool = True
    pinned: bool = False
    deleted: bool = False
    created: float = field(default_factory=time.time)
    updated: float = field(default_factory=time.time)
    deleted_at: float | None = None

    @classmethod
    def from_dict(cls, d: dict) -> "Note":
        known = {f.name for f in fields(cls)}
        n = cls(**{k: v for k, v in d.items() if k in known})
        if not isinstance(n.id, str) or not n.id:
            n.id = uuid.uuid4().hex
        if not isinstance(n.text, str):
            n.text = str(n.text)
        n.formats = normalize_formats(n.formats, len(n.text))
        if n.color not in PALETTE:
            n.color = "yellow"
        try:
            n.width = max(MIN_WIDTH, int(n.width))
            n.height = max(MIN_HEIGHT, int(n.height))
        except (TypeError, ValueError):
            n.width, n.height = DEFAULT_WIDTH, DEFAULT_HEIGHT
        for attr in ("x", "y"):
            v = getattr(n, attr)
            try:
                setattr(n, attr, None if v is None else int(v))
            except (TypeError, ValueError):
                setattr(n, attr, None)
        n.visible, n.pinned, n.deleted = bool(n.visible), bool(n.pinned), bool(n.deleted)
        return n

    def title(self) -> str:
        for line in self.text.splitlines():
            if line.strip():
                return line.strip()
        return "（空白便签）"


class Store:
    def __init__(self, data_dir: str | os.PathLike | None = None):
        self.dir = Path(data_dir) if data_dir else default_data_dir()
        self.path = self.dir / "notes.json"
        self.backup_path = self.dir / "notes.json.bak"
        self.backups_dir = self.dir / "backups"
        self.notes: list[Note] = []
        self.settings: dict = {}
        self.load_warning: str | None = None

    # ---------- 读写 ----------
    @staticmethod
    def _read(path: Path) -> dict:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, list):
            data = {"notes": data}
        if not isinstance(data, dict) or not isinstance(data.get("notes", []), list):
            raise ValueError("数据格式不正确")
        return data

    def load(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        data: dict = {"notes": []}
        if self.path.exists():
            try:
                data = self._read(self.path)
            except Exception as e:  # 文件损坏
                stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
                corrupt = self.path.with_name(f"notes.json.corrupt-{stamp}")
                shutil.copy2(self.path, corrupt)
                try:
                    data = self._read(self.backup_path)
                    self.load_warning = (f"便签数据文件损坏（{e}），已从备份恢复。\n"
                                         f"损坏的文件已保留为：{corrupt}")
                except Exception:
                    data = {"notes": []}
                    self.load_warning = (f"便签数据文件损坏（{e}），且没有可用的备份。\n"
                                         f"损坏的文件已保留为：{corrupt}\n"
                                         f"每日快照位于：{self.backups_dir}")
        elif self.backup_path.exists():
            try:
                data = self._read(self.backup_path)
            except Exception:
                pass
        notes = []
        for d in data.get("notes", []):
            if isinstance(d, dict):
                try:
                    notes.append(Note.from_dict(d))
                except Exception:
                    continue
        self.notes = notes
        s = data.get("settings", {})
        self.settings = s if isinstance(s, dict) else {}

    def save(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": SCHEMA_VERSION,
            "saved_at": time.time(),
            "settings": self.settings,
            "notes": [asdict(n) for n in self.notes],
        }
        tmp = self.path.with_name("notes.json.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=1)
            f.flush()
            os.fsync(f.fileno())
        if self.path.exists():
            try:
                shutil.copy2(self.path, self.backup_path)
                self._daily_snapshot()
            except OSError:
                pass
        os.replace(tmp, self.path)

    def _daily_snapshot(self) -> None:
        self.backups_dir.mkdir(exist_ok=True)
        today = self.backups_dir / f"notes-{datetime.now():%Y-%m-%d}.json"
        if not today.exists():
            shutil.copy2(self.path, today)
            snaps = sorted(self.backups_dir.glob("notes-*.json"))
            for old in snaps[:-BACKUP_KEEP]:
                old.unlink(missing_ok=True)

    # ---------- 便签操作 ----------
    def get(self, note_id: str) -> Note | None:
        return next((n for n in self.notes if n.id == note_id), None)

    def active(self) -> list[Note]:
        return [n for n in self.notes if not n.deleted]

    def trashed(self) -> list[Note]:
        return [n for n in self.notes if n.deleted]

    def add(self, note: Note) -> Note:
        self.notes.append(note)
        return note

    def delete(self, note: Note) -> bool:
        """删除便签。空白便签直接移除；有内容的进入废纸篓。返回是否进入废纸篓。"""
        if not note.text.strip():
            self.purge(note)
            return False
        note.deleted = True
        note.visible = False
        note.deleted_at = time.time()
        return True

    def restore(self, note: Note) -> None:
        note.deleted = False
        note.deleted_at = None
        note.visible = True

    def purge(self, note: Note) -> None:
        self.notes = [n for n in self.notes if n.id != note.id]

    def empty_trash(self) -> None:
        self.notes = [n for n in self.notes if not n.deleted]
