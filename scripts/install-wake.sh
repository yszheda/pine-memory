#!/bin/sh
# Run on the board before starting Pine Memory.
set -eu
dir=/root/.local/share/photo_voice_demo/kws
mkdir -p "$dir"
cd "$dir"
model=sherpa-onnx-kws-zipformer-wenetspeech-3.3M-2024-01-01
curl -fSL --retry 2 "https://github.com/k2-fsa/sherpa-onnx/releases/download/kws-models/$model.tar.bz2" -o model.tar.bz2
tar xjf model.tar.bz2 --strip-components=1
python3 -m pip install --only-binary=:all: --target lib sherpa-onnx==1.12.39
