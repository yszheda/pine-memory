"""Test systemd cleanup. Optional --mic captures local audio directly to /dev/null."""

import os
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "photo_voice_demo"))
import voice_session as voice


SCRIPT = str(Path(__file__).resolve())
HELPER = """
import os
import signal
import sys
import time
from pathlib import Path

signal.signal(signal.SIGTERM, signal.SIG_IGN)
Path(sys.argv[1]).write_text(str(os.getpid()))
while True:
    time.sleep(0.1)
"""


def wait_for(condition, timeout):
    end = time.monotonic() + timeout
    while not condition():
        if time.monotonic() >= end:
            raise AssertionError("Probe timed out")
        time.sleep(0.05)


def fake_client(folder, mic=False):
    (Path(os.environ["RUNTIME_DIRECTORY"]) / "config-probe").touch()
    # A helper with its own session still belongs to the service cgroup.
    helper = subprocess.Popen([sys.executable, "-c", HELPER, str(folder / "helper-pid")],
                              start_new_session=True)
    if mic:
        subprocess.run(["arecord", "-q", "-D", "hw:0,0", "-r", "16000", "-c", "2",
                        "-f", "S16_LE", "-t", "raw", "/dev/null"], check=True)
    helper.wait()


def pid_running(pid):
    try:
        status = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
        return status != "Z"
    except FileNotFoundError:
        return False


def check_exit(case, mic=False):
    prefix = "pineacam-probe-" + uuid.uuid4().hex[:10]
    anchor, unit = prefix + "-anchor.service", prefix + "-client.service"
    if mic and voice.MIC.read_text().strip() != "closed":
        raise RuntimeError("Microphone is already in use. Stop the app's active microphone first.")
    with tempfile.TemporaryDirectory(prefix=prefix) as temporary:
        folder = Path(temporary)
        lease = folder / "alive"
        pid_file = folder / "helper-pid"
        subprocess.run(["systemd-run", "--quiet", "--collect", "--unit", anchor,
                        "/bin/sleep", "30"], check=True)
        try:
            voice.refresh_lease(lease, time.monotonic())
            runtime = voice.RUNTIME / unit.removesuffix(".service")
            args = [sys.executable, SCRIPT, "service", str(folder)]
            if mic:
                args.append("--mic")
            monitor = voice.start_unit(unit, args, anchor)
            try:
                # The real UI renews its lease throughout cold startup. Simulate
                # a stalled UI only after the helper is running.
                def started_helper():
                    if monitor.poll() is not None:
                        raise RuntimeError("Test service exited before its helper started")
                    voice.refresh_lease(lease, time.monotonic())
                    return pid_file.is_file() and pid_file.stat().st_size > 0
                wait_for(started_helper, 15)
                helper = int(pid_file.read_text())
                assert pid_running(helper)
                if mic:
                    wait_for(lambda: voice.mic_active(unit), 3)
                    assert not voice.mic_active(anchor)
                started = time.monotonic()
                if case == "cancel":
                    lease.unlink()
                elif case == "launcher-exit":
                    subprocess.run(["systemctl", "stop", anchor], check=True, timeout=5)
                # In the blocked UI case a heartbeat remains but is never renewed.
                monitor.wait(timeout=voice.LEASE_TIMEOUT + 7)
                wait_for(lambda: not pid_running(helper), 2)
                wait_for(lambda: not runtime.exists(), 2)
                if mic:
                    wait_for(lambda: voice.MIC.read_text().strip() == "closed", 2)
                print(f"{case}: completed in {time.monotonic() - started:.2f}s", flush=True)
            finally:
                lease.unlink(missing_ok=True)
                if monitor.poll() is None or runtime.exists():
                    voice.stop_unit(unit, monitor)
        finally:
            active = subprocess.run(["systemctl", "is-active", "--quiet", anchor], timeout=5)
            if active.returncode == 0:
                subprocess.run(["systemctl", "stop", anchor], check=False, timeout=5)


if __name__ == "__main__":
    if sys.argv[1:2] == ["service"]:
        folder = Path(sys.argv[2])
        command = [sys.executable, SCRIPT, "fake", str(folder), *sys.argv[3:]]
        raise SystemExit(voice.supervise(folder, command=command))
    if sys.argv[1:2] == ["fake"]:
        fake_client(Path(sys.argv[2]), mic="--mic" in sys.argv[3:])
    else:
        if sys.argv[1:] not in ([], ["--mic"]):
            raise SystemExit(f"Usage: {SCRIPT} [--mic]")
        for case in ("cancel", "blocked-ui", "launcher-exit"):
            check_exit(case, mic="--mic" in sys.argv[1:])
