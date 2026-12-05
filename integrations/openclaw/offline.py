"""Rehearse the real SQLite lookup on disposable examples without a device."""
from contextlib import closing
from datetime import datetime
from pathlib import Path
import re
import sqlite3
import tempfile

from run import fixture, lookup, trace


def rehearse(db):
    print("松果记忆 · 离线演练。仅使用临时样例，不连接相机、OpenClaw 或云端。")
    print("输入「耳机 工牌 雨伞」查询，「耳机 上一次」追溯。")
    print("输入「记 耳机 红色背包」模拟口述。直接回车退出并清除演练记录。")
    anchors = {}
    last = None
    while True:
        try:
            line = input("离线 > ").strip().rstrip("？?")
        except EOFError:
            return
        if not line:
            return
        if line.startswith("记 "):
            parts = line.split(maxsplit=2)
            if len(parts) != 3:
                print("请同时写物品和位置，例如「记 钥匙 门口」。")
                continue
            _, name, place = parts
            with closing(sqlite3.connect(db)) as conn, conn:
                conn.execute("INSERT INTO placements(recorded_at,item,location,evidence) VALUES(?,?,?,?)",
                             (datetime.now().astimezone().isoformat(), name, place, "spoken"))
            line = name
        previous = re.fullmatch(r"(.*?)上一次(?:呢)?", line)
        if previous:
            name = previous[1].strip() or last
            if name not in anchors:
                print("请先查具体物品，再输入「物品名 上一次」。")
                continue
            data = dict(items=[name], before=[anchors[name]])
        else:
            data = dict(items=re.split(r"[、，,\s]+", line))
        result = lookup(data, db, None)
        trace(data, result, offline=True)
        last = data["items"][0] if len(data["items"]) == 1 else None
        for item in result.get("results", []):
            if item.get("records"):
                anchors[item["item"]] = item["records"][0]["cursor"]


def main():
    with tempfile.TemporaryDirectory(prefix="pine-rehearsal-") as folder:
        db = Path(folder) / "sample.sqlite3"
        fixture(db)
        rehearse(db)


if __name__ == "__main__":
    main()
