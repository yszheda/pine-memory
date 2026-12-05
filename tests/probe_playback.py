"""Board-only speaker check with quiet generated audio and simulated touch."""
import io
import math
import struct
import sys
import time
import wave
from pathlib import Path

sys.path.insert(0, "/maixapp/apps/photo_voice_demo")
from main import play_wav


class Touch:
    def __init__(self, stop):
        self.stop = stop
        self.start = None

    def read(self):
        now = time.monotonic()
        if self.start is None:
            self.start = now
        return 0, 0, self.stop and now - self.start > .2


def tone(seconds):
    data = io.BytesIO()
    with wave.open(data, "wb") as out:
        out.setparams((1, 2, 16000, 0, "NONE", ""))
        out.writeframes(b"".join(struct.pack("<h", int(450*math.sin(i*math.tau*440/16000)))
                                 for i in range(int(16000*seconds))))
    return data.getvalue()


if __name__ == "__main__":
    assert play_wav(tone(.25), Touch(False))
    touch = Touch(True)
    assert not play_wav(tone(4), touch)
    assert time.monotonic() - touch.start < 3
    print("PASS speaker drain and early stop")
