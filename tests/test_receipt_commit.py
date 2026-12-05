"""Verify what a second reader can find when the camera announces success."""
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock, patch

from test_camera_navigation import load_camera
import memory_store
from finger_memory import Shot, Target


class ReceiptReview(unittest.TestCase):
    def setUp(self):
        self.main, self.demo = load_camera()
        self.demo.draw = Mock()
        self.demo.speak = Mock()
        self.demo.stop_wake = Mock()
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(folder) / "memory.sqlite"
        self.enterContext(patch.object(memory_store, "DATABASE", self.path))
        memory_store.connect().close()
        self.enterContext(patch.dict("sys.modules", {"observation": Mock()}))
        self.enterContext(patch.object(self.main.voice_session, "run", return_value="ask"))
        self.shot = Shot("2026-12-05T12:00:00+08:00", bytes.fromhex("ffd8ffd9"))
        self.heard = []
        self.demo.speak_saved_point = lambda *_: self.heard.append(self.records())

    def records(self):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute("""SELECT item,location,evidence FROM placements
                JOIN view_links ON placement_id=placements.id
                JOIN captures ON capture_id=captures.id""").fetchall()

    def point(self):
        result = Target(self.shot, 30, 40, True), dict(item="钥匙", place="黄杯左侧")
        with patch.object(self.main, "point_recognition", return_value=("", result)):
            return self.demo.quick_memory(self.shot)

    def test_receipt_follows_visible_commit(self):
        self.point()
        self.assertEqual(self.heard, [[("钥匙", "黄杯左侧", "auto_view")]])

    def test_late_write_failure_rolls_back_without_receipt(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("""CREATE TRIGGER fail_last_insert BEFORE INSERT ON pointing_views
                BEGIN SELECT RAISE(ABORT, 'forced write failure'); END""")
        self.point()
        self.assertEqual(self.heard, [])
        with closing(sqlite3.connect(self.path)) as db:
            for table in ("captures", "placements", "view_links", "pointing_views"):
                self.assertEqual(db.execute(f"SELECT count(*) FROM {table}").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
