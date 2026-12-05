"""Short, RAM-only history of clean frames while listening for a pointing request."""
from collections import deque
from datetime import datetime
import time


class Window:
    def __init__(self):
        self.frames = deque(maxlen=7)
        self.held_at = None
        self.hands = None

    def clear(self):
        self.frames.clear()
        self.held_at = None

    def warm(self):
        if self.hands is None:
            from maix import nn
            from observation import HAND_MODEL
            try:
                self.hands = nn.HandLandmarks(model=HAND_MODEL)
            except (RuntimeError, OSError, ValueError):
                pass

    def release(self):
        self.clear()
        self.hands = None

    def add(self, frame, *, checking=False):
        now = time.monotonic()
        if checking:
            if self.held_at is None:
                self.held_at = now
            if now - self.held_at > 30 or frame is None:
                self.frames.clear()
            return
        if self.held_at is not None:
            self.frames.clear()
            self.held_at = None
        if frame is None:
            self.frames.clear()
        elif not self.frames or now-self.frames[-1][0] >= .4:
            self.frames.append((now,datetime.now().astimezone().isoformat(timespec="seconds"),frame.copy()))

    def take(self):
        try:
            return self.select()
        except (RuntimeError, OSError, ValueError):
            return None

    def select(self):
        now = time.monotonic()
        reference = self.held_at if self.held_at is not None else now
        candidates = [(stamp, frame) for at, stamp, frame in reversed(self.frames)
                      if reference - at <= 2.8 and now - reference <= 30]
        self.clear()
        if not candidates:
            raise RuntimeError("no recent frame")
        from observation import jpeg_bytes
        from finger_memory import Shot, local_tip
        self.warm()
        if self.hands is not None:
            for stamp, frame in candidates:
                tip = local_tip(frame, self.hands)
                if tip:
                    return Shot(stamp,jpeg_bytes(frame),tip)
        stamp,frame = candidates[0]
        return Shot(stamp,jpeg_bytes(frame))
