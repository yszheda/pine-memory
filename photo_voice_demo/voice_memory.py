import hmac
import json
from contextlib import closing
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote

import sqlite3

import memory_store
from datetime import datetime


def field(args, key, maximum):
    value = args.get(key)
    if not isinstance(value, str) or not 0 < len(value.strip()) <= maximum:
        raise ValueError(key)
    return value.strip()


def placement(db, args, save):
    item = field(args, "item", 64).removeprefix("我的").strip()
    if not item:
        raise ValueError("item")
    if save:
        location = field(args, "location", 240)
        evidence = field(args, "evidence", 20)
        import view_memory
        # Only view_memory.save can create a new photo-backed confirmation.
        if evidence != "spoken" or not view_memory.concrete(item, "item", 64) or not view_memory.concrete(location, "place", 240):
            raise ValueError("需要具体位置")
        stamp = datetime.now().astimezone().isoformat(timespec="seconds")
        with db:
            db.execute("INSERT INTO placements(item,location,recorded_at,evidence) VALUES(?,?,?,?)",
                       (item, location, stamp, evidence))
        return dict(saved=True, item=item, location=location, recorded_at=stamp)
    rows = db.execute("""
        SELECT item,location,recorded_at,evidence,v.capture_id AS photo_id FROM placements p
        LEFT JOIN view_links v ON v.placement_id=p.id
        WHERE p.id IN (SELECT max(id) FROM placements
                     WHERE instr(lower(item),lower(?)) OR instr(lower(?),lower(item))
                     GROUP BY lower(item))
        ORDER BY julianday(recorded_at) DESC,p.id DESC LIMIT 8""", (item, item)).fetchall()
    return dict(last_known=[dict(row) for row in rows], clarify=len(rows)>1)



PORT = 8789
TOKEN_FILE = Path("/root/.config/pineacam/memory_tool_token")


class MemoryHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        token = TOKEN_FILE.read_text().strip()
        if not hmac.compare_digest(self.headers.get("Authorization", "").encode(),
                                   f"Bearer {token}".encode()):
            self.reply(403, {"error": "无权访问记忆"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 1 <= length <= 4096:
                raise ValueError()
            args = json.loads(self.rfile.read(length))
            if not isinstance(args, dict):
                raise ValueError()
            if self.path == "/search":
                query, day = args.get("query", ""), args.get("date", "")
                if not isinstance(query, str) or not isinstance(day, str):
                    raise ValueError()
                if day in {"today", "yesterday"}:
                    day = (date.today() - timedelta(days=int(day == "yesterday"))).isoformat()
                elif day:
                    day = date.fromisoformat(day).isoformat()
                uri = f"file:{quote(str(memory_store.DATABASE))}?mode=ro"
                with closing(sqlite3.connect(uri, uri=True)) as db:
                    db.row_factory = sqlite3.Row
                    # The voice tool reads text metadata only. JPEGs stay on the device.
                    rows = memory_store.search(db, query[:80], day, limit=5)
                    data = [{"id": row["id"], "time": row["captured_at"],
                             "description": row["description"], "tags": row["tags"],
                             "source": row["source"]} for row in rows]
                self.reply(200, {"records": data})
            elif self.path == "/find_items":
                import item_dialog
                self.reply(200, item_dialog.find(args))
            elif self.path in ("/events", "/album", "/album_status"):
                import memory_dialog
                self.reply(200, memory_dialog.dispatch(self.path, args))
            elif self.path in ("/remember", "/locate"):
                with closing(memory_store.connect()) as db:
                    result = placement(db, args, self.path == "/remember")
                self.reply(200, result)
            elif self.path == "/rename":
                old_name, new_name = args.get("old_name"), args.get("new_name")
                if not isinstance(old_name, str) or not isinstance(new_name, str):
                    raise ValueError()
                with closing(memory_store.connect()) as db:
                    count = memory_store.rename_object(db, old_name, new_name)
                self.reply(200, {"renamed_samples": count})
            else:
                self.reply(404, {"error": "工具不存在"})
        except (TypeError, ValueError):
            self.reply(400, {"error": "参数无效"})
        except sqlite3.Error as exc:
            print(f"Memory store: {exc}", flush=True)
            self.reply(503, {"error": "本地记录暂不可用"})

    def reply(self, code, data):
        payload = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def setup(self):
        self.request.settimeout(4)
        super().setup()


if __name__ == "__main__":
    with closing(memory_store.connect()):
        pass
    with ThreadingHTTPServer(("127.0.0.1", PORT), MemoryHandler) as server:
        server.serve_forever()
