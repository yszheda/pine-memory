"""Local wake worker and stock Maix-Speech fallback."""

import os
import signal
from pathlib import Path
from select import select
from subprocess import DEVNULL, Popen, TimeoutExpired
import sys
import time

START_TIMEOUT = 45
HEARTBEAT_TIMEOUT = 8
POINT_CHECK_TIMEOUT = 30
MATCH = 42
POINT_MATCH = 43


def heartbeat(marker=b"1"):
    if "PINE_WAKE_FD" in os.environ:
        try:
            os.write(int(os.environ["PINE_WAKE_FD"]), marker)
        except BrokenPipeError:
            # The viewfinder exited and closed its end of the heartbeat pipe.
            raise SystemExit(0) from None
        except BlockingIOError:
            pass


MODEL = "/root/models/am_3332_192_int8.mud"
KEYWORDS = ["ni3 hao3 song1 guo3", "ni2 hao3 song1 guo3"]
THRESHOLD = 0.24


class WakeListener:
    """Run the blocking SDK calls outside the camera process."""

    def __init__(self, *, allow_point=False, warm_point=False, language="zh"):
        self.reader = None
        self.command = None
        self._process = None
        self.allow_point = allow_point is True
        self.warm_point = self.allow_point and warm_point is True
        self.language = "en" if language == "en" else "zh"
        self.listening = True
        self.ready = False
        self.retry_at = 0
        self.check_at = 0
        self.last_active = None
        self.started_at = 0
        self.point_check_at = None
        self.closed = False
        self.point_requested = False
        self.poll()

    @property
    def checking_point(self):
        return self.point_check_at is not None

    def poll(self):
        self.point_requested = False
        if self.closed or not self.listening:
            return False
        now = time.monotonic()
        if self._process is None:
            if now < self.retry_at:
                return False
            self.reader, writer = os.pipe()
            os.set_blocking(self.reader, False)
            os.set_blocking(writer, False)
            control = None
            try:
                command = "--listen-point" if self.allow_point else "--listen"
                fds = [writer]
                env = dict(os.environ, PINE_WAKE_FD=str(writer))
                env["PINE_WAKE_LANGUAGE"] = self.language
                if self.warm_point:
                    control, self.command = os.pipe()
                    os.set_blocking(self.command, False)
                    fds.append(control)
                    env["PINE_WAKE_CONTROL"] = str(control)
                self._process = Popen(
                    [sys.executable, str(Path(__file__).resolve()), command, str(os.getpid())],
                    stdin=DEVNULL, start_new_session=True, pass_fds=tuple(fds), env=env)
                if self.warm_point:
                    os.write(self.command, b"L")
            except OSError:
                self._stop()
                self.retry_at = now + 3
                return False
            finally:
                os.close(writer)
                if control is not None:
                    os.close(control)
            self.started_at = now
            self.last_active = None
        status = self._process.poll()
        if self.warm_point:
            signals = self._signals()
            events = [signal for signal in signals if signal in b"TW"]
            if events and status is None:
                self.point_requested = events[-1] == ord("T")
                self.ready = self.listening = False
                return True
            if b"1" in signals:
                self._active(now)
        point_expired = self.checking_point and now - self.point_check_at > POINT_CHECK_TIMEOUT
        if status == MATCH or (self.allow_point and status == POINT_MATCH and not point_expired):
            self.point_requested = status == POINT_MATCH
            self.ready = False
            return True
        if not self.warm_point and status is None and now >= self.check_at:
            self.check_at = now + .25
            signals = self._signals()
            if signals:
                markers = signals.replace(b"1", b"")
                if markers.endswith(b"R"):
                    self.point_check_at = None
                elif markers.endswith(b"P") and (not self.checking_point or b"R" in markers):
                    self.point_check_at = now
                self._active(now)
        if self.last_active is not None and now - self.last_active > 4:
            self.ready = False
        if self.checking_point:
            # The first unbiased speech pass also loads its model. Bound the
            # entire check separately from the microphone heartbeat.
            timed_out = now - self.point_check_at > POINT_CHECK_TIMEOUT
        else:
            timed_out = (now - self.started_at > START_TIMEOUT if self.last_active is None
                         else now - self.last_active > HEARTBEAT_TIMEOUT)
        if status is not None or timed_out:
            self._stop()
            self.retry_at = now + 2
            print("Wake listener retry", status, flush=True)
        return False

    def _signals(self):
        try:
            return os.read(self.reader, 4096)
        except BlockingIOError:
            return b""

    def _active(self, now):
        if not self.ready:
            print("Wake listening displayed", flush=True)
        self.ready = True
        self.last_active = now

    def pause(self):
        if not self.warm_point:
            self.close()
            return
        if not self.listening:
            return
        self.listening = self.ready = False
        if self._process is None:
            return
        try:
            os.write(self.command, b"I")
            deadline = time.monotonic() + 1
            while time.monotonic() < deadline:
                if not select([self.reader], [], [], max(0, deadline - time.monotonic()))[0]:
                    break
                signals = self._signals()
                if b"I" in signals:
                    return
                if not signals:
                    break
        except OSError:
            pass
        # An unacknowledged worker cannot be trusted to have released ALSA.
        self._stop()

    def resume(self):
        if not self.warm_point or self.closed or self.listening:
            return
        self.listening = True
        self.started_at = time.monotonic()
        self.last_active = None
        if self.command is not None:
            try:
                os.write(self.command, b"L")
            except OSError:
                self._stop()
        self.poll()

    def close(self):
        self.closed = True
        self.point_requested = False
        self._stop()

    def _stop(self):
        self.point_check_at = None
        process, self._process = self._process, None
        self.ready = False
        if self.command is not None:
            os.close(self.command)
            self.command = None
        if self.reader is not None:
            os.close(self.reader)
            self.reader = None
        if process is None or process.poll() is not None:
            return
        process.terminate()
        try:
            process.wait(timeout=3)
        except TimeoutExpired:
            # Include the recorder if the worker cannot run its own cleanup.
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()


def listen(wav=None, *, parent_pid=None):
    from maix import app, err, nn

    hit = False

    def matched(scores, count):
        nonlocal hit
        if any(scores[i] >= THRESHOLD for i in range(count)):
            print("Wake matched", flush=True)
            hit = True

    if parent_pid is not None and os.getppid() != parent_pid:
        return False
    speech = nn.Speech(MODEL)
    device = nn.SpeechDevice.DEVICE_WAV if wav else nn.SpeechDevice.DEVICE_MIC
    if speech.init(device, wav or "") != err.Err.ERR_NONE:
        raise RuntimeError("本地语音输入初始化失败")
    if speech.kws(KEYWORDS, [THRESHOLD] * len(KEYWORDS), matched, True) != err.Err.ERR_NONE:
        raise RuntimeError("本地唤醒初始化失败")
    print("Wake listener ready", flush=True)
    try:
        while not hit and not app.need_exit():
            if parent_pid is not None and os.getppid() != parent_pid:
                break
            if speech.run(1) < 1:
                break
            heartbeat()
        return hit
    finally:
        speech.dec_deinit(nn.SpeechDecoder.DECODER_KWS)


if __name__ == "__main__" and len(sys.argv) == 3 and sys.argv[1] in ("--listen", "--listen-point"):
    from stream_wake import POINT_KEYWORD, ROOT, listen as stream_listen, listen_warm
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))
    parent = int(sys.argv[2])
    language = os.environ.get("PINE_WAKE_LANGUAGE", "zh")
    if (ROOT / "lib/sherpa_onnx").is_dir():
        if "PINE_WAKE_CONTROL" in os.environ and sys.argv[1] == "--listen-point":
            listen_warm(parent, int(os.environ["PINE_WAKE_CONTROL"]), heartbeat, language=language)
            raise SystemExit(1)
        if language == "en":
            raise SystemExit(1)
        matched = stream_listen(parent, heartbeat, checking=lambda active: heartbeat(b"P" if active else b"R"),
                                allow_point=sys.argv[1] == "--listen-point")
        if matched == POINT_KEYWORD:
            raise SystemExit(POINT_MATCH)
    else:
        if language == "en":
            raise SystemExit(1)
        matched = listen(parent_pid=parent)
    raise SystemExit(MATCH if matched else 1)
