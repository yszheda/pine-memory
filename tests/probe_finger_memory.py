"""Real board vision and session HTTP bridge, synthetic photos and scripted calls only."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
from pathlib import Path
import sys
import tempfile
import time
from types import SimpleNamespace
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/"photo_voice_demo"), str(ROOT/"skills/pine-memory")]


def run():
    from maix import image
    import desk_voice, finger_memory as finger, history_ui, memory_store, reader
    from observation import jpeg_bytes

    sequence = iter(["empty", "item", "place"])
    def capture():
        name = next(sequence)
        if name == "empty":
            scene = image.load(str(ROOT/"integrations/openclaw/screen/scene.png"))
            w, h = scene.width()//2, scene.height()
            frame = scene.crop(w, (h-w*3//4)//2, w, w*3//4).resize(640,480)
        else:
            frame = image.load(str(ROOT/f"examples/pointing/{name}.jpg"))
        shot = finger.Shot("2026-12-04T10:00:00+08:00", jpeg_bytes(frame), finger.local_tip(frame))
        print("Synthetic frame", name, "local joint and tip", shot.tip, flush=True)
        return shot

    s = finger.Session(capture=capture)
    with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(1) as workers, \
         desk_voice.session_tool(Path(tmp), remember_view=True, finger=s) as session:
        memory_store.DATABASE = Path(tmp)/"synthetic.db"
        tool = json.loads((Path(tmp)/desk_voice.VIEW_TOOL_FILE).read_text())
        def call(action, utterance):
            session.ready(True)
            req = Request(tool["url"], json.dumps(dict(action=action,utterance=utterance)).encode(), tool["headers"])
            start = time.monotonic()
            def send():
                with urlopen(req,timeout=30) as response:
                    return json.load(response)
            future = workers.submit(send)
            while not future.done():
                session.ready(True)
                s.pump()
                time.sleep(.02)
            result = future.result()
            print(action,round(time.monotonic()-start,2),result,flush=True)
            return result
        assert call("prepare","帮我拍照记住这个")["status"] == "pending"
        assert call("scan","拍照识别")["status"] == "retry"
        result = call("scan","拍照识别")
        assert "耳" in result["item"] and "杯" in result["place"]
        assert s.object.x < 210 and 65 < s.object.y < 250
        result = call("place","拍这里")
        assert "蓝" in result["place"] and "抽屉" in result["place"]
        assert 320 < s.destination.x < 490 and 70 < s.destination.y < 305
        assert not memory_store.DATABASE.exists()
        assert call("confirm","确认保存")["status"] == "saved"
        row = reader.query([reader.RECENT_VIEW],[],path=memory_store.DATABASE)["results"][0]["records"][0]
        assert "分开" in row["detail"] and "蓝" in row["detail"]
        with closing(memory_store.connect()) as db:
            assert db.execute("SELECT count(*) FROM placements").fetchone()[0] == 1
            assert db.execute("SELECT length(place_jpeg) FROM pointing_views").fetchone()[0] > 1000
            ui = history_ui.HistoryUI(SimpleNamespace(accent=image.Color.from_rgb(93,233,183)))
            choices = iter(["看位置图","隐藏绿框","看物品图","返回"])
            displayed = []
            def choose(title, buttons, lines, photo):
                displayed.append((lines[0][2], jpeg_bytes(photo)))
                return [b[0] for b in buttons].index(next(choices))
            ui.screen = choose
            ui.detail(db,db.execute("SELECT * FROM captures").fetchone())
            assert "所指物品" in displayed[0][0] and "所指位置" in displayed[1][0]
            assert "所指物品" in displayed[3][0] and len({data for _,data in displayed}) == 4
        print("PASS synthetic pointing, paired evidence and unnamed recall",flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--send-synthetic",action="store_true",required=True)
    parser.parse_args()
    run()
