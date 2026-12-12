"""Lịch sử các lần tải dữ liệu, lưu trong SQLite."""

from __future__ import annotations

import json
import sqlite3
import zlib
from contextlib import closing
from datetime import datetime
from pathlib import Path

from . import Gsp6Error
from .config import Config
from .records import Record

COLUMNS = ("id", "saved_at", "serial", "name", "model", "first", "last", "count",
           "max_value", "unit", "remark")


def default_path() -> Path:
    return Path.home() / ".local" / "share" / "gsp6pro" / "history.db"


class History:
    def __init__(self, path: Path | None = None):
        self.path = Path(path or default_path())

    def _open(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path)
        db.execute(
            "CREATE TABLE IF NOT EXISTS downloads ("
            "id INTEGER PRIMARY KEY, saved_at TEXT, serial TEXT, name TEXT, model TEXT, "
            "first TEXT, last TEXT, count INTEGER, max_value REAL, unit TEXT, "
            "remark TEXT NOT NULL DEFAULT '', blocks TEXT, records BLOB, UNIQUE(serial, first))"
        )
        return closing(db)

    def save(self, config: Config, records: list[Record]) -> int | None:
        """Lưu một lần tải. Tải lại cùng đợt ghi thì cập nhật dòng cũ, giữ ghi chú."""
        if not records:
            return None
        first = records[0].time.isoformat(sep=" ")
        blocks = json.dumps({name: data.hex() for name, data in config.blocks.items()})
        packed = zlib.compress(json.dumps([
            [r.time.isoformat(sep=" "), r.value1, r.value2, r.stop, r.error] for r in records
        ]).encode())
        values = [r.value1 for r in records if r.value1 is not None]
        row = (datetime.now().isoformat(sep=" ", timespec="seconds"), config.name, config.model,
               records[-1].time.isoformat(sep=" "), len(records),
               max(values) if values else None, config.unit, blocks, packed)
        with self._open() as db, db:
            old = db.execute("SELECT id, count FROM downloads WHERE serial=? AND first=?",
                             (config.serial, first)).fetchone()
            if old and old[1] <= len(records):
                db.execute(
                    "UPDATE downloads SET saved_at=?, name=?, model=?, last=?, count=?, "
                    "max_value=?, unit=?, blocks=?, records=? WHERE id=?", (*row, old[0]))
                return old[0]
            if old:  # lần này ít mẫu hơn: không ghi đè dữ liệu đầy đủ hơn
                return old[0]
            return db.execute(
                "INSERT INTO downloads (saved_at, name, model, last, count, max_value, unit, "
                "blocks, records, serial, first) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (*row, config.serial, first)).lastrowid

    def list(self) -> list[dict]:
        with self._open() as db:
            rows = db.execute(
                f"SELECT {', '.join(COLUMNS)} FROM downloads ORDER BY first DESC, id DESC")
            return [dict(zip(COLUMNS, row)) for row in rows]

    def load(self, item_id: int) -> tuple[Config, list[Record]]:
        with self._open() as db:
            row = db.execute("SELECT blocks, records FROM downloads WHERE id=?",
                             (item_id,)).fetchone()
        if not row:
            raise Gsp6Error("Không tìm thấy dữ liệu này trong lịch sử")
        config = Config({name: bytes.fromhex(data) for name, data in json.loads(row[0]).items()})
        records = [
            Record(i + 1, datetime.fromisoformat(time), v1, v2, stop, error)
            for i, (time, v1, v2, stop, error) in enumerate(json.loads(zlib.decompress(row[1])))
        ]
        return config, records

    def set_remark(self, item_id: int, remark: str) -> None:
        with self._open() as db, db:
            db.execute("UPDATE downloads SET remark=? WHERE id=?", (str(remark)[:200], item_id))

    def delete(self, item_id: int) -> None:
        with self._open() as db, db:
            db.execute("DELETE FROM downloads WHERE id=?", (item_id,))
