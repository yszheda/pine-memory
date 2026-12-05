"""Feasibility probe for a single authorised fresh frame. No camera is opened."""
import argparse
from dataclasses import dataclass
from pathlib import Path
import secrets
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[1]


@dataclass
class Request:
    turn: str
    expires: float
    stage: str = "queued"


class LabFrameGate:
    """Lab-only contract for the front end that already owns the camera."""
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.lock = threading.Lock()
        self.grant = None
        self.request = None
        self.available = True

    def authorize_one(self, turn):
        with self.lock:
            if not self.available:
                return None
            ticket = secrets.token_urlsafe(24)
            self.grant = (turn, ticket, self.clock() + 45)
            self.request = None
            return ticket

    def revoke(self):
        with self.lock:
            self.grant = self.request = None

    def set_available(self, available):
        with self.lock:
            self.available = available
            if not available:
                self.grant = self.request = None

    def queue(self, turn, ticket, *, blocked=False):
        with self.lock:
            if blocked or not self.available or self.request is not None or not self.grant:
                return None
            owner, secret, expires = self.grant
            if owner != turn or not secrets.compare_digest(ticket, secret) or self.clock() >= expires:
                return None
            self.request = Request(turn, self.clock() + 3)
            return self.request

    def _transition(self, request, previous, next_stage, *, fresh=False):
        if request is not self.request or request is None or request.stage != previous or not self.grant:
            return False
        now = self.clock()
        if now >= self.grant[2] or (fresh and now >= request.expires):
            return False
        request.stage = next_stage
        return True

    def before_camera_read(self):
        with self.lock:
            request = self.request
            return request if self._transition(request, "queued", "reading", fresh=True) else None

    def frame_ready(self, request, jpeg):
        with self.lock:
            if jpeg and self._transition(request, "reading", "captured", fresh=True):
                return jpeg
            return None

    def before_upload(self, request):
        with self.lock:
            return self._transition(request, "captured", "identifying", fresh=True)

    def finish(self, request):
        with self.lock:
            return self._transition(request, "identifying", "finished")


def board_sample():
    sys.path.insert(0, str(ROOT / "photo_voice_demo"))
    from maix import image
    from observation import jpeg_bytes
    from finger_memory import Shot, describe_now

    old = image.load(str(ROOT / "examples/pointing/place.jpg")).resize(640, 480)
    recent = image.load(str(ROOT / "examples/pointing/item.jpg")).resize(640, 480)
    gate = LabFrameGate()
    assert gate.queue("test-turn", "no permission") is None
    old_started = gate.before_camera_read()
    grant = gate.authorize_one("test-turn")
    queued_at = time.monotonic()
    request = gate.queue("test-turn", grant)
    assert request is not None
    assert gate.frame_ready(old_started, jpeg_bytes(old)) is None
    assert gate.before_camera_read() is request
    fresh = gate.frame_ready(request, jpeg_bytes(recent))
    assert isinstance(fresh, bytes) and gate.before_upload(request)
    selected = time.monotonic()
    description = describe_now(Shot("2026-12-05T12:00:00+08:00", fresh), "画面里有没有黄色杯子？")
    assert gate.finish(request) and "杯" in description and "黄" in description, description
    print(f"Fresh frame accepted in {selected - queued_at:.3f}s; "
          f"real visual response in {time.monotonic() - selected:.3f}s.", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--send-synthetic", action="store_true", required=True)
    parser.parse_args()
    board_sample()
