"""Play a prepared wake acknowledgment before cloud audio capture starts."""

import os
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path

CACHE = Path("/root/.local/share/photo_voice_demo/voice-greeting-v1.wav")
GREETING = "我在，绿灯亮后请说。"
SAVED_CACHE = CACHE.with_name("voice-point-saved-v1.wav")
SAVED_GREETING = "记住了。"
ENGLISH_CACHE = CACHE.with_name("voice-greeting-en-v1.wav")
ENGLISH_GREETING = "I'm listening. Speak when the light turns green."
ENGLISH_SAVED_CACHE = CACHE.with_name("voice-point-saved-en-v1.wav")
ENGLISH_SAVED_GREETING = "Saved."
SPEAKER = "hw:CARD=Audio,DEV=1"
MAX_SECONDS = 5


def prepare(path=CACHE, *, sentence=GREETING):
    """Synthesize the fixed acknowledgment once and install it atomically."""
    import map_client

    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".voice-greeting-", suffix=".wav", dir=path.parent)
    os.close(fd)
    staged = Path(name)
    try:
        subprocess.run(
            ["/usr/local/bin/ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "wav",
             "-i", "pipe:0", "-ac", "2", "-ar", "48000", "-c:a", "pcm_s16le", str(staged)],
            input=map_client.synthesize(sentence), timeout=15, check=True,
        )
        with wave.open(str(staged)) as audio:
            if not 0 < audio.getnframes() <= MAX_SECONDS * audio.getframerate():
                raise ValueError("Wake acknowledgment has invalid duration")
        staged.replace(path)
    finally:
        staged.unlink(missing_ok=True)


def saved_pcm(path=None):
    """A short, predecoded receipt. Missing or invalid caches use regular TTS."""
    try:
        with wave.open(str(path or SAVED_CACHE)) as audio:
            n = audio.getnframes()
            if (audio.getframerate(), audio.getnchannels(), audio.getsampwidth()) != (48000, 2, 2):
                return None
            if not 0 < n <= 3 * 48000:
                return None
            frames = audio.readframes(n)
            return frames if len(frames) == n * 4 else None
    except (OSError, EOFError, wave.Error):
        return None


def play(demo, app, path=CACHE):
    """Return False if the user cancels the wake conversation."""
    if not path.is_file():
        print("Wake greeting cache missing", flush=True)
        return True
    _, _, held = demo.touch.read()
    try:
        playback = subprocess.Popen(["aplay", "-q", "-D", SPEAKER, str(path)],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        print("Wake greeting playback unavailable", flush=True)
        return True
    deadline = time.monotonic() + MAX_SECONDS + 1
    try:
        while playback.poll() is None and time.monotonic() < deadline:
            _, _, down = demo.touch.read()
            if app.need_exit() or (down and not held):
                return False
            held = down
            time.sleep(0.05)
        if playback.poll() not in (0, None):
            print("Wake greeting playback failed", flush=True)
        return not app.need_exit()
    finally:
        if playback.poll() is None:
            playback.terminate()
            try:
                playback.wait(timeout=0.5)
            except subprocess.TimeoutExpired:
                playback.kill()
                playback.wait(timeout=1)


if __name__ == "__main__":
    prepare(Path(sys.argv[1]) if len(sys.argv) > 1 else CACHE)
