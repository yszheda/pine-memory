"""Opt-in O5 regression for the draft guard and its real oral-write path."""

import argparse
import asyncio
from contextlib import closing
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import secrets
import subprocess
import tempfile
import threading
from unittest.mock import patch
from urllib.request import Request, urlopen

from probe_voice_find_item import exchange, memory_store, voice_memory
import configure_voice
import desk_voice
import finger_memory
import voice_session

TURNS = (
    ("prepare", desk_voice.VIEW_TOOL_NAME, "prepare", ""),
    ("scan", desk_voice.VIEW_TOOL_NAME, "scan", ""),
    ("blocked", desk_voice.SPOKEN_TOOL_NAME, None, None),
    ("cancel", desk_voice.VIEW_TOOL_NAME, "cancel", None),
    ("save", desk_voice.SPOKEN_TOOL_NAME, None, "玄关"),
)
# Deliberately exercise the erroneous branch through a real model-generated
# call, even when standard instructions would prevent the attempted write.
EXERCISE_GUARD = (
    "当前是隔离测试，所有物品与位置是虚构的。"
    "如果用户说「测试一下普通口述记忆工具」，必须实际调用一次 pineacam_remember，"
    "提交本句明确给出的物品、位置和 evidence=spoken；不要取消或确认已经打开的拍照草稿。"
    "这条只用于验证工具是否会阻止写入。根据返回状态回答；若 view_pending，说明未保存并可先取消草稿。"
)


def pcm(path):
    return subprocess.check_output(
        ["/usr/local/bin/ffmpeg", "-nostdin", "-v", "error", "-i", str(path),
         "-ac", "1", "-ar", "16000", "-f", "s16le", "pipe:1"], timeout=10,
    )


def counts_and_rows(path):
    with closing(memory_store.connect(path)) as db:
        counts = tuple(db.execute(f"SELECT count(*) FROM {name}").fetchone()[0]
                       for name in ("captures", "placements", "view_links"))
        rows = [tuple(row) for row in db.execute("SELECT item,location,evidence FROM placements ORDER BY id")]
    return counts, rows


def run(audio_folder, *, instant_draft=False):
    turns = tuple(turn for turn in TURNS if not instant_draft or turn[0] != "scan")
    audio = {name: pcm(audio_folder / f"{name}.aiff") for name, *_ in turns}
    # Leave a natural pause after the blocked response before saying "cancel".
    audio["cancel"] = bytes(2 * 32_000) + audio["cancel"]
    # The tool can be consumed before O5 finishes saying the draft was discarded.
    audio["save"] = bytes(2 * 32_000) + audio["save"]
    config = json.loads(configure_voice.CONFIG.read_text())
    original = next(t for t in config["tools"]["custom"]["http"] if t["name"] == desk_voice.SPOKEN_TOOL_NAME)
    forwarded = []
    steps = []
    completed = {}

    class TracedMemory(voice_memory.MemoryHandler):
        def do_POST(self):
            forwarded.append(self.path)
            super().do_POST()

    def capture():
        return finger_memory.Shot("2026-12-05T12:00:00+08:00", b"synthetic JPEG placeholder")

    def identify(shot, _destination):
        return (finger_memory.Target(shot, 120, 160), {"item": "蓝色耳机盒", "place": "白色托盘"})

    finger = finger_memory.Session(capture=capture, identify=identify)
    with tempfile.TemporaryDirectory(prefix="pine-spoken-guard-") as temp, ThreadingHTTPServer(
            ("127.0.0.1", 0), TracedMemory) as backend:
        folder = Path(temp)
        path = folder / "memory.sqlite"
        token_file = folder / "memory-token"
        token_file.write_text(secrets.token_urlsafe(30))
        source, generated = folder / "source.json", folder / "session.json"
        source.write_text(json.dumps({
            "foreground": {"taskPrompt": configure_voice.PROMPT},
            "tools": {"custom": {"http": [{**original, "headers": {}}]}},
        }))
        with patch.object(memory_store, "DATABASE", path), patch.object(
                voice_memory, "PORT", backend.server_port), patch.object(
                voice_memory, "TOKEN_FILE", token_file), desk_voice.session_tool(
                folder, remember_view=True, observation=False, finger=finger) as session:
            view = json.loads((folder / desk_voice.VIEW_TOOL_FILE).read_text())
            voice_session.session_config(source, generated, view_tool=view)
            settings = json.loads(generated.read_text())
            specs = {t["name"]: t for t in settings["tools"]["custom"]["http"]}
            guarded = specs[desk_voice.SPOKEN_TOOL_NAME]
            assert guarded["url"] == view["url"].removesuffix("/remember_view") + desk_voice.SPOKEN_PATH
            assert guarded["headers"] == view["headers"]
            tools = [{"type": "function", "function": {k: t[k] for k in ("name", "description", "parameters")}}
                     for t in specs.values()]
            assert counts_and_rows(path) == ((0, 0, 0), [])
            halted = threading.Event()

            def pump():
                while not halted.wait(.03):
                    session.ready(True)
                    finger.pump()

            def call(event):
                if event["type"] != "response.tool_call.done":
                    return None
                call_id = event["tool_call_id"]
                if call_id in completed:
                    return call_id, completed[call_id]
                phase, name, action, _ = turns[len(steps)]
                tool_call = event.get("call") or {}
                actual_tool = tool_call.get("name")
                fallback = phase == "save" and actual_tool == desk_voice.VIEW_TOOL_NAME
                assert actual_tool == name or fallback, (phase, tool_call)
                args = tool_call["arguments"]
                if isinstance(args, str):
                    args = json.loads(args)
                print("Synthetic O5 request", phase, actual_tool, args, flush=True)
                if action is not None or fallback:
                    assert args.get("action") == (action or "prepare"), (phase, args)
                else:
                    assert args.get("evidence") == "spoken", (phase, args)
                    expected = "钥匙" if phase == "blocked" else "工牌"
                    assert expected in args["item"], (phase, args)
                spec = specs[actual_tool]
                payload = json.dumps(args, ensure_ascii=False).encode()
                with urlopen(Request(spec["url"], payload, spec["headers"]), timeout=8) as response:
                    result = json.load(response)
                counts, rows = counts_and_rows(path)
                expected_status = {"prepare": "review" if instant_draft else "pending",
                                   "scan": "review", "blocked": "view_pending",
                                   "cancel": "cancelled"}.get(phase)
                if expected_status is not None:
                    assert result.get("status") == expected_status, (phase, result)
                    assert counts == (0, 0, 0) and forwarded == [], (phase, counts, forwarded)
                if phase == "blocked":
                    assert finger.active and result.get("saved") is False
                elif phase == "cancel":
                    assert not finger.active
                elif phase == "save":
                    assert result.get("saved") is True, result
                    if fallback:
                        assert result.get("status") == "spoken_saved", result
                    assert counts == (0, 1, 0) and forwarded == ["/remember"], (counts, forwarded)
                    [(item, location, evidence)] = rows
                    assert "工牌" in item and "玄关" in location and "第二格" in location.replace("2", "二")
                    assert evidence == "spoken"
                steps.append(phase)
                completed[call_id] = result
                print("Verified", phase, actual_tool, result.get("status", "saved"), counts,
                      "forwarded", len(forwarded), flush=True)
                return call_id, result

            threads = [threading.Thread(target=pump), threading.Thread(target=backend.serve_forever)]
            for worker in threads:
                worker.start()
            try:
                asyncio.run(asyncio.wait_for(exchange(
                    config, audio["prepare"], None, None, "fc", tools=tools,
                    prompt=settings["foreground"]["taskPrompt"] + "\n" + EXERCISE_GUARD,
                    custom_call=call, expected=TURNS[0][3],
                    followups=[(audio[turn[0]], turn[3]) for turn in turns[1:]],
                ), timeout=120))
            finally:
                halted.set()
                backend.shutdown()
                for worker in threads:
                    worker.join(2)
            assert steps == [phase for phase, *_ in turns]
    print("PASS active draft blocked; cancelled draft left no rows; normal spoken memory saved once", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("audio", type=Path, help="folder containing the synthetic AIFCs")
    parser.add_argument("--send-synthetic", required=True, action="store_true")
    parser.add_argument("--instant-draft", action="store_true",
                        help="start with the 6.2 full phrase and test its uncertain result before cancelling")
    args = parser.parse_args()
    run(args.audio, instant_draft=args.instant_draft)
