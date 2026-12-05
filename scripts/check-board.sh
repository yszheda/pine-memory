#!/bin/sh
# Test an isolated copy of the checkout. No live cloud request or microphone by default.
set -eu
cd "$(dirname "$0")/.."
host=${1:-usb}
[ "$host" != usb ] || host=10.214.19.1
COPYFILE_DISABLE=1 tar --no-xattrs -cf - photo_voice_demo/*.py photo_voice_demo/pine.txt tests/*.py skills/pine-memory/*.py |
ssh -o BatchMode=yes -o ConnectTimeout=6 -o StrictHostKeyChecking=yes \
    -o HostKeyAlias="${PINEACAM_HOST_KEY:-192.168.117.60}" "root@$host" '
set -eu
umask 077
python3 -c "import tempfile, subprocess, os
with tempfile.TemporaryDirectory(dir=\"/root\", prefix=\"pine-check.\") as folder:
    subprocess.run([\"tar\", \"-xf\", \"-\"], cwd=folder, check=True)
    os.environ[\"TMPDIR\"] = folder
    subprocess.run([\"python3\", \"-m\", \"unittest\", \"discover\", \"-s\", \"tests\"], cwd=folder, check=True)"
'
