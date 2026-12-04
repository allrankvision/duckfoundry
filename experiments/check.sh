#!/bin/sh
# From any directory, run the same checks against the current three checkouts.
set -eu
cd "$(dirname "$0")/.."
python=.venv/bin/python
cargo test --locked --manifest-path microduck/Cargo.toml -p autod
cargo build --locked --manifest-path microduck/Cargo.toml -p robotd -p autod -p tof
"$python" experiments/test_commands.py
"$python" experiments/lab.py
"$python" experiments/lab.py --clear
