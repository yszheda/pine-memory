"""Generate fixed synthetic WAVs on macOS, then decode them on MaixCAM2.

Generate with `python3 tests/probe_point_wake.py /tmp/wake-phrase --synthesize`.
Copy the WAVs, this script and the sibling photo_voice_demo source into an
isolated board directory. Run the same command there without --synthesize.
This probe opens only WAV files, never the microphone or camera.
"""

import argparse
from pathlib import Path
import subprocess
import sys
import tempfile
from time import monotonic
import wave

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "photo_voice_demo"))
from stream_wake import POINT_KEYWORD, WAKE_KEYWORD


CUE = "松果，帮我记住这个放在这里"
TINGTING = "Tingting"
EDDY = "Eddy (中文（中国大陆）)"
REED = "Reed (中文（中国大陆）)"

# Additional voices are measured separately from the required fixtures.
FIXTURES = (
    ("full", TINGTING, 175, CUE, POINT_KEYWORD),
    ("full_slow", TINGTING, 145, CUE, POINT_KEYWORD),
    ("full_fast", TINGTING, 220, CUE.replace("，", ""), POINT_KEYWORD),
    ("full_reed", REED, 190, CUE, "measure"),
    ("full_eddy", EDDY, 175, CUE, "measure"),
    ("wake", TINGTING, 175, "你好松果", WAKE_KEYWORD),
    ("short", TINGTING, 175, "松果", None),
    ("incomplete", TINGTING, 175, CUE.removesuffix("里"), None),
    ("nointent", TINGTING, 175, "松果，帮我记住", None),
    ("negative_inner", TINGTING, 175, CUE.replace("帮我", "不要帮我"), None),
    ("negative_fast", TINGTING, 245, CUE.replace("，帮我", "别帮我"), None),
    ("negative_prefix", TINGTING, 175, "不要说" + CUE.replace("，", ""), None),
    ("negative_suffix", TINGTING, 175, CUE + "才怪", None),
    ("quote", TINGTING, 175, "我刚才说" + CUE.replace("，", ""), None),
    ("question", TINGTING, 175, "你说" + CUE.replace("，", "") + "吗", None),
    ("question_suffix", TINGTING, 210, CUE + "吗", None),
    ("wrong_place", TINGTING, 175, CUE.replace("在这里", "在那里"), None),
)


def synthesize(folder):
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as temp:
        aiff = Path(temp) / "synthetic.aiff"
        for name, voice, rate, text, _ in FIXTURES:
            subprocess.run(["say", "-v", voice, "-r", str(rate), "-o", aiff, text], check=True)
            wav = folder / f"{name}.wav"
            subprocess.run(["afconvert", aiff, wav, "-f", "WAVE", "-d", "LEI16@16000"], check=True)
            with wave.open(str(wav)) as rendered:
                if not rendered.getnframes():
                    raise RuntimeError(f"Synthetic voice yielded no samples for {name}")
            aiff.unlink()


def probe(folder, selected):
    import numpy as np
    from stream_wake import PointVerifier, StreamingWake, detector, mono

    spotters = {}
    verifier = PointVerifier(heartbeat=lambda: None)
    failures = 0
    extra = (
        ("after_silence", folder / "full.wav", 8.0, POINT_KEYWORD, True),
        ("wake_default", folder / "wake.wav", .1, WAKE_KEYWORD, False),
        ("full_default", folder / "full.wav", .5, None, False),
    )
    cases = [(name, folder / f"{name}.wav", .1 if name == "wake" else .5, expected, True)
             for name, *_, expected in FIXTURES]
    for name, wav, silence, expected, allow_point in [*cases, *extra]:
        if selected and name not in selected:
            continue
        if allow_point not in spotters:
            spotters[allow_point] = detector(allow_point=allow_point)
        with wave.open(str(wav)) as source:
            assert (source.getnchannels(), source.getsampwidth(), source.getframerate()) == (1, 2, 16000)
            samples = np.frombuffer(source.readframes(source.getnframes()), dtype="<i2")
        assert len(samples) > 0 and np.any(samples), name
        audio = np.pad(samples, (int(silence * 16000), 16000))
        decoder = StreamingWake(spotters[allow_point], verifier if allow_point else None)
        match = None
        started = monotonic()
        for offset in range(0, len(audio) - 799, 800):
            words = np.zeros((800, 4), dtype="<i2")
            words[:, 0] = audio[offset:offset + 800]
            match = decoder.feed(mono(words.tobytes(), np))
            if match:
                break
        measured = expected == "measure" and match in (None, POINT_KEYWORD)
        passed = match == expected or measured
        failures += not passed
        status = "measured" if measured else "ok" if passed else "FAIL"
        print(f"{name}: {match or 'none'} ({status}; "
              f"audio {(offset + 800) / 16000:.2f}s, wall {monotonic() - started:.2f}s)", flush=True)
    return failures


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--synthesize", action="store_true")
    parser.add_argument("--model-dir", type=Path, help="use a local copy of the same Sherpa model")
    parser.add_argument("--only", nargs="+",
                        choices=[name for name, *_ in FIXTURES] + ["after_silence", "wake_default", "full_default"])
    args = parser.parse_args()
    if args.synthesize:
        synthesize(args.folder)
    else:
        if args.model_dir:
            import stream_wake

            stream_wake.ROOT = args.model_dir
        raise SystemExit(bool(probe(args.folder, args.only)))
