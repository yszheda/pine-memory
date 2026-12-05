"""Run locally on the OpenClaw host. No service or board installation required."""
import argparse
import ipaddress
import json
import os
from pathlib import Path
import subprocess
import reader


def remote(request, address):
    address = str(ipaddress.IPv4Address(address))
    source = Path(reader.__file__).read_text(encoding="utf-8")
    # Only the fixed python3 invocation reaches the remote shell.
    request_json = json.dumps(request, ensure_ascii=True)
    source += f"\nimport json\nprint(json.dumps(safe_query(json.loads({request_json!r}))))\n"
    command = ["ssh", "-T", "-o", "BatchMode=yes", "-o", "ConnectTimeout=4",
               "-o", "StrictHostKeyChecking=yes", "-o", "ClearAllForwardings=yes",
               "-o", "ForwardAgent=no", "-o", "UpdateHostKeys=no",
               "-o", "HostKeyAlias="+os.environ.get("PINEACAM_HOST_KEY","192.168.117.60"),
               "root@"+address, "python3 -"]
    try:
        proc = subprocess.run(command, input=source, text=True, capture_output=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return dict(status="offline")
    if proc.returncode:
        return dict(status="offline" if proc.returncode == 255 else "unavailable")
    try:
        return json.loads(proc.stdout)
    except ValueError:
        return dict(status="unavailable")


def main():
    parser = argparse.ArgumentParser(description="按物品查询 Pine Memory 的最近记录")
    parser.add_argument("items", nargs="+")
    parser.add_argument("--before", action="append", default=[])
    parser.add_argument("--limit", type=int, default=3, choices=range(1,6))
    parser.add_argument("--db", type=Path, help="仅供操作者指定本地 SQLite 测试库")
    args = parser.parse_args()
    request = dict(items=args.items, cursors=args.before, limit=args.limit)
    try:
        result = (reader.safe_query(request,args.db) if args.db else
                  remote(request,os.environ.get("PINEACAM_HOST","10.214.19.1")))
    except ValueError:
        result = dict(status="invalid_request")
    print(json.dumps(result,ensure_ascii=False))


if __name__ == "__main__":
    main()
