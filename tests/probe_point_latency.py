"""Measure real foreground wake, vision, SQLite commit and TTS with synthetic inputs."""
import argparse
from array import array
from contextlib import ExitStack, closing
import json
import os
from pathlib import Path
import shlex
import sys
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "photo_voice_demo"), str(ROOT / "skills/pine-memory")]


class Timeline:
    def __init__(self):
        self.times = {}

    def mark(self, name):
        self.times[name] = time.monotonic()

    def result(self, end):
        return {name: round(stamp - end, 3) for name, stamp in self.times.items()}


def probe(wavs, *, cached_ack=False):
    from maix import image
    import main
    import map_client
    import memory_store
    import point_window
    import reader
    import stream_wake
    import view_memory
    import voice_greeting
    import wake

    if not (stream_wake.ROOT / "lib/sherpa_onnx").is_dir():
        raise RuntimeError("Streaming model unavailable; refusing microphone fallback")
    with tempfile.TemporaryDirectory(prefix="pine-point-latency-") as tmp, ExitStack() as patches:
        folder = Path(tmp)
        args = folder / "probe-args.json"
        clock = folder / "last-speech.json"
        audio_clock = folder / "first-pcm.json"
        recorder = folder / "arecord"
        command = shlex.join([sys.executable, str(Path(__file__).resolve()), "--recorder", str(args)])
        recorder.write_text("#!/bin/sh\nexec " + command + "\n")
        recorder.chmod(0o700)
        speaker = folder / "aplay"
        command = shlex.join([sys.executable, str(Path(__file__).resolve()), "--playback", str(audio_clock)])
        speaker.write_text("#!/bin/sh\nexec " + command + "\n")
        speaker.chmod(0o700)
        patches.enter_context(patch.dict(os.environ, PATH=tmp + os.pathsep + os.environ["PATH"]))
        path = folder / "synthetic.sqlite"
        patches.enter_context(patch.object(memory_store, "DATABASE", path))
        receipt_path = folder / "saved-receipt.wav"
        receipt = None
        if cached_ack:
            voice_greeting.prepare(receipt_path, sentence=voice_greeting.SAVED_GREETING)
            receipt = voice_greeting.saved_pcm(receipt_path)
            assert receipt is not None, "Generated saved receipt is incompatible"
            receipt = main.PLAYBACK_LEAD + receipt
        patches.enter_context(patch.object(voice_greeting, "SAVED_CACHE", receipt_path))
        frame = image.load(str(ROOT / "examples/pointing/item.jpg")).resize(640, 480)
        def read_frame(**_):
            time.sleep(.035)
            return frame.copy()
        scene = SimpleNamespace(read=read_frame, close=lambda: None)
        patches.enter_context(patch.object(main, "camera", SimpleNamespace(Camera=lambda *args, **kwargs: scene)))
        patches.enter_context(patch.object(main, "app", Mock(need_exit=Mock(return_value=False))))
        dialog = patches.enter_context(patch.object(main.voice_session, "run", return_value="clarification"))
        demo = object.__new__(main.Demo)
        demo.screen = SimpleNamespace(show=lambda _: None)
        demo.touch = SimpleNamespace(read=lambda: (0, 0, False))
        demo.width, demo.height, demo.background = 640, 480, image.COLOR_BLACK
        demo.accent = image.COLOR_WHITE
        demo.teaching = False
        demo.hands_free_desk = False
        demo.observer = None
        demo.wake_enabled = True
        image.load_font(main.FONT_NAME, main.FONT, 24)

        actual_poll, actual_take = wake.WakeListener.poll, point_window.Window.take
        actual_warm = getattr(point_window.Window, "warm", None)
        actual_vision, actual_save = map_client.describe_images, view_memory.save
        actual_tts = map_client.synthesize
        actual_playback = main.play_wav
        actual_pcm = getattr(main, "play_pcm", None)

        def poll(listener):
            hit = actual_poll(listener)
            if listener.ready and "wake_ready" not in timer.times:
                timer.mark("wake_ready")
            if hit and listener.point_requested:
                timer.mark("hit")
            return hit

        def take(window):
            timer.mark("select_start")
            shot = actual_take(window)
            timer.mark("selected")
            return shot

        def warm(window):
            if window.hands is not None:
                return
            timer.mark("hand_model_load_start")
            actual_warm(window)
            timer.mark("hand_model_load_end")

        def cue():
            timer.mark("local_cue_requested")

        def vision(*args, **kwargs):
            timer.mark("vision_start")
            result = actual_vision(*args, **kwargs)
            timer.mark("vision_end")
            return result

        def save(*args, **kwargs):
            number = actual_save(*args, **kwargs)
            timer.mark("committed")
            row = reader.query([reader.RECENT_VIEW], [], path=path)["results"][0]["records"][0]
            assert row["photo_id"] == number and row["evidence"] == "auto_view", row
            assert "耳" in row["detail"] and "杯" in row["detail"], row
            timer.mark("query_verified")
            return number

        def speak(text):
            timer.mark("tts_start")
            wav = actual_tts(text)
            timer.mark("tts_ready")
            return wav

        def ready_audio(wav, touch):
            assert len(wav) > 1000
            timer.mark("audio_ready_for_playback")
            audio_clock.unlink(missing_ok=True)
            ok = actual_playback(wav, touch)
            first_pcm = json.loads(audio_clock.read_text())
            timer.times["first_pcm_sink"] = first_pcm[0]
            timer.times["estimated_first_voice"] = sum(first_pcm)
            return ok

        def playback_pcm(pcm, touch):
            if receipt is None or pcm != receipt:
                return actual_pcm(pcm, touch)
            assert "committed" in timer.times and "query_verified" in timer.times
            timer.mark("receipt_pcm_ready")
            audio_clock.unlink(missing_ok=True)
            played = actual_pcm(pcm, touch)
            start, offset = json.loads(audio_clock.read_text())
            timer.times["receipt_pcm_sink"] = start
            timer.times["estimated_receipt_first_voice"] = start + offset
            return played

        for module, name, function in (
            (wake.WakeListener, "poll", poll), (point_window.Window, "take", take),
            (map_client, "describe_images", vision), (view_memory, "save", save),
            (map_client, "synthesize", speak), (main, "play_wav", ready_audio),
        ):
            patches.enter_context(patch.object(module, name, function))
        if actual_warm is not None:
            patches.enter_context(patch.object(point_window.Window, "warm", warm))
            patches.enter_context(patch.object(main, "play_point_cue", cue))
        if cached_ack:
            patches.enter_context(patch.object(main, "play_pcm", playback_pcm))

        try:
            with closing(memory_store.connect()) as db:
                for index, wav in enumerate(wavs, 1):
                    clock.unlink(missing_ok=True)
                    audio_clock.unlink(missing_ok=True)
                    args.write_text(json.dumps([str(wav), str(clock)]))
                    timer = Timeline()
                    timer.mark("started")
                    action, shot = demo.preview(db, "")
                    assert action == "quick" and shot is not None, action
                    message = demo.quick_memory(shot)
                    assert "记住了" in message and "committed" in timer.times, message
                    if cached_ack:
                        assert "receipt_pcm_ready" in timer.times and "estimated_first_voice" in timer.times
                    assert clock.exists(), "No final voiced block was delivered"
                    end, lag = json.loads(clock.read_text())
                    worker = getattr(getattr(demo, "_wake_listener", None), "_process", None)
                    print(json.dumps({"round": index, "worker": worker.pid if worker else None,
                                      "input_lag_s": round(lag, 3),
                                      "relative_to_end": timer.result(end)}, ensure_ascii=False), flush=True)
        finally:
            if hasattr(demo, "stop_wake"):
                demo.stop_wake()
        dialog.assert_not_called()


def playback_sink(clock):
    """Capture aplay input after the real WAV decoder, without using ALSA."""
    start = time.monotonic()
    position = 0
    first = None
    while block := sys.stdin.buffer.read(4096):
        if first is None:
            samples = array("h", block)
            for i, value in enumerate(samples):
                if abs(value) > 240:
                    first = (position + i) / (48000 * 2)
                    clock.write_text(json.dumps([start, first]))
                    break
        position += len(block) // 2
    time.sleep(max(0, position / (48000 * 2) - (time.monotonic() - start)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wav", type=Path, nargs="*")
    parser.add_argument("--send-synthetic", action="store_true")
    parser.add_argument("--cached-ack", action="store_true")
    parser.add_argument("--recorder", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--playback", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.recorder:
        from probe_wake_response import stream
        wav, clock = json.loads(args.recorder.read_text())
        stream(Path(wav), Path(clock))
    elif args.playback:
        playback_sink(args.playback)
    elif args.send_synthetic and args.wav:
        probe([path.resolve(strict=True) for path in args.wav], cached_ack=args.cached_ack)
    else:
        parser.error("use --send-synthetic with at least one WAV")
