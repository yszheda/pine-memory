"""Verify production session, real loopback tool HTTP, and wall-clock behavior in isolation."""

import json
import sys
import threading
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "photo_voice_demo"))
import desk_voice
import voice_session

CASES = ("start", "voice_cancel", "touch_cancel", "start_disconnect", "stop_disconnect")


class Touch:
    def __init__(self):
        self.pressed = threading.Event()

    def read(self):
        return 285, 370, self.pressed.is_set()


class Demo:
    hands_free_desk = True

    def __init__(self, observing):
        self.touch = Touch()
        self.observing = observing
        self.changes = []

    def draw(self, *_):
        pass

    def set_desk_observation(self, enabled):
        self.observing = enabled
        self.changes.append((enabled, time.monotonic()))
        return "观察已开启" if enabled else "观察已停止"


def tool_post(tool, command):
    data = json.dumps({"action": command}).encode()
    with urlopen(Request(tool["url"], data, tool["headers"]), timeout=2) as response:
        return json.load(response)["status"]


def exercise(case):
    before = time.monotonic()
    demo = Demo(case == "stop_disconnect")
    ready = threading.Event()
    countdown = threading.Event()
    disconnected = threading.Event()
    closed = threading.Event()
    labels, calls, failures = [], [], []
    command_at = []
    stopped_at = []
    worker = None

    def show_status(_demo, _image, label, connected, *_):
        labels.append(label)
        if connected:
            ready.set()
        if "秒后开启" in label:
            countdown.set()

    def send(request):
        assert ready.wait(4), "session never became ready"
        command = "stop" if case == "stop_disconnect" else "start"
        command_at.append(time.monotonic())
        calls.append(tool_post(request, command))
        if case == "start":
            return
        if command == "start":
            assert countdown.wait(2), "start never produced a countdown"
        if case == "voice_cancel":
            time.sleep(.5)
            calls.append(tool_post(request, "cancel"))
            assert not closed.wait(4.25), "cancel unexpectedly ended the conversation"
            demo.touch.pressed.set()
        elif case == "touch_cancel":
            time.sleep(.5)
            demo.touch.pressed.set()
        else:
            disconnected.set()

    def drive(request):
        try:
            send(request)
        except Exception as exc:
            failures.append(exc)
            disconnected.set()

    with TemporaryDirectory(prefix="pine-observation-probe-") as directory:
        def start_unit(unit, command):
            folder = Path(command[-1])
            runtime = Path(directory) / unit.removesuffix(".service")
            runtime.mkdir()
            (runtime / "session.log").write_text("o5.session: state -> Ready\n")
            request = json.loads((folder / desk_voice.TOOL_FILE).read_text())
            nonlocal worker
            worker = threading.Thread(target=drive, args=(request,), daemon=True)
            worker.start()
            return SimpleNamespace(poll=lambda: 1 if disconnected.is_set() else None)

        def stop_unit(*_):
            stopped_at.append(time.monotonic())
            closed.set()
            return True

        maix = SimpleNamespace(app=SimpleNamespace(need_exit=lambda: time.monotonic() - before > 12),
                               image=None)
        with patch.dict(sys.modules, {"maix": maix}), patch.object(
                voice_session, "RUNTIME", Path(directory)), patch.object(
                voice_session, "start_unit", start_unit), patch.object(
                voice_session, "stop_unit", stop_unit), patch.object(
                voice_session, "mic_active", side_effect=lambda _: not disconnected.is_set()), patch.object(
                voice_session, "show_status", show_status):
            result = voice_session.run(demo)
        assert worker is not None
        worker.join(5)

    if failures:
        raise failures[0]
    assert not worker.is_alive(), "tool driver did not exit"
    assert ready.is_set() and stopped_at, "session lifecycle was not exercised"
    if case == "start":
        assert calls == ["pending"] and demo.observing
        [(enabled, change_at)] = demo.changes
        assert enabled and change_at >= stopped_at[0]
        elapsed = change_at - command_at[0]
        assert 3.95 <= elapsed <= 5.2, elapsed
        for tick in (4, 3, 2, 1):
            assert any(label.startswith(f"{tick} 秒") for label in labels), labels
        print(f"start: 4/3/2/1 displayed, applied after {elapsed:.2f}s and after shutdown")
    elif case == "stop_disconnect":
        assert calls == ["stop_locked"] and not demo.observing
        [(enabled, change_at)] = demo.changes
        assert not enabled and change_at >= stopped_at[0] and result == "观察已停止"
        print("stop -> disconnect: observing cleared, no touch")
    else:
        assert not demo.changes and not demo.observing
        if case == "voice_cancel":
            assert calls == ["pending", "cancelled"]
        if case == "start_disconnect":
            assert result == "语音连接已断开"
        print(f"{case}: no observer started")


if __name__ == "__main__":
    for scenario in sys.argv[1:] or CASES:
        exercise(scenario)
