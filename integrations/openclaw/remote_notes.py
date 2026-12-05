"""Fixed SSH protocol for an explicitly selected camera note target."""
import json
from pathlib import Path
import secrets
import subprocess

from run import reader, ssh

SAVED_NOTE_SOURCE = Path(__file__).with_name("notes.py").read_text(encoding="utf-8")
READER_SOURCE = Path(reader.__file__).read_text(encoding="utf-8")
BOARD_PROGRAM = """
import os, shutil, sys, tempfile

def scratch_db(path, proof):
    root = Path("/maixapp/tmp").resolve()
    candidate = Path(path)
    folder = candidate.parent
    if (candidate.name != "captures.sqlite3" or folder.parent != root
            or not folder.name.startswith("pine-mac-note-")
            or candidate.resolve(strict=True) != candidate
            or not candidate.is_file() or (folder / ".owner").read_text() != proof):
        raise ValueError("unknown rehearsal target")
    return candidate

def dispatch(operation, data, target, proof):
    if operation == "prepare":
        os.umask(0o077)
        sys.path.insert(0, "/maixapp/apps/photo_voice_demo")
        import memory_store
        folder = Path(tempfile.mkdtemp(prefix="pine-mac-note-", dir=Path("/maixapp/tmp").resolve()))
        path = folder / "captures.sqlite3"
        (folder / ".owner").write_text(proof)
        with closing(memory_store.connect(path)) as db:
            db.execute("INSERT INTO placements(recorded_at,item,location,evidence) VALUES(?,?,?,?)",
                       ("2026-12-04T09:21:00+08:00", "蓝色演练夹子", "旧绿盘旁", "spoken"))
            db.commit()
        return {"path": str(path)}
    path = scratch_db(target, proof) if proof is not None else DATABASE.resolve(strict=True)
    if operation == "cleanup" and proof is not None:
        shutil.rmtree(path.parent)
        return {"status": "removed"}
    if operation == "query":
        return safe_query(data, path)
    if operation == "read":
        return {"receipt": read_receipt(path, data["token"])}
    if operation == "append" and not data.get("prior"):
        return append(path, data, sample_timeline=False)
    raise ValueError("invalid operation")
"""


class RemoteNotes:
    correction = False

    def __init__(self, host, *, rehearsal=False):
        self.host = host
        self.proof = secrets.token_hex(24) if rehearsal else None
        self.path = None
        self.label = "板端合成隔离库" if rehearsal else "相机设备记忆库"
        if rehearsal:
            self.path = self.execute("prepare", {})["path"]

    def execute(self, operation, data):
        arguments = json.dumps([operation, data, self.path, self.proof], ensure_ascii=True)
        program = READER_SOURCE + "\n" + SAVED_NOTE_SOURCE + BOARD_PROGRAM + f"""
import json
try:
    print(json.dumps(dispatch(*json.loads({arguments!r})), ensure_ascii=False))
except DeviceClockError:
    print(json.dumps({{"error": "device_clock"}}))
except ValueError:
    print(json.dumps({{"error": "rejected"}}))
"""
        try:
            proc = subprocess.run(ssh(self.host) + ["python3 -"], input=program.encode(),
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=10, check=True)
            result = json.loads(proc.stdout)
            if not isinstance(result, dict):
                raise ValueError("unexpected device response")
        except (OSError, subprocess.SubprocessError, ValueError) as exc:
            raise ConnectionError("设备未确认本次请求") from exc
        if result.get("error") == "device_clock":
            raise ValueError("设备库中有未来时间，校准设备时间后再补记。")
        if result.get("error"):
            raise ValueError("设备拒绝本次请求")
        return result

    def lookup(self, request):
        try:
            return self.execute("query", request)
        except ConnectionError:
            return {"status": "offline"}
        except ValueError:
            return {"status": "invalid_request"}

    def append(self, proposal):
        return self.execute("append", proposal)

    def read_receipt(self, token):
        return self.execute("read", {"token": token})["receipt"]

    def close(self):
        if self.proof is not None and self.path is not None:
            try:
                self.execute("cleanup", {})
            except (OSError, ValueError):
                print("板端隔离演练目录暂未清理", flush=True)
