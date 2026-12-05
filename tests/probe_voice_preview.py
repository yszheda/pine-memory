"""Opt-in O5 speech -> live UI -> vision -> spoken exit, without private input.

Use two synthetic images as the camera, Maix rendering, mock microphone readiness
and a disposable process in place of the audio client. Only the session-local
tool is executable. Neither physical microphone nor camera is opened.
"""
import argparse
import asyncio
import base64
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.request import Request, urlopen

from probe_finger_voice import synthesize
from probe_voice_find_item import exchange
import configure_voice, desk_voice, finger_memory, memory_store, voice_preview, voice_session

ROOT = Path(__file__).resolve().parents[1]


def run(memory=False, instant=False, clarify=False):
    from maix import image
    import main
    config = json.loads(configure_voice.CONFIG.read_text())
    turns = ([("帮我拍照记住这个。","prepare","pending","拍照识别"),
              ("拍照识别。","scan","review","耳"),
              ("拍这里。","place","review","蓝"),
              ("确认保存。","confirm","saved","记")] if memory else
             [("你现在看到了什么？","look","seen","杯")])
    if instant:
        turns = [("松果，帮我记住这个放在这里。","prepare","saved","耳")]
    if clarify:
        turns = [("在玄关蓝色盒子里。","correct","saved","蓝")]
    if not clarify:
        turns.append(("关闭对话，不想跟你说了。","finish","ending",""))
    pcm = [synthesize(t[0]) for t in turns]
    image.load_font(main.FONT_NAME,main.FONT,24)
    frames = [image.load(str(ROOT/f"examples/pointing/{n}.jpg")) for n in ("place","item")]
    demo = object.__new__(main.Demo)
    demo.width, demo.height = 640,480
    demo.accent = image.Color.from_rgb(93,233,183)
    demo.background = image.Color.from_rgb(13,27,42)
    demo.observer = None
    demo.touch = SimpleNamespace(read=lambda:(0,0,False))
    rendered = []
    def show(canvas):
        if len(rendered)<2:
            rendered.append(main.jpeg_bytes(canvas))
    demo.screen = SimpleNamespace(show=show)
    camera = Mock()
    def read(**kwargs):
        time.sleep(.07)
        return frames[0 if camera.read.call_count==1 or "scan" in actions else 1]
    camera.read.side_effect = read
    with tempfile.TemporaryDirectory() as tmp, patch.object(voice_preview.Preview,"_open",return_value=camera), \
         patch.object(voice_session,"mic_active",return_value=True):
        folder = Path(tmp)
        memory_store.DATABASE = folder/"unused.db"
        start = time.monotonic()
        lease, log = folder/"alive", folder/"log"
        log.write_text("o5.session: state -> Ready\n")
        voice_session.refresh_lease(lease,start)
        session = finger_memory.Session()
        with desk_voice.session_tool(folder,remember_view=True,finger=session) as bridge:
            view = json.loads((folder/desk_voice.VIEW_TOOL_FILE).read_text())
            if clarify:
                shot = finger_memory.Shot("2026-12-05T12:00:00+08:00",main.jpeg_bytes(frames[1]))
                bridge.resume_draft = (finger_memory.Target(shot,140,195),dict(item="耳机盒",place=""))
                view["_clarification"] = "我看到耳机盒，它放在哪儿？"
            desk = json.loads((folder/desk_voice.TOOL_FILE).read_text())
            voice_session.session_config(configure_voice.CONFIG,folder/"runtime",wake_triggered=True,
                                         observation_tool=desk,view_tool=view)
            runtime = json.loads((folder/"runtime").read_text())
            specs = [t for t in runtime["tools"]["custom"]["http"] if t["name"].startswith("pineacam_")]
            spoken = next(t for t in specs if t["name"]=="pineacam_remember")
            assert spoken["url"].endswith("/remember_spoken")
            tools = [dict(type="function",function={k:t[k] for k in ("name","description","parameters")}) for t in specs]
            prompt = runtime["foreground"]["taskPrompt"]
            actions = []
            def call(event):
                if event["type"]!="response.tool_call.done":
                    return None
                tool = event.get("call") or {}
                assert tool.get("name")==view["name"],"Unexpected tool, blocked"
                args = tool["arguments"]
                if isinstance(args,str):
                    args=json.loads(args)
                print("Synthetic request",args,flush=True)
                assert args["action"]==turns[len(actions)][1]
                if args["action"]=="confirm":
                    assert not memory_store.DATABASE.exists()
                req=Request(view["url"],json.dumps(args).encode(),view["headers"])
                with urlopen(req,timeout=25) as response:
                    result=json.load(response)
                print("Tool",result,flush=True)
                assert result["status"]==turns[len(actions)][2]
                actions.append(args["action"])
                return event["tool_call_id"],result
            def dialog():
                asyncio.run(asyncio.wait_for(exchange(config,pcm[0],None,None,"fc",prompt=prompt,
                    tools=tools,custom_call=call,expected=turns[0][3],interrupt_after_tool=clarify,
                    followups=[(audio,t[3]) for audio,t in zip(pcm[1:],turns[1:])]),timeout=165))
            with ThreadPoolExecutor(1) as pool, subprocess.Popen(["sleep","180"]) as process:
                future=pool.submit(dialog)
                try:
                    app=SimpleNamespace(need_exit=lambda:future.done() and future.exception() is not None)
                    end=voice_session.wait_for_dialog(demo,image,app,"probe",process,lease,log,start,bridge)
                    future.result()
                    assert end=="语音已结束" and bridge.should_end(time.monotonic())
                    assert actions==[t[1] for t in turns]
                    if clarify:
                        assert "蓝" in bridge.receipt and "记住" in bridge.receipt
                    if instant or clarify:
                        import sqlite3
                        with sqlite3.connect(memory_store.DATABASE) as db:
                            rows = db.execute("SELECT item,location,evidence FROM placements").fetchall()
                            assert len(rows)==1 and "耳" in rows[0][0] and ("蓝" if clarify else "杯") in rows[0][1] and rows[0][2]=="auto_view"
                    elif memory:
                        import sqlite3
                        with sqlite3.connect(memory_store.DATABASE) as db:
                            rows = db.execute("SELECT item,location FROM placements").fetchall()
                            assert len(rows)==1 and "耳" in rows[0][0] and "蓝" in rows[0][1]
                            assert db.execute("SELECT length(place_jpeg) FROM pointing_views").fetchone()[0]>1000
                    else:
                        assert not memory_store.DATABASE.exists()
                    camera.close.assert_called_once()
                    assert len(rendered)==2 and rendered[0]!=rendered[1]
                    print("SCREEN",base64.b64encode(rendered[1]).decode(),flush=True)
                    print("PASS live frames",camera.read.call_count,"no taps, returned from dialog",actions,flush=True)
                finally:
                    process.terminate()


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--send-synthetic",action="store_true",required=True)
    parser.add_argument("--memory",action="store_true")
    parser.add_argument("--instant",action="store_true")
    parser.add_argument("--clarify",action="store_true")
    args=parser.parse_args()
    run(args.memory,args.instant,args.clarify)
