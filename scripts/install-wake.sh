#!/bin/sh
# Run on the board before starting Pine Memory.
set -eu
if [ "${1:-}" = "--english" ]; then
    root=/root/.local/share/photo_voice_demo
    dir=$root/kws-en
    model=sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01
    release=epoch-12-avg-2-chunk-16-left-64.int8.onnx
    digest=f170013b4716e41b62b9bfd809687c207cef798ef9bc6534d524e17af9b6561a
    test -d "$root/kws/lib/sherpa_onnx" || { echo "Install the existing Sherpa runtime first." >&2; exit 1; }
    umask 077
    mkdir -p "$dir"
    test ! -L "$dir/model"
    if [ -d "$dir/model" ]; then
        for file in tokens.txt "encoder-$release" "decoder-$release" "joiner-$release"; do
            test -s "$dir/model/$file"
        done
        exit 0
    fi
    stage=$(mktemp -d "$dir/.stage.XXXXXX")
    trap 'rm -rf "$stage"' EXIT
    archive=$dir/official.tar.bz2
    if [ ! -s "$archive" ]; then
        archive=$stage/official.tar.bz2
        curl -fSL --retry 2 "https://github.com/k2-fsa/sherpa-onnx/releases/download/kws-models/$model.tar.bz2" -o "$archive"
    fi
    printf '%s  %s\n' "$digest" "$archive" | sha256sum -c -
    mkdir "$stage/model"
    tar -xjf "$archive" --strip-components=1 -C "$stage/model" \
        "$model/tokens.txt" "$model/bpe.model" "$model/encoder-$release" "$model/decoder-$release" "$model/joiner-$release"
    mv "$stage/model" "$dir/model"
    exit 0
fi
dir=/root/.local/share/photo_voice_demo/kws
mkdir -p "$dir"
cd "$dir"
model=sherpa-onnx-kws-zipformer-wenetspeech-3.3M-2024-01-01
curl -fSL --retry 2 "https://github.com/k2-fsa/sherpa-onnx/releases/download/kws-models/$model.tar.bz2" -o model.tar.bz2
tar xjf model.tar.bz2 --strip-components=1
python3 -m pip install --only-binary=:all: --target lib sherpa-onnx==1.12.39
