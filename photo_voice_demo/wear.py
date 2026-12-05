"""Local keyframe selection and time-based grouping for wearable capture."""

import shutil
from datetime import datetime, timedelta
from pathlib import Path


WIDTH, HEIGHT = 64, 48
SAMPLE_SECONDS = 3
MIN_INTERVAL = 12
CONTEXT_INTERVAL = 90
MAX_GAP_SECONDS = 180
MAX_EVENT_SECONDS = 1200
DAILY_LIMIT = 300
STORAGE_LIMIT = 512 * 1024 * 1024
FREE_RESERVE = 256 * 1024 * 1024


class WearLimit(RuntimeError):
    pass


class Keyframes:
    def __init__(self):
        self.previous = None
        self.saved_at = None

    def accept(self, thumbnail, now):
        """Try a small grayscale candidate before encoding a full-size JPEG."""
        count = WIDTH * HEIGHT
        if len(thumbnail) != count:
            raise ValueError("取景缩略图尺寸不正确")
        elapsed = now - self.saved_at if self.saved_at is not None else None
        if elapsed is not None and elapsed < MIN_INTERVAL:
            return False

        mean = sum(thumbnail) / count
        if not 28 <= mean <= 230:
            return False
        clipped = sum(pixel <= 12 or pixel >= 245 for pixel in thumbnail)
        if clipped > count * 0.85:
            return False

        horizontal = sum(abs(thumbnail[i] - thumbnail[i - 1])
                         for i in range(count) if i % WIDTH)
        vertical = sum(abs(thumbnail[i] - thumbnail[i - WIDTH])
                       for i in range(WIDTH, count))
        if (horizontal + vertical) / (2 * count - WIDTH - HEIGHT) < 2.7:
            return False
        if self.previous is None or elapsed >= CONTEXT_INTERVAL:
            return True

        exposure_change = (sum(thumbnail) - sum(self.previous)) / count
        difference = sum(abs(current - saved - exposure_change)
                         for current, saved in zip(thumbnail, self.previous)) / count
        return difference >= 13

    def saved(self, thumbnail, now):
        self.previous = thumbnail
        self.saved_at = now


def initialize(db):
    with db:
        db.execute("""CREATE TABLE IF NOT EXISTS wear_events (
            id INTEGER PRIMARY KEY, started_at TEXT NOT NULL, ended_at TEXT NOT NULL)""")
        db.execute("""CREATE TABLE IF NOT EXISTS wear_event_frames (
            event_id INTEGER NOT NULL REFERENCES wear_events(id) ON DELETE CASCADE,
            capture_id INTEGER PRIMARY KEY REFERENCES captures(id) ON DELETE CASCADE)""")
        db.execute("CREATE INDEX IF NOT EXISTS wear_frames_by_event ON wear_event_frames(event_id)")
        db.execute("""CREATE INDEX IF NOT EXISTS wear_captures_by_time
                      ON captures(captured_at) WHERE source = 'wear'""")


class Recorder:
    def __init__(self, db):
        self.db = db
        initialize(db)
        path = db.execute("PRAGMA database_list").fetchone()[2]
        self.directory = Path(path).parent if path else None
        self.event_id = self.started = self.ended = None

    def save(self, captured_at, jpeg):
        when = datetime.fromisoformat(captured_at)
        day = when.date()
        db = self.db
        if self.directory and shutil.disk_usage(self.directory).free < FREE_RESERVE + len(jpeg):
            raise WearLimit("空间不足 · 佩戴记录已暂停")
        with db:
            db.execute("BEGIN IMMEDIATE")
            size = db.execute("""SELECT COALESCE(SUM(length(jpeg)),0)
                                 FROM captures WHERE source='wear'""").fetchone()[0]
            if size + len(jpeg) > STORAGE_LIMIT:
                raise WearLimit("佩戴照片已达存储上限")
            count = db.execute("""SELECT COUNT(*) FROM captures
                WHERE source='wear' AND captured_at >= ? AND captured_at < ?""",
                (day.isoformat(), (day + timedelta(days=1)).isoformat())).fetchone()[0]
            if count >= DAILY_LIMIT:
                raise WearLimit("已达今日佩戴照片上限")
            event_id = self.event_id
            started = self.started
            if (event_id is None or when < self.ended
                    or (when - self.ended).total_seconds() >= MAX_GAP_SECONDS
                    or (when - started).total_seconds() >= MAX_EVENT_SECONDS):
                event_id = db.execute(
                    "INSERT INTO wear_events(started_at,ended_at) VALUES(?,?)",
                    (captured_at, captured_at)).lastrowid
                started = when
            else:
                db.execute("UPDATE wear_events SET ended_at=? WHERE id=?", (captured_at, event_id))
            capture_id = db.execute("""INSERT INTO captures(captured_at,jpeg,status,source,tags)
                VALUES(?,?,'saved','wear','佩戴记录')""", (captured_at, jpeg)).lastrowid
            db.execute("INSERT INTO wear_event_frames(event_id,capture_id) VALUES(?,?)",
                       (event_id, capture_id))
        self.event_id, self.started, self.ended = event_id, started, when
        return capture_id


def has_events(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='wear_events'").fetchone()


def list_events(db, start="", end="", limit=12):
    if not has_events(db):
        return []
    return db.execute("""
        SELECT e.id, MIN(c.captured_at) AS started_at, MAX(c.captured_at) AS ended_at,
               COUNT(*) AS frame_count
        FROM wear_events AS e
        JOIN wear_event_frames AS f ON f.event_id=e.id
        JOIN captures AS c ON c.id=f.capture_id
        WHERE (? = '' OR c.captured_at >= ?) AND (? = '' OR c.captured_at < ?)
        GROUP BY e.id
        ORDER BY ended_at DESC, e.id DESC LIMIT ?
    """, (start, start, end, end, limit)).fetchall()


def event_capture_ids(db, event_id, limit=6, start="", end=""):
    if limit <= 0 or not has_events(db):
        return []
    rows = db.execute("""
        SELECT c.id
        FROM wear_event_frames AS f JOIN captures AS c ON c.id=f.capture_id
        WHERE f.event_id=? AND (? = '' OR c.captured_at >= ?) AND (? = '' OR c.captured_at < ?)
        ORDER BY c.captured_at, c.id
    """, (event_id, start, start, end, end)).fetchall()
    if len(rows) <= limit:
        return [row[0] for row in rows]
    if limit == 1:
        return [rows[len(rows) // 2][0]]
    return [rows[i * (len(rows) - 1) // (limit - 1)][0] for i in range(limit)]
