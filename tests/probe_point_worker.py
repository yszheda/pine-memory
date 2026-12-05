"""Exercise the actual wake worker and watchdog using synthetic PCM in place of ALSA."""

import argparse
import os
from pathlib import Path
import shlex
import sys
from tempfile import TemporaryDirectory
import time
from unittest.mock import patch
import wave

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "photo_voice_demo"))
from wake import WakeListener


def stream_pcm(wav):
    import numpy as np

    with wave.open(str(wav)) as audio:
        assert (audio.getnchannels(), audio.getsampwidth(), audio.getframerate()) == (1, 2, 16000)
        samples = np.frombuffer(audio.readframes(audio.getnframes()), dtype="<i2")
    samples = np.pad(samples, (3 * 16000, 2 * 16000))
    for offset in range(0, len(samples) - 799, 800):
        block = np.zeros((800, 4), dtype="<i2")
        block[:, 0] = samples[offset:offset + 800]
        sys.stdout.buffer.write(block.tobytes())
        sys.stdout.buffer.flush()
        time.sleep(.05)


def probe(wav):
    with TemporaryDirectory() as tmp:
        shim = Path(tmp) / "arecord"
        command = shlex.join((sys.executable, str(Path(__file__).resolve()), "--synthetic-pcm", str(wav)))
        shim.write_text(f"#!/bin/sh\nexec {command}\n")
        shim.chmod(0o700)
        with patch.dict(os.environ, PATH=f"{tmp}:{os.environ['PATH']}"):
            started = time.monotonic()
            listener = WakeListener(allow_point=True)
            checking = None
            try:
                while time.monotonic() - started < 55:
                    match = listener.poll()
                    now = time.monotonic()
                    if listener.checking_point and checking is None:
                        checking = now
                        print(f"Point verification started at {now - started:.2f}s", flush=True)
                    if match:
                        assert listener.point_requested and checking is not None
                        assert now - checking <= 30
                        print(f"PASS worker match after {now - checking:.2f}s of verification", flush=True)
                        return
                    time.sleep(.05)
                raise AssertionError("The synthetic full phrase timed out in the wake worker")
            finally:
                listener.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wav", type=Path)
    parser.add_argument("--synthetic-pcm", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    (stream_pcm if args.synthetic_pcm else probe)(args.wav.resolve(strict=True))
