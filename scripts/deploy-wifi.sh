#!/bin/sh
set -eu
cd "$(dirname "$0")/../photo_voice_demo"
test -s recall_image.py
test -s gallery.py
test -s pine.txt
test -s app_locale.py
test -s english_voice.py
# Pass the current Wi-Fi address or "usb". Both use the known board identity.
address=${1:-${PINEACAM_HOST:-usb}}
case "$address" in
    usb) address=10.214.19.1 ;;
esac
host=root@$address
COPYFILE_DISABLE=1 tar --no-xattrs -cf - *.py pine.txt icon.png app.yaml pineacam-memory.service -C ../skills/pine-memory reader.py |
ssh -o StrictHostKeyChecking=yes -o HostKeyAlias="${PINEACAM_HOST_KEY:-192.168.117.60}" -o BatchMode=yes -o ConnectTimeout=6 "$host" '
set -eu
umask 077
dst=/maixapp/apps/photo_voice_demo
test ! -e /tmp/run_app.txt
if pgrep -x o5-harness-rs >/dev/null; then echo "Exit O5 before updating"; exit 1; fi
stage=$(mktemp -d /maixapp/tmp/memory.XXXXXX)
tar -xf - -C "$stage"
cd "$stage"
python3 -m py_compile *.py
python3 -c "import app_locale, english_voice, view_ui, view_memory, desk_voice, item_dialog, poster, recall_image, gallery, wear, memory_dialog, configure_voice, voice_session, wake, stream_wake"
backup=$(mktemp -d /root/memory-backup.XXXXXX)
echo "Backup $backup"
cp -a "$dst" "$backup/"
if test -f /root/o5_config.json; then cp -a /root/o5_config.json "$backup/"; fi
for f in *.py pine.txt icon.png app.yaml pineacam-memory.service; do mv "$f" "$dst/$f"; done
cd "$dst"
python3 configure_voice.py
test -s /root/.local/share/photo_voice_demo/voice-greeting-v1.wav || python3 voice_greeting.py || echo "Wake greeting cache unavailable"
test -s /root/.local/share/photo_voice_demo/voice-point-saved-v1.wav || python3 -c "import voice_greeting as g; g.prepare(g.SAVED_CACHE, sentence=g.SAVED_GREETING)" || echo "Saved acknowledgment cache unavailable"
test -s /root/.local/share/photo_voice_demo/voice-greeting-en-v1.wav || python3 -c "import voice_greeting as g; g.prepare(g.ENGLISH_CACHE, sentence=g.ENGLISH_GREETING)" || echo "English wake greeting cache unavailable"
test -s /root/.local/share/photo_voice_demo/voice-point-saved-en-v1.wav || python3 -c "import voice_greeting as g; g.prepare(g.ENGLISH_SAVED_CACHE, sentence=g.ENGLISH_SAVED_GREETING)" || echo "English saved acknowledgment cache unavailable"
install -m 644 pineacam-memory.service /etc/systemd/system/pineacam-memory.service
systemctl daemon-reload
systemctl restart pineacam-memory.service
python3 /maixapp/apps/gen_app_info.py
python3 pin_entry.py
systemctl is-active pineacam-memory.service
sha256sum *.py pine.txt app.yaml icon.png
'
