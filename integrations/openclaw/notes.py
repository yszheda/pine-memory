"""Explicit, idempotent note confirmation for the disposable Mac demo database."""
from contextlib import closing
from datetime import datetime, timedelta
import sqlite3


class DeviceClockError(ValueError):
    pass


def fields(item, place):
    values = []
    for value, maximum in ((item, 24), (place, 48)):
        if not isinstance(value, str) or not value.isprintable():
            raise ValueError("请填写具体的物品和位置")
        value = value.strip()
        if (not 0 < len(value) <= maximum or not any(char.isalnum() for char in value)
                or value in {"它", "这个", "这里", "那里", "不确定"}):
            raise ValueError("请填写具体的物品和位置")
        values.append(value)
    return tuple(values)


def initialize(db):
    db.execute("""CREATE TABLE IF NOT EXISTS note_receipts(
        token TEXT PRIMARY KEY, placement_id INTEGER NOT NULL UNIQUE,
        supersedes TEXT, FOREIGN KEY(placement_id) REFERENCES placements(id)
    )""")


def recorded_time(db, sample_timeline):
    now = datetime.now().astimezone()
    floor = db.execute("SELECT max(julianday(t)) FROM (SELECT recorded_at t FROM placements "
                       "UNION ALL SELECT captured_at FROM captures)").fetchone()[0]
    if floor is not None:
        latest = datetime.fromtimestamp(round((floor - 2440587.5) * 86400)).astimezone()
        if sample_timeline:
            now = max(now, latest + timedelta(seconds=1))
        elif latest > now:
            raise DeviceClockError("设备库中有未来时间，校准时间后再补记")
    return now.isoformat(timespec="seconds")


def append(path, proposal, *, sample_timeline=True):
    item, place = fields(proposal.get("item"), proposal.get("place"))
    old = proposal.get("prior")
    supersedes = old["cursor"] if old else None
    with closing(sqlite3.connect(path.resolve(strict=True).as_uri() + "?mode=rw", uri=True, timeout=2)) as db, db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE")
        db.execute("SELECT id,item,location,recorded_at,evidence FROM placements LIMIT 0")
        initialize(db)
        token = proposal["token"]
        recorded = db.execute("""SELECT n.placement_id,p.item,p.location,n.supersedes
            FROM note_receipts n LEFT JOIN placements p ON p.id=n.placement_id WHERE n.token=?""",
                              (token,)).fetchone()
        if recorded:
            number, saved_item, saved_place, saved_prior = recorded
            if (saved_item, saved_place, saved_prior) != (item, place, supersedes):
                raise ValueError("这次确认已用于不同的记录")
        else:
            stamp = recorded_time(db, sample_timeline)
            number = db.execute("INSERT INTO placements(recorded_at,item,location,evidence) VALUES(?,?,?,?)",
                                (stamp, item, place, "spoken")).lastrowid
            db.execute("INSERT INTO note_receipts(token,placement_id,supersedes) VALUES(?,?,?)",
                       (token, number, supersedes))
            saved_item, saved_place = db.execute("SELECT item,location FROM placements WHERE id=?",
                                                 (number,)).fetchone()
    return {"status": "saved", "cursor": f"placement:{number}", "item": saved_item, "place": saved_place}


def read_receipt(path, token):
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=2)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='note_receipts'").fetchone():
            return None
        row = db.execute("""SELECT p.id,p.item,p.location,p.evidence
            FROM note_receipts n JOIN placements p ON p.id=n.placement_id WHERE n.token=?""",
                         (token,)).fetchone()
    if row is None:
        return None
    number, item, place, source = row
    return {"cursor": f"placement:{number}", "item": item, "place": place, "source": source}


class SampleNotes:
    label = "本次样例库"
    correction = True

    def __init__(self, path):
        self.path = path

    def append(self, proposal):
        return append(self.path, proposal)

    def read_receipt(self, token):
        return read_receipt(self.path, token)
