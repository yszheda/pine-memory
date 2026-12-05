"""Replay paced synthetic utterances through one real warm worker, with no sensors."""
import argparse
import json
import os
from pathlib import Path
import shlex
import sys
import tempfile
import time
from unittest.mock import patch

from probe_wake_response import stream
from stream_wake import ROOT as MODEL_ROOT
from wake import WakeListener


def run(fixtures):
    if not (MODEL_ROOT / "lib/sherpa_onnx").is_dir():
        raise RuntimeError("Streaming model unavailable; refusing microphone fallback")
    with tempfile.TemporaryDirectory(prefix="pine-warm-probe-") as tmp:
        folder = Path(tmp)
        clock = folder / "speech-end.json"
        arguments = folder / "args.json"
        shim = folder / "arecord"
        command = shlex.join([sys.executable, str(Path(__file__).resolve()), "--record", str(arguments)])
        shim.write_text("#!/bin/sh\nexec " + command + "\n")
        shim.chmod(0o700)
        listener = None
        with patch.dict(os.environ, PATH=tmp + os.pathsep + os.environ["PATH"]):
            try:
                for expected, path in fixtures:
                    clock.unlink(missing_ok=True)
                    arguments.write_text(json.dumps([str(path.resolve(strict=True)), str(clock)]))
                    started = time.monotonic()
                    if listener is None:
                        listener = WakeListener(allow_point=True, warm_point=True)
                        worker = listener._process
                    else:
                        listener.resume()
                    ready = None
                    while time.monotonic() - started < 55:
                        matched = listener.poll()
                        now = time.monotonic()
                        assert listener._process is worker and worker is not None, "Worker restarted"
                        if listener.ready and ready is None:
                            ready = round(now - started, 3)
                        if matched:
                            assert clock.exists(), "Matched before the last voiced block"
                            asserted = "point" if listener.point_requested else "wake"
                            assert asserted == expected, (path.name, expected, asserted)
                            end, _ = json.loads(clock.read_text())
                            print(path.name, asserted, "ready_s", ready, "after_speech_s", round(now - end, 3),
                                  "pid", worker.pid, flush=True)
                            break
                        if expected == "none" and clock.exists() and ready is not None:
                            end, _ = json.loads(clock.read_text())
                            if now - end >= 4:
                                print(path.name, "none", "pid", worker.pid, flush=True)
                                break
                        time.sleep(.015)
                    else:
                        raise AssertionError(f"Timed out waiting for {path.name}: {expected}")
                    listener.pause()
                    assert listener._process is worker, "Pause failed to release microphone"
            finally:
                if listener is not None:
                    listener.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixtures", nargs="*", help="pairs such as point=full.wav wake=wake.wav none=short.wav")
    parser.add_argument("--record", type=Path, help=argparse.SUPPRESS)
    options = parser.parse_args()
    if options.record:
        audio, clock = json.loads(options.record.read_text())
        stream(Path(audio), Path(clock))
    elif options.fixtures:
        pairs = [item.split("=", 1) for item in options.fixtures]
        if any(len(pair) != 2 or pair[0] not in ("point", "wake", "none") for pair in pairs):
            parser.error("expected kind=path where kind is point, wake or none")
        run([(expected, Path(path)) for expected, path in pairs])
    else:
        parser.error("specify at least one synthetic fixture")
