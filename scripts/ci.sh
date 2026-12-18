#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."
PYTHON_BIN="${PYTHON_BIN:-python}"
runtime_dir="$(mktemp -d)"
trap 'rm -rf -- "$runtime_dir"' EXIT

expect_exit() {
    local expected="$1"
    shift
    local status=0
    "$@" || status=$?
    if [[ "$status" -ne "$expected" ]]; then
        echo "Expected exit code $expected, got $status" >&2
        return 1
    fi
}

"$PYTHON_BIN" -m pytest -q
"$PYTHON_BIN" -m pipeline run --run-key ci-pass --variant v2 \
    --mode fixture --scenario pass --through validate --runtime-dir "$runtime_dir"
expect_exit 2 "$PYTHON_BIN" -m pipeline run --run-key ci-fail --variant v2 \
    --mode fixture --scenario fail --through validate --runtime-dir "$runtime_dir"
expect_exit 1 "$PYTHON_BIN" -m pipeline publish --run-key ci-pass \
    --runtime-dir "$runtime_dir"
test ! -e "$runtime_dir/releases"

# Verify historical evidence and require fresh real evaluations for changed sources.
"$PYTHON_BIN" -m pipeline.provenance
