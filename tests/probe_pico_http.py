"""Board-only production handler check using a private fixture and transient loopback port."""
import json
from contextlib import closing
from pathlib import Path
import sys
import tempfile
from threading import Thread
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "photo_voice_demo"))
import memory_store
import voice_memory


def probe(root):
    memory_store.DATABASE = root / "fixture.sqlite"
    voice_memory.TOKEN_FILE = root / "token"
    voice_memory.TOKEN_FILE.write_text("pico-probe-token")
    with closing(memory_store.connect()) as db, db:
        db.execute("INSERT INTO placements VALUES(7,?,?,?,?)",
                   ("耳机", "玄关白柜第二层", "2026-12-04T08:15:00+08:00", "spoken"))
        db.execute("INSERT INTO placements VALUES(6,?,?,?,?)",
                   ("耳机", "书房红盒", "2026-12-03T19:10:00+08:00", "spoken"))
        memory_store.save_capture(db, "2026-12-04T09:30:00+08:00", b"synthetic-image-marker",
                                  "工牌放在黑色背包旁")
    with voice_memory.ThreadingHTTPServer(("127.0.0.1", 0), voice_memory.MemoryHandler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()

        def find(question, items, before=None, consent=True):
            request = {"question": question, "items": items, "delegate_confirmed": consent}
            if before:
                request["before"] = before
            req = Request(f"http://127.0.0.1:{server.server_port}/find_items",
                          json.dumps(request).encode(), {
                              "Content-Type": "application/json",
                              "Authorization": "Bearer pico-probe-token",
                          })
            with urlopen(req, timeout=20) as response:
                return json.load(response)

        try:
            question = "我要出门了，耳机、工牌和雨伞在哪里？"
            items = ["耳机", "工牌", "雨伞"]
            local = find(question, items, consent=False)
            assert local["backend"] == "local" and local["delegation"] == "not_requested"
            result = find(question, items)
            print("three items:", result)
            assert result["backend"] == "picoclaw"
            assert all(word in result["answer"] for word in ("玄关白柜第二层", "#1", "没有匹配记录"))
            newest = result["results"][0]["cited"][0]
            assert newest == "placement:7"
            previous = find("耳机上一次在哪里？", ["耳机"], [newest])
            print("previous:", previous)
            assert previous["backend"] == "picoclaw" and "书房红盒" in previous["answer"]
            assert "玄关白柜" not in previous["answer"]
        finally:
            server.shutdown()
            thread.join()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="pine-pico-http-") as directory:
        probe(Path(directory))
