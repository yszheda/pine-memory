"""Exercise a repeatable note append on the actual board schema in an isolated directory."""
import argparse
from contextlib import closing
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "photo_voice_demo"), str(ROOT / "integrations/openclaw")]
import memory_store
import notes
from run import reader

ITEM = "合成演练卡片"
PLACE = "黄色展台木盘里"
REQUEST = {"token": "isolated-note-retry-demonstration", "item": ITEM, "place": PLACE}


def run(action, folder):
    root = folder.resolve(strict=True)
    if not any(root.parent == Path(parent) for parent in ("/tmp", "/maixapp/tmp")) or not root.name.startswith(
            "pine-note-isolated."):
        raise ValueError("This probe requires a fresh board scratch directory")
    db = root / "synthetic.sqlite3"
    if action == "init":
        if db.exists():
            raise ValueError("Probe already initialised")
        with closing(memory_store.connect(db)) as connection:
            notes.initialize(connection)
    elif action == "write":
        assert db.is_file()
        outcome = notes.append(db, REQUEST, sample_timeline=False)
        assert outcome["status"] == "saved"
        try:
            notes.append(db, dict(REQUEST, place="不同的位置"), sample_timeline=False)
        except ValueError:
            pass
        else:
            raise AssertionError("The original token accepted a different location")
        print(outcome["cursor"])
    else:
        found = reader.query([ITEM], [], path=db)["results"][0]["records"]
        assert len(found) == 1 and found[0]["detail"] == PLACE and found[0]["source"] == "spoken"
        with closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)) as connection:
            for table, count in (("placements", 1), ("note_receipts", 1), ("captures", 0)):
                assert connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == count
        print("PASS independent readback and retry in board scratch database")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=["init", "write", "read"])
    cli.add_argument("folder", type=Path)
    args = cli.parse_args()
    run(args.action, args.folder)
