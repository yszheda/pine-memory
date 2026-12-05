#!/bin/sh
# Run on the Pine Memory board as root. Optionally pass a downloaded archive.
set -eu
umask 077
[ "$(uname -m)" = aarch64 ]
[ "$(id -u)" = 0 ]
version=v0.3.1
asset=picoclaw_Linux_arm64.tar.gz
digest=e78ab0de05d000698ff8b32458e71cb3134e52e9eaf540e3323a72e9914de060
directory=/opt/pine-memory-pico
temp=$(mktemp -d)
trap 'rm -rf "$temp"' EXIT HUP INT TERM
archive=${1:-$temp/$asset}
if [ "$#" -eq 0 ]; then
    curl -fLSs --retry 2 --connect-timeout 8 --max-time 120 \
        "https://github.com/sipeed/picoclaw/releases/download/$version/$asset" -o "$archive"
fi
printf '%s  %s\n' "$digest" "$archive" | sha256sum -c -
tar -xzf "$archive" -O picoclaw >"$temp/picoclaw"
install -d -m 0755 "$directory"
install -m 0755 "$temp/picoclaw" "$directory/picoclaw.new"
mv "$directory/picoclaw.new" "$directory/picoclaw"
"$directory/picoclaw" version
