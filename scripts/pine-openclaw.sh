#!/bin/sh
# Project-specific runtime. Leave the user's global Node and OpenClaw untouched.
set -eu
umask 077
cd "$(dirname "$0")/.."
cache="${XDG_CACHE_HOME:-$HOME/.cache}/pine-memory/openclaw-2026.12.2"
if [ ! -x "$cache/node/node_modules/.bin/node" ]; then
    npm install --prefix "$cache/node" --no-audit --no-fund node@24.23.0
fi
export PATH="$cache/node/node_modules/.bin:$cache/cli/node_modules/.bin:$PATH"
if [ ! -x "$cache/cli/node_modules/.bin/openclaw" ]; then
    npm install --prefix "$cache/cli" --no-audit --no-fund openclaw@2026.12.2
fi
exec python3 integrations/openclaw/run.py "$@"
