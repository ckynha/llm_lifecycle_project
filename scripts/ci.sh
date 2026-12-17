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

# Validate persisted real evaluation evidence when it is present in the checkout.
"$PYTHON_BIN" - <<'PY'
import subprocess
from pathlib import Path

from pipeline.core import digest, read_json, validation, verify_inputs

for variant in ("v1", "v2", "v3"):
    directory = Path("artifacts/evaluations") / variant
    if not directory.exists():
        if directory.parent.exists():
            raise ValueError(f"Missing saved evaluation: {variant}")
        continue
    inputs = verify_inputs(directory)
    if inputs["mode"] != "ollama" or inputs["variant"] != variant:
        raise ValueError(f"Unexpected evaluation identity: {variant}")
    _, calculated_gate = validation(directory, inputs)
    if calculated_gate != read_json(directory / "gate.json"):
        raise ValueError(f"Stored gate differs from evaluation: {variant}")
    for path, expected_hash in inputs["source_hashes"].items():
        source = subprocess.check_output(["git", "show", f"{inputs['git_commit']}:{path}"])
        if digest(source) != expected_hash:
            raise ValueError(f"Historical source hash mismatch: {variant}/{path}")
    print(f"Verified saved evaluation {variant}: {calculated_gate['status']}")
PY
