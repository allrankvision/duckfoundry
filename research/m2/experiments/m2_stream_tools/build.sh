#!/bin/sh
# Compile the two private AF_UNIX helpers from existing local inputs, offline.
set -eu
out=$(cd "$1" && pwd)
cd "$(dirname "$0")"
base=$PWD/../../runs/m2-goal-p0router-20261220
mkdir -p "$out/go-tmp"
export GOPATH=$base/gopath GOCACHE=$out/go-cache GOPROXY=off GOTOOLCHAIN=local
export GOENV=off GOTELEMETRY=off HOME=$out TMPDIR=$out/go-tmp PATH=$base/go/bin:$PATH CGO_ENABLED=0
trace=
if [ "${2:-}" = --ack-trace ] || [ "${2:-}" = --stats-trace ]; then
    python3 -B ack_overlay.py "$base/arduino-router-471d48f27ef3e6421b843036c7009a4e66406ac3/internal/seriallink/link.go" "$out"
    if [ "$2" = --stats-trace ]; then
        python3 -B stats_overlay.py "$base/arduino-router-471d48f27ef3e6421b843036c7009a4e66406ac3/main.go" "$out"
    fi
    go build -overlay="$out/overlay.json" -trimpath -mod=readonly -o "$out/relay" relay.go
    trace=-DM2_ACK_TRACE
else
    go build -trimpath -mod=readonly -o "$out/relay" relay.go
fi
sketch="$PWD/../../runs/m2-controller-20261219-p0-rt02/probe01/sketch"
python3 -B -c 'import sys;sys.path.insert(0,"..");from m2_window_trace import read_source, Path;read_source(Path(sys.argv[1]))' "$sketch"
lib="$sketch/libraries/Arduino_RouterBridge/src/seriallink"
clang++ $trace -std=c++17 -O2 -Wall -Wextra -Werror -I"$lib" pace.cpp \
  "$lib/cobs.cpp" "$lib/crc32.cpp" "$lib/frame.cpp" -o "$out/pace"
