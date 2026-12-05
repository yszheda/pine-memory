"""Run the 6.0 pointing flow on the board with synthetic inputs and private SQLite."""

import argparse
import asyncio
from collections import deque
from contextlib import closing, contextmanager
import json
from pathlib import Path
import re
import secrets
import subprocess
import tempfile
import threading
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.request import Request, urlopen
from http.server import ThreadingHTTPServer

from probe_voice_find_item import exchange
from maix import image
import configure_voice
import desk_voice
import main
import memory_store
import view_ui
import voice_memory
import voice_session

ROOT = Path(__file__).resolve().parents[1]
RECENT = "最近拍照记的物品"


def pcm(path):
    return subprocess.check_output(
        ["/usr/local/bin/ffmpeg", "-nostdin", "-v", "error", "-i", str(path),
         "-ac", "1", "-ar", "16000", "-f", "s16le", "pipe:1"], timeout=8,
    )


def lookup_call(event):
    if event.get("type") != "response.tool_call.done":
        return None
    call = event.get("call") or {}
    args = call.get("arguments")
    if isinstance(args, str):
        args = json.loads(args)
    if not isinstance(args, dict) or not call.get("name"):
        raise RuntimeError("O5 tool request has no arguments or name")
    return event["tool_call_id"], call["name"], args


def function(tool):
    return {"type": "function", "function": {key: tool[key] for key in ("name", "description", "parameters")}}


def request(url, headers, args):
    message = Request(url, json.dumps(args, ensure_ascii=False).encode(), headers)
    with urlopen(message, timeout=3) as response:
        return json.load(response)


class Touch:
    def __init__(self):
        self.events = deque()

    def tap(self, x, y):
        self.events.extend(((0, 0, False), (x, y, True), (0, 0, False)))

    def read(self):
        return self.events.popleft() if self.events else (0, 0, False)


class ScriptedHistory(main.HistoryUI):
    def __init__(self, demo, choices):
        super().__init__(demo)
        self.choices = deque(choices)
        self.titles = []

    def screen(self, title, buttons, *args, **kwargs):
        self.titles.append(title)
        if not self.choices:
            raise RuntimeError(f"unexpected review screen: {title}")
        wanted = self.choices.popleft()
        matches = [button for button in buttons if button[0] == wanted]
        if len(matches) != 1:
            raise RuntimeError(f"{title}: missing expected action {wanted}")
        _, x, y, w, h = matches[0]
        self.demo.touch.tap(x + w // 2, y + h // 2)
        return super().screen(title, buttons, *args, **kwargs)


class Demo(main.Demo):
    def __init__(self, point, choices):
        self.width, self.height = 640, 480
        self.accent = image.Color.from_rgb(93, 233, 183)
        self.background = image.Color.from_rgb(13, 27, 42)
        self.wake_enabled = self.teaching = self.hands_free_desk = False
        self.observer = None
        self.point = point
        self.touch = Touch()
        self.history = ScriptedHistory(self, choices)
        self.screen = SimpleNamespace(show=lambda _: None)
        self.entered = False

    def remember_view(self, item_hint="", place_hint=""):
        self.entered = True
        x, y = self.point
        self.touch.tap(view_ui.LEFT + round(x * .75), view_ui.TOP + round(y * .75))
        return super().remember_view(item_hint, place_hint)


def enter_view(config, audio, frame, point, mode, runtime, saved_name=None):
    choices = {
        "save": ["上传这张帮我认", "确认记住", "回到取景"],
        "same_name": ["上传这张帮我认", "改物品", saved_name[:9] if saved_name else "",
                      "确认记住", "回到取景"],
        "cancel_photo": ["只在本机填", "取消"],
        "cancel_voice": [],
        "disconnect": [],
    }[mode]
    demo = Demo(point, choices)
    ready, disconnected = threading.Event(), threading.Event()
    pending_shown, handed_off = threading.Event(), threading.Event()
    problems = []
    worker = None
    paint = voice_session.show_status

    def status(demo, image_module, label, listening, pending=None, hands_free=False):
        paint(demo, image_module, label, listening, pending, hands_free)
        if listening:
            ready.set()
        if pending == "remember_view":
            pending_shown.set()

    def drive(view_tool):
        def call(event):
            parsed = lookup_call(event)
            if parsed is None:
                return None
            call_id, name, args = parsed
            assert name == desk_voice.VIEW_TOOL_NAME, name
            result = request(view_tool["url"], view_tool["headers"], args)
            assert result["status"] == "pending", result
            return call_id, result

        try:
            assert ready.wait(4), "voice UI never became ready"
            if mode in {"save", "same_name", "disconnect"}:
                asyncio.run(asyncio.wait_for(exchange(config, audio, None, None, "fc",
                    prompt=configure_voice.PROMPT + "\n" + desk_voice.VIEW_PROMPT,
                    tools=[function(view_tool)], custom_call=call, expected="取景",
                    interrupt_after_tool=mode == "disconnect"), timeout=42))
            else:
                # Use the same authenticated endpoint for the two touch-only cancellation cases.
                result = request(view_tool["url"], view_tool["headers"],
                                 {"action": "prepare", "utterance": "帮我记住这个放在这里"})
                assert result["status"] == "pending", result
            assert pending_shown.wait(4), "not shown: go to viewfinder"
            if mode == "disconnect":
                disconnected.set()
            else:
                button = voice_session.CANCEL_OBSERVATION if mode == "cancel_voice" else voice_session.APPLY_OBSERVATION
                x, y, w, h = button
                demo.touch.tap(x + w // 2, y + h // 2)
        except Exception as exc:
            problems.append(exc)
            disconnected.set()

    def start_unit(unit, command):
        folder = Path(command[-1])
        view_tool = json.loads((folder / desk_voice.VIEW_TOOL_FILE).read_text())
        run_dir = runtime / unit.removesuffix(".service")
        run_dir.mkdir()
        (run_dir / "session.log").write_text("o5.session: state -> Ready\n")
        nonlocal worker
        worker = threading.Thread(target=drive, args=(view_tool,), daemon=True)
        worker.start()
        return SimpleNamespace(poll=lambda: 1 if disconnected.is_set() else None)

    def stop_unit(*_):
        handed_off.set()
        return True

    cam = Mock()
    cam.read.return_value = frame
    with patch.object(voice_session, "RUNTIME", runtime), patch.object(
            voice_session, "start_unit", start_unit), patch.object(voice_session, "stop_unit", stop_unit), patch.object(
            voice_session, "mic_active", side_effect=lambda _: not disconnected.is_set()), patch.object(
            voice_session, "show_status", status), patch.object(
            view_ui, "camera", SimpleNamespace(Camera=lambda *args, **kwargs: cam)), patch.object(
            view_ui.app, "need_exit", return_value=False):
        result = voice_session.run(demo)
    assert worker and handed_off.is_set()
    worker.join(3)
    if problems:
        raise problems[0]
    assert not worker.is_alive()
    had_ui = mode in {"save", "same_name", "cancel_photo"}
    assert demo.entered == had_ui, (mode, result, demo.entered)
    if had_ui:
        cam.close.assert_called_once()
    if mode == "disconnect":
        assert result == "语音连接已断开", result
    print("Pointing flow", mode, result, flush=True)
    return result


@contextmanager
def local_memory(folder):
    token = secrets.token_urlsafe(24)
    token_path = folder / "token"
    token_path.write_text(token)
    with patch.object(voice_memory, "TOKEN_FILE", token_path), ThreadingHTTPServer(
            ("127.0.0.1", 0), voice_memory.MemoryHandler) as service:
        worker = threading.Thread(target=service.serve_forever, daemon=True)
        worker.start()
        try:
            yield f"http://127.0.0.1:{service.server_port}/find_items", {"Authorization": "Bearer " + token}
        finally:
            service.shutdown()
            worker.join(2)


def recall(config, audio, previous, folder, old, latest, old_landmark, new_landmark):
    name, _, old_id = old
    _, _, latest_id = latest
    find_tool = next(t for t in config["tools"]["custom"]["http"] if t["name"] == "pineacam_find_items")
    calls = []
    with local_memory(folder) as (url, headers):
        def call(event):
            parsed = lookup_call(event)
            if parsed is None:
                return None
            call_id, tool_name, args = parsed
            assert tool_name == "pineacam_find_items", tool_name
            wanted = [RECENT] if not calls else [name]
            wanted_before = [] if not calls else [f"photo:{latest_id}"]
            assert args["items"] == wanted and args.get("before", []) == wanted_before, args
            result = request(url, headers, {**args, "delegate_confirmed": False})
            record = result["results"][0]["records"][0]
            assert record["photo_id"] == (old_id if calls else latest_id), record
            assert record["evidence"] == "confirmed_view", record
            calls.append(record["cursor"])
            print("Recall evidence", record["cursor"], record["detail"], flush=True)
            return call_id, result

        asyncio.run(asyncio.wait_for(exchange(config, audio, None, None, "fc",
            prompt=configure_voice.PROMPT, tools=[function(find_tool)], custom_call=call,
            expected=new_landmark, followups=[(previous, old_landmark)]), timeout=65))
    assert calls == [f"photo:{latest_id}", f"photo:{old_id}"], calls


def records(path):
    with closing(memory_store.connect(path)) as db:
        return db.execute("""SELECT p.item,p.location,v.capture_id
            FROM view_links v JOIN placements p ON p.id=v.placement_id ORDER BY v.capture_id""").fetchall()


def counts(path):
    with closing(memory_store.connect(path)) as db:
        return tuple(db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                     for table in ("captures", "placements", "view_links"))


def run(audio_folder, *, disconnect_only=False):
    config = json.loads(configure_voice.CONFIG.read_text())
    remember, latest, previous = [pcm(audio_folder / f"{sound}.aiff") for sound in ("remember", "recall", "previous")]
    image.load_font(main.FONT_NAME, main.FONT, 24)
    scene = image.load(str(ROOT / "integrations/openclaw/screen/scene.png"))
    width, height = scene.width() // 2, scene.height()
    frames = [scene.crop(x, (height - width * 3 // 4) // 2, width, width * 3 // 4).resize(640, 480)
              for x in (0, width)]
    points = ((318, 291), (155, 290))
    with tempfile.TemporaryDirectory(prefix="pine-point-e2e-") as directory:
        folder = Path(directory)
        path = folder / "test.sqlite"
        with patch.object(memory_store, "DATABASE", path):
            modes = ("disconnect",) if disconnect_only else ("cancel_voice", "disconnect", "cancel_photo")
            for mode in modes:
                with tempfile.TemporaryDirectory(dir=folder) as runtime:
                    enter_view(config, remember, frames[0], points[0], mode, Path(runtime))
                assert counts(path) == (0, 0, 0), mode
            if disconnect_only:
                print("PASS real O5 socket interruption with zero writes", flush=True)
                return
            previous_record = None
            for index, (frame, point) in enumerate(zip(frames, points)):
                with tempfile.TemporaryDirectory(dir=folder) as runtime:
                    result = enter_view(config, remember, frame, point, "same_name" if index else "save",
                                        Path(runtime), previous_record[0] if previous_record else None)
                assert re.search(r"照片 #\d+", result), result
                if not index:
                    previous_record = records(path)[0]
            rows = records(path)
            assert counts(path) == (2, 2, 2) and len(rows) == 2 and rows[0][0] == rows[1][0], rows
            print("Confirmed records", [tuple(row) for row in rows], flush=True)
            older = next((term for term in ("蓝色", "笔记本", "本子", "书") if term in rows[0][1]), None)
            newer = next((term for term in ("杯", "黄色") if term in rows[1][1]), None)
            assert older and newer and rows[0][1] != rows[1][1], [tuple(row) for row in rows]
            recall(config, latest, previous, folder, *rows, older, newer)
            assert counts(path) == (2, 2, 2)
    print("PASS pointing, explicit confirmation, no-write paths and two-turn O5 recall", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("audio", type=Path, help="directory containing three fixed, synthetic test utterances")
    parser.add_argument("--send-synthetic", required=True, action="store_true")
    parser.add_argument("--disconnect-only", action="store_true")
    args = parser.parse_args()
    run(args.audio, disconnect_only=args.disconnect_only)
