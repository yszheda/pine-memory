"""Opt-in board check with a synthetic WAV and example image, no live sensors."""
import argparse
from contextlib import closing
from pathlib import Path
import sys
import tempfile
import time
from unittest.mock import Mock, patch
import wave

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "photo_voice_demo"), str(ROOT / "skills/pine-memory")]


def run(wav):
    import numpy as np
    from maix import image
    import main, map_client, memory_store, point_window, reader, stream_wake

    with wave.open(str(wav)) as audio:
        assert (audio.getnchannels(), audio.getsampwidth(), audio.getframerate()) == (1, 2, 16000)
        samples = np.frombuffer(audio.readframes(audio.getnframes()), dtype="<i2")
    samples = np.pad(samples, (8 * 16000, 2 * 16000))
    window = point_window.Window()
    frame = image.load(str(ROOT / "examples/pointing/item.jpg")).resize(640, 480)
    spotter = stream_wake.detector(allow_point=True)
    verifier = stream_wake.PointVerifier(lambda: None)

    def verify(blocks):
        window.add(frame, checking=True)
        start = time.monotonic()
        accepted = verifier(blocks)
        print("Local verification seconds", round(time.monotonic() - start, 2), flush=True)
        return accepted

    decoder = stream_wake.StreamingWake(spotter, verify)
    for offset in range(0, len(samples) - 799, 800):
        window.add(frame)
        words = np.zeros((800, 4), dtype="<i2")
        words[:, 0] = samples[offset:offset+800]
        match = decoder.feed(stream_wake.mono(words.tobytes(), np))
        if match:
            break
    assert match == stream_wake.POINT_KEYWORD, match
    del decoder, spotter, verifier
    shot = window.take()
    assert shot is not None
    with tempfile.TemporaryDirectory() as tmp, patch.object(main.voice_session, "run") as dialog:
        memory_store.DATABASE = Path(tmp) / "fixture.sqlite"
        demo = Mock()
        demo.touch.read.return_value = (0, 0, False)
        demo.speak_saved_point.side_effect = lambda *args: main.Demo.speak_saved_point(demo, *args)
        with patch.object(main.voice_greeting, "saved_pcm", return_value=None):
            message = main.Demo.quick_memory(demo, shot)
        dialog.assert_not_called()
        assert demo.speak.call_args.args[0] == message and "耳" in message and "杯" in message
        assert len(map_client.synthesize(message)) > 1000
        with closing(memory_store.connect()) as db:
            assert db.execute("SELECT COUNT(*) FROM placements").fetchone()[0] == 1
        row = reader.query([reader.RECENT_VIEW], [], path=memory_store.DATABASE)["results"][0]["records"][0]
        assert row["evidence"] == "auto_view" and "未经本人核对" in row["detail"]
        print("PASS", message, row["detail"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--send-synthetic", action="store_true", required=True)
    parser.add_argument("wav", type=Path)
    run(parser.parse_args().wav)
