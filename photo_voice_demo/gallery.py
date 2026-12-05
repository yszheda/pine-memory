"""Browse saved recollections and resolve their source photographs."""

from dataclasses import dataclass
from datetime import datetime
import json
from pathlib import Path
import stat


PAGE_SIZE = 5
LABELS = {"poster": "回忆海报", "collage": "本地拼图", "ai": "AI 插画"}


@dataclass(frozen=True)
class Source:
    id: int
    captured_at: str
    caption: str


@dataclass(frozen=True)
class Entry:
    path: Path
    title: str
    created: str
    frames: tuple[Source, ...]


def clean(value):
    return " ".join(value.split()) if isinstance(value, str) else ""


def load_entry(path, info=None):
    info = path.stat() if info is None else info
    try:
        metadata = json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        metadata = {}
    if not isinstance(metadata, dict):
        metadata = {}

    sources = {}
    frames = metadata.get("frames")
    if isinstance(frames, list):
        for frame in frames:
            if not isinstance(frame, dict):
                continue
            key = frame.get("id")
            if type(key) is not int or not 0 < key < 2**63:
                continue
            captured_at = clean(frame.get("captured_at")) or clean(frame.get("time"))
            sources.setdefault(key, Source(key, captured_at, clean(frame.get("caption"))))

    mode = clean(metadata.get("mode"))
    title = clean(metadata.get("title")) or LABELS.get(mode, "回忆图")
    created = datetime.fromtimestamp(info.st_mtime).strftime("%m-%d %H:%M")
    return Entry(path, title, created, tuple(sources.values()))


def album_page(folder, page):
    files = []
    for path in folder.glob("*.jpg"):
        try:
            info = path.stat()
        except OSError:
            continue
        if stat.S_ISREG(info.st_mode):
            files.append((path, info))
    files.sort(key=lambda file: (file[1].st_mtime_ns, file[0].name), reverse=True)
    start = page * PAGE_SIZE
    entries = [load_entry(path, info) for path, info in files[start:start + PAGE_SIZE]]
    return entries, len(files) > start + PAGE_SIZE


def original_rows(db, frames):
    if not frames:
        return {}
    ids = tuple(frame.id for frame in frames)
    parameters = ",".join("?" for _ in ids)
    rows = db.execute(
        f"SELECT id,captured_at,description,source FROM captures WHERE id IN ({parameters})",
        ids,
    )
    return {row["id"]: row for row in rows}
