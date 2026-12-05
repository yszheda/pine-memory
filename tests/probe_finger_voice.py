"""Opt-in multi-turn O5 protocol probe with synthetic speech and camera results.

On the board, pass --send-synthetic and --case walkthrough or commands. The
probe uses a temporary SQLite database and never launches Harness or MaixPy.
"""
import argparse
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
from pathlib import Path
import subprocess
import tempfile
import threading
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from probe_voice_find_item import exchange, map_client, memory_store
import configure_voice
import desk_voice
import finger_memory
import voice_session


STAMP = "2026-12-04T10:00:00+08:00"
ITEM = "蓝色耳机盒"
PLACE = "白色托盘"
SCENE = "紫色积木"
FINISH = ("关闭对话，不想跟你说了。", "finish", "ending", "对话")
CASES = {
    "walkthrough": [
        ("帮我拍照记住这个。", "prepare", "pending", "拍照识别"),
        ("拍照识别。", "scan", "review", ITEM),
        ("拍这里。", "place", "review", "透明收纳盒"),
        (f"位置改成{PLACE}。", "correct", "review", PLACE),
        ("确认保存。", "confirm", "saved", PLACE),
        FINISH,
    ],
    "commands": [
        ("你现在看到了什么？", "look", "seen", SCENE),
        FINISH,
    ],
}


def synthesize(phrase):
    pcm = subprocess.run(
        ["/usr/local/bin/ffmpeg", "-nostdin", "-v", "error", "-f", "wav", "-i", "pipe:0",
         "-ac", "1", "-ar", "16000", "-f", "s16le", "pipe:1"],
        input=map_client.synthesize(phrase), stdout=subprocess.PIPE, check=True, timeout=12,
    ).stdout
    if not pcm:
        raise RuntimeError("Synthetic speech is empty")
    return pcm


def run(case):
    turns = CASES[case]
    config = json.loads(configure_voice.CONFIG.read_text())
    print("Synthesizing fixed test phrases for", case, flush=True)
    with ThreadPoolExecutor(max_workers=2) as pool:
        audio = list(pool.map(synthesize, (phrase for phrase, *_ in turns)))
    photos = []

    def fixture_photo():
        photos.append(len(photos) + 1)
        return finger_memory.Shot(STAMP, b"\xff\xd8fixture\xff\xd9")

    def fixture_identify(shot, destination):
        values = {"item": "", "place": "透明收纳盒"} if destination else {"item": ITEM, "place": "绿色桌面"}
        return finger_memory.Target(shot, 120, 160), values

    finger = finger_memory.Session(capture=fixture_photo, identify=fixture_identify)
    with tempfile.TemporaryDirectory(prefix="pine-finger-probe-") as temp:
        folder = Path(temp)
        with patch.object(memory_store, "DATABASE", folder / "sample.sqlite"), patch.object(
                finger_memory, "describe_now", return_value=f"当前画面有一块{SCENE}。"), \
                patch.object(desk_voice, "forward_spoken", return_value=(503, {"saved": False})) as forwarded, \
                desk_voice.session_tool(folder, remember_view=True, observation=False, finger=finger) as session:
            view = json.loads((folder / desk_voice.VIEW_TOOL_FILE).read_text())
            spoken = next(t for t in config["tools"]["custom"]["http"] if t["name"] == desk_voice.SPOKEN_TOOL_NAME)
            base, runtime = folder / "base", folder / "runtime"
            base.write_text(json.dumps({"foreground": {"taskPrompt": configure_voice.PROMPT},
                                        "tools": {"custom": {"http": [{**spoken, "headers": {}}]}}}))
            voice_session.session_config(base, runtime, view_tool=view)
            settings = json.loads(runtime.read_text())
            prompt = settings["foreground"]["taskPrompt"]
            specs = {t["name"]: t for t in settings["tools"]["custom"]["http"]}
            tools = [dict(type="function", function={k:t[k] for k in ("name", "description", "parameters")})
                     for t in specs.values()]
            completed = {}
            actions = []

            def post(spec, args):
                request = Request(spec["url"], json.dumps(args).encode(), spec["headers"])
                try:
                    with urlopen(request, timeout=5) as response:
                        return json.load(response)
                except HTTPError as exc:
                    raise RuntimeError(f"Local tool rejected the synthetic request ({exc.code})") from None

            def call(event):
                if event["type"] != "response.tool_call.done":
                    return None
                call_id = event["tool_call_id"]
                if call_id in completed:
                    return call_id, completed[call_id]
                tool = event.get("call") or {}
                name = tool.get("name")
                if name not in specs or len(actions) >= len(turns):
                    raise RuntimeError("O5 attempted a tool outside the synthetic fixture")
                args = tool.get("arguments", {})
                if isinstance(args, str):
                    args = json.loads(args)
                _, action, status, _ = turns[len(actions)]
                print("O5 synthetic arguments:", args, flush=True)
                if name == desk_voice.SPOKEN_TOOL_NAME:
                    result = post(specs[name], args)
                    if result.get("status") != "view_pending" or result.get("saved") is not False:
                        raise RuntimeError("O5 chose spoken memory outside the active synthetic draft")
                    print("Blocked O5 spoken write during the draft", flush=True)
                    completed[call_id] = result
                    return call_id, result
                if args.get("action") != action:
                    raise RuntimeError(f"O5 chose the wrong action for {action}")
                result = post(specs[name], args)
                if result["status"] != status:
                    raise RuntimeError(f"Synthetic {action} returned {result['status']} instead of {status}")
                if action == "prepare":
                    accidental = post(specs[desk_voice.SPOKEN_TOOL_NAME],
                                      {"item": "合成钥匙", "location": "假抽屉", "evidence": "spoken"})
                    assert accidental.get("status") == "view_pending" and accidental.get("saved") is False
                actions.append(action)
                completed[call_id] = result
                return call_id, result

            quit_pump = threading.Event()

            def pump():
                while not quit_pump.wait(.03):
                    session.ready(True)
                    finger.pump()

            thread = threading.Thread(target=pump)
            thread.start()
            try:
                followups = [(pcm, turn[3]) for pcm, turn in zip(audio[1:], turns[1:])]
                asyncio.run(asyncio.wait_for(exchange(config, audio[0], None, None, "fc", prompt=prompt,
                                                      tools=tools, custom_call=call, expected=turns[0][3],
                                                      followups=followups), timeout=110))
            finally:
                quit_pump.set()
                thread.join()

            with closing(memory_store.connect()) as db:
                rows = db.execute("SELECT item,location FROM placements ORDER BY id").fetchall()
            expected_rows = [(ITEM, PLACE)] if case == "walkthrough" else []
            assert list(map(tuple, rows)) == expected_rows
            assert len(photos) == (2 if case == "walkthrough" else 1)
            assert session.pending() == ("ending", None)
            forwarded.assert_not_called()
            print(f"Verified actions {actions}, fixture frames {len(photos)}, saved records {len(rows)}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--send-synthetic", action="store_true", required=True)
    parser.add_argument("--case", choices=sorted(CASES), default="walkthrough")
    run(parser.parse_args().case)
