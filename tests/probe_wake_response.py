"""Time the actual wake worker from the end of a synthetic utterance.

The recorder shim supplies paced four-channel PCM. No microphone, camera,
network or memory database is used. This measures recognition only.
"""
import argparse
from array import array
import json
import os
from pathlib import Path
import shlex
import signal
import sys
import tempfile
import time
from unittest.mock import patch
import wave

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "photo_voice_demo"))
RATE = 16000
BLOCK = 800


def stream(path, clock):
    # Like arecord, stop quietly when the worker closes its end of the pipe.
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)
    with wave.open(str(path)) as wav:
        if (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) != (1, 2, RATE):
            raise ValueError("Expected mono PCM16 at 16 kHz")
        audio = array("h", wav.readframes(wav.getnframes()))
    if sys.byteorder != "little":
        audio.byteswap()
    last = max(i for i, value in enumerate(audio) if abs(value) > 240)
    # Start with silence and keep feeding silence after the last spoken sample.
    # Record the time we supplied the final voiced block, never recognizer time.
    start = time.monotonic()
    worst_lag = 0.
    for offset in range(-RATE * 2, len(audio) + RATE * 45, BLOCK):
        data = array("h", [0]) * (4 * BLOCK)
        if 0 <= offset < len(audio):
            part = audio[offset:offset + BLOCK]
            data[:4 * len(part):4] = part
        if sys.byteorder != "little":
            data.byteswap()
        due = start + (offset + RATE * 2 + BLOCK) / RATE
        time.sleep(max(0., due - time.monotonic()))
        now = time.monotonic()
        worst_lag = max(worst_lag, now - due)
        if offset <= last < offset + BLOCK:
            clock.write_text(json.dumps([now - (offset + BLOCK - last - 1) / RATE, worst_lag]))
        sys.stdout.buffer.write(data.tobytes())
        sys.stdout.buffer.flush()


def worker_peak(worker):
    try:
        return next(int(line.split()[1]) for line in Path(f"/proc/{worker.pid}/status").read_text().splitlines()
                    if line.startswith("VmHWM:"))
    except (OSError, StopIteration, ValueError):
        return None


def probe(path, expected, *, legacy=False, language="zh"):
    from wake import WakeListener
    from stream_wake import ROOT as model_root, english_available
    if not (model_root / "lib/sherpa_onnx").is_dir():
        raise RuntimeError("Streaming model unavailable; refusing microphone fallback")
    if language == "en" and (legacy or not english_available()):
        raise RuntimeError("English model unavailable or legacy mode selected")
    with tempfile.TemporaryDirectory() as tmp:
        clock = Path(tmp) / "end.json"
        shim = Path(tmp) / "arecord"
        command = shlex.join([sys.executable, str(Path(__file__).resolve()), str(path),
                              "--stream", str(clock)])
        shim.write_text("#!/bin/sh\nexec " + command + "\n")
        shim.chmod(0o700)
        with patch.dict(os.environ, PATH=tmp + os.pathsep + os.environ["PATH"]):
            start = time.monotonic()
            listener = (WakeListener(allow_point=True) if legacy else
                        WakeListener(allow_point=True, warm_point=True, language=language))
            worker = listener._process
            ready = None
            try:
                while time.monotonic() - start < 85:
                    hit = listener.poll()
                    if listener._process is not worker or worker is None:
                        raise AssertionError("Worker failed or restarted during replay")
                    now = time.monotonic()
                    if listener.ready and ready is None:
                        ready = round(now - start, 3)
                    if hit:
                        if not clock.exists():
                            raise AssertionError("Triggered before the utterance finished")
                        end, lag = json.loads(clock.read_text())
                        found = "point" if listener.point_requested else "wake"
                        result = dict(expected=expected, found=found, startup_s=ready,
                                      after_speech_s=round(now-end, 3), input_lag_s=round(lag, 3))
                        if language == "en":
                            result["worker_peak_RSS_kib"] = worker_peak(worker)
                        print(json.dumps(result), flush=True)
                        if found != expected:
                            raise AssertionError("Unexpected action")
                        return
                    if expected == "none" and clock.exists():
                        end, _ = json.loads(clock.read_text())
                        wait = 4 if language == "en" else 32
                        if now - end >= wait and listener.ready:
                            if language == "en":
                                print(json.dumps(dict(expected=expected, found="none", startup_s=ready,
                                                      worker_peak_RSS_kib=worker_peak(worker))), flush=True)
                            else:
                                print(f"No match in {wait} seconds", flush=True)
                            return
                    time.sleep(.01)
                raise AssertionError("Worker timed out")
            finally:
                listener.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wav", type=Path)
    parser.add_argument("--expected", choices=["point", "wake", "none"], default="point")
    parser.add_argument("--legacy", action="store_true", help="Measure the 6.2 two-pass worker")
    parser.add_argument("--english", action="store_true", help="Use a single English model with paced synthetic audio")
    parser.add_argument("--stream", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.stream:
        stream(args.wav, args.stream)
    else:
        probe(args.wav.resolve(strict=True), args.expected, legacy=args.legacy, language="en" if args.english else "zh")
