import sqlite3
from pathlib import Path


DATABASE = Path("/root/.local/share/photo_voice_demo/captures.sqlite3")


def connect(path=None):
    path = DATABASE if path is None else path
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=5)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    try:
        with db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""CREATE TABLE IF NOT EXISTS captures (
                id INTEGER PRIMARY KEY, captured_at TEXT NOT NULL, jpeg BLOB NOT NULL,
                description TEXT, status TEXT NOT NULL, error TEXT)""")
            db.execute("""CREATE TABLE IF NOT EXISTS placements (
                id INTEGER PRIMARY KEY, item TEXT NOT NULL, location TEXT NOT NULL,
                recorded_at TEXT NOT NULL, evidence TEXT NOT NULL)""")
            db.execute("""CREATE TABLE IF NOT EXISTS view_links (
                capture_id INTEGER PRIMARY KEY REFERENCES captures(id),
                placement_id INTEGER NOT NULL UNIQUE REFERENCES placements(id),
                target_x INTEGER NOT NULL, target_y INTEGER NOT NULL)""")
            db.execute("""CREATE TABLE IF NOT EXISTS pointing_views (
                capture_id INTEGER PRIMARY KEY REFERENCES view_links(capture_id) ON DELETE CASCADE,
                place_at TEXT, place_jpeg BLOB, place_x INTEGER, place_y INTEGER)""")
            columns = {row["name"] for row in db.execute("PRAGMA table_info(captures)")}
            if "source" not in columns:
                db.execute("ALTER TABLE captures ADD COLUMN source TEXT NOT NULL DEFAULT 'manual'")
            if "tags" not in columns:
                db.execute("ALTER TABLE captures ADD COLUMN tags TEXT NOT NULL DEFAULT ''")
            db.execute("""CREATE TABLE IF NOT EXISTS object_samples (
                id INTEGER PRIMARY KEY, capture_id INTEGER NOT NULL REFERENCES captures(id),
                name TEXT NOT NULL, UNIQUE(capture_id, name))""")
    except sqlite3.Error:
        db.close()
        raise
    return db


def save_capture(db, captured_at, jpeg, description=None, source="manual", tags=""):
    with db:
        return db.execute(
            "INSERT INTO captures(captured_at,jpeg,description,status,source,tags) VALUES(?,?,?,?,?,?)",
            (captured_at, jpeg, description, "saved" if description is None else "described", source, tags),
        ).lastrowid


def search(db, query="", date="", limit=6, offset=0):
    # instr implements literal substring matching, including Chinese and SQL wildcard characters.
    term = query.strip().lower()
    return db.execute("""
        SELECT id, captured_at, description, status, source, tags FROM captures AS c
        WHERE (? = '' OR instr(lower(COALESCE(description, '') || ' ' || tags), ?) > 0
               OR EXISTS (SELECT 1 FROM object_samples AS s
                          WHERE s.capture_id = c.id AND instr(lower(s.name), ?) > 0))
              AND (? = '' OR substr(captured_at, 1, 10) = ?)
        ORDER BY id DESC LIMIT ? OFFSET ?
    """, (term, term, term, date, date, limit, offset)).fetchall()


def teach(db, captured_at, jpeg, name):
    name = " ".join(name.split()).strip()[:24]
    if not name:
        raise ValueError("请输入物品名称")
    with db:
        if db.execute("SELECT COUNT(*) FROM object_samples").fetchone()[0] >= 40:
            raise ValueError("学习样本已达 40 张")
        capture_id = db.execute("""
            INSERT INTO captures(captured_at,jpeg,description,status,source,tags)
            VALUES(?,?,?,'described','teach',?)
        """, (captured_at, jpeg, f"学习了物品 {name}", name)).lastrowid
        db.execute("INSERT INTO object_samples(capture_id,name) VALUES(?,?)", (capture_id, name))
        return capture_id


def rename_object(db, old_name, new_name):
    old_name = old_name.strip()
    new_name = " ".join(new_name.split()).strip()[:24]
    if not old_name or not new_name or old_name == new_name:
        return 0
    with db:
        rows = db.execute("SELECT capture_id FROM object_samples WHERE name = ?", (old_name,)).fetchall()
        if not rows:
            return 0
        db.executemany("INSERT OR IGNORE INTO object_samples(capture_id,name) VALUES(?,?)",
                       ((row[0], new_name) for row in rows))
        db.execute("DELETE FROM object_samples WHERE name = ?", (old_name,))
        return len(rows)
