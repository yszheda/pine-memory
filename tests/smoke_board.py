"""Exercise authenticated tools with isolated storage and a synthetic board JPEG."""
import json
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from contextlib import closing
from pathlib import Path
from datetime import datetime

sys.path.insert(0, "/maixapp/apps/photo_voice_demo")
import memory_store, voice_memory, wear, recall_image, gallery
from maix import image


def run(root):
    memory_store.DATABASE = root / "test.db"
    recall_image.ALBUM = root / "album"
    voice_memory.TOKEN_FILE = root / "token"
    voice_memory.TOKEN_FILE.write_text("temporary-local-test")
    jpeg = subprocess.check_output(["/usr/local/bin/ffmpeg","-v","error","-f","lavfi",
        "-i","testsrc=size=640x480","-frames:v","1","-threads","1","-c:v","mjpeg","-f","image2pipe","pipe:1"])
    with closing(memory_store.connect()) as db:
        wear.initialize(db)
        wear.Recorder(db).save(datetime.now().astimezone().isoformat(), jpeg)
    with voice_memory.ThreadingHTTPServer(("127.0.0.1",0),voice_memory.MemoryHandler) as server:
        threading.Thread(target=server.serve_forever,daemon=True).start()
        def call(path, **args):
            req = urllib.request.Request(f"http://127.0.0.1:{server.server_port}/"+path,
                json.dumps(args).encode(), {"Authorization":"Bearer temporary-local-test"})
            with urllib.request.urlopen(req,timeout=8) as response:
                return json.load(response)
        try:
            assert call("remember",item="车钥匙",location="玄关白柜",evidence="spoken")["saved"]
            period = dict(start="today",end="today")
            assert call("events",**period)["events"][0]["frame_count"] == 1
            assert call("locate",item="钥匙")["last_known"][0]["location"] == "玄关白柜"
            assert call("album",**period)["status"] == "submitted"
            for _ in range(100):
                result = call("album_status")
                if result["status"] != "running":
                    break
                time.sleep(.3)
            print(result)
            photo = image.load(str(recall_image.latest()))
            assert photo.width() and photo.height()
            entries, more = gallery.album_page(recall_image.ALBUM, 0)
            assert len(entries) == 1 and not more
            with closing(memory_store.connect()) as db:
                originals = gallery.original_rows(db, entries[0].frames)
                assert len(originals) == 1
                assert next(iter(originals.values()))["source"] == "wear"
            print("PASS",photo.width(),photo.height(), "gallery source resolved")
        finally:
            server.shutdown()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(dir="/root") as folder:
        run(Path(folder))
