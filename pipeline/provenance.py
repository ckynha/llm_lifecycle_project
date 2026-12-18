"""Verify that evaluation evidence belongs to the project sources being released."""

import hashlib
import json
import re
import subprocess
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
VARIANTS = ("v1", "v2", "v3")
VARIANT_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}")
COMMIT_PATTERN = re.compile(r"(?:[a-f0-9]{40}|[a-f0-9]{64})")


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _snapshot_paths(variant):
    if not isinstance(variant, str) or not VARIANT_PATTERN.fullmatch(variant):
        raise ValueError("Invalid evaluation variant")
    return {
        "prompt.txt": f"prompts/{variant}.txt",
        "golden.jsonl": "eval/golden.jsonl",
        "thresholds.json": "eval/gate.json",
        "model.lock.json": "model.lock.json",
    }


def _is_source_path(path):
    parts = PurePosixPath(path).parts
    if not parts:
        return False
    if len(parts) == 1:
        return path.startswith("requirements") and path.endswith(".txt")
    return (
        parts[0] in {"app", "pipeline"}
        and "__pycache__" not in parts
        and path.endswith(".py")
    )


def _read_current(root, path):
    file = root / path
    if file.is_symlink() or any(parent.is_symlink() for parent in file.parents if parent != root):
        raise ValueError(f"Evaluation source must not be a symlink: {path}")
    return file.read_bytes()


def source_hashes(root=ROOT):
    """The complete Python-source and dependency-pin inventory, including new files."""
    root = Path(root).resolve()
    candidates = list(root.glob("requirements*.txt"))
    for package in ("app", "pipeline"):
        directory = root / package
        if directory.is_symlink():
            raise ValueError(f"Evaluation source package must not be a symlink: {package}")
        for path in directory.rglob("*"):
            if path.is_symlink() and path.is_dir():
                raise ValueError(f"Evaluation source directory must not be a symlink: {path.relative_to(root)}")
            if _is_source_path(path.relative_to(root).as_posix()):
                candidates.append(path)
    paths = sorted(path.relative_to(root).as_posix() for path in candidates)
    return {path: _digest(_read_current(root, path)) for path in paths}


def _check_inventory(expected, actual, label):
    missing = sorted(expected.keys() - actual.keys())
    added = sorted(actual.keys() - expected.keys())
    changed = sorted(path for path in expected.keys() & actual.keys() if expected[path] != actual[path])
    if missing or added or changed:
        detail = "; ".join(
            f"{name}: {', '.join(paths)}"
            for name, paths in (("missing", missing), ("added", added), ("changed", changed))
            if paths
        )
        raise ValueError(f"{label} mismatch ({detail})")


def _check_golden_lock(lock, golden_digest):
    if not lock.split() or lock.split()[0].decode("ascii") != golden_digest:
        raise ValueError("Golden dataset SHA-256 lock mismatch")


def _snapshot_hashes(variant, read):
    return {name: _digest(read(path)) for name, path in _snapshot_paths(variant).items()}


def _verify_metadata(inputs, sources, read):
    if inputs["model"] != json.loads(read("model.lock.json")):
        raise ValueError("Evaluation model metadata differs from model.lock.json")
    pins = {}
    required_packages = set()
    for path in sorted(sources):
        if not (path.startswith("requirements") and path.endswith(".txt")):
            continue
        for line in read(path).decode().splitlines():
            if "==" not in line or line.startswith("#"):
                continue
            package, pinned = line.strip().split("==", 1)
            pins[package] = pinned
            if path in {"requirements.txt", "requirements-api.txt"}:
                required_packages.add(package)
    packages = inputs["packages"]
    if {name: package["pinned"] for name, package in packages.items()} != pins:
        raise ValueError("Evaluation dependency pins differ from requirements files")
    if any(packages[name]["installed"] != pins[name] for name in required_packages):
        raise ValueError("Required evaluation dependencies were not installed at pinned versions")


def verify_current_sources(inputs, root=ROOT):
    """Reject stale inputs; compare bytes and inventories, independently of HEAD."""
    root = Path(root).resolve()

    def read(path):
        return _read_current(root, path)

    sources = source_hashes(root)
    _check_inventory(inputs["source_hashes"], sources, "Current source files")
    snapshots = _snapshot_hashes(inputs["variant"], read)
    _check_inventory(inputs["hashes"], snapshots, "Current evaluation snapshots")
    _check_golden_lock(read("eval/golden.sha256"), snapshots["golden.jsonl"])
    _verify_metadata(inputs, sources, read)


def verify_historical_sources(inputs, root=ROOT):
    """Verify recorded source inventory and snapshots against the recorded Git tree."""
    root = Path(root).resolve()
    commit = inputs["git_commit"]
    if not isinstance(commit, str) or not COMMIT_PATTERN.fullmatch(commit):
        raise ValueError("Expected a full evaluation Git commit")

    def git(*args):
        return subprocess.check_output(["git", "-C", str(root), *args])

    def read(path):
        return git("show", f"{commit}:{path}")

    tree = git("ls-tree", "-r", "-z", "--name-only", commit).decode().split("\0")
    sources = {path: _digest(read(path)) for path in tree if _is_source_path(path)}
    _check_inventory(inputs["source_hashes"], sources, "Historical source files")
    snapshots = _snapshot_hashes(inputs["variant"], read)
    _check_inventory(inputs["hashes"], snapshots, "Historical evaluation snapshots")
    _check_golden_lock(read("eval/golden.sha256"), snapshots["golden.jsonl"])
    _verify_metadata(inputs, sources, read)


def _verify_report(directory, variant, root):
    # Imported here so the provenance helpers can also be used from pipeline.core.
    from pipeline.core import read_json, validation, verify_inputs

    inputs = verify_inputs(directory)
    if inputs["mode"] != "ollama" or inputs["scenario"] is not None or inputs["variant"] != variant:
        raise ValueError(f"Unexpected evaluation identity: {directory}")
    _, calculated_gate = validation(directory, inputs)
    if calculated_gate != read_json(directory / "gate.json"):
        raise ValueError(f"Stored gate differs from evaluation: {directory}")
    verify_historical_sources(inputs, root)
    if variant in ("v2", "v3") and calculated_gate["status"] != "PASS":
        raise ValueError(f"Expected a passing real evaluation: {directory}")
    print(f"Verified saved evaluation {directory}: {calculated_gate['status']}")
    return inputs


def verify_saved_evaluations(root=ROOT):
    """Verify archives and require a complete current comparison after source changes."""
    root = Path(root).resolve()
    archive = root / "artifacts/evaluations"
    revalidation = root / "artifacts/revalidation"
    stale = False
    for variant in VARIANTS:
        inputs = _verify_report(archive / variant, variant, root)
        try:
            verify_current_sources(inputs, root)
        except (OSError, ValueError) as error:
            stale = True
            print(f"Historical evaluation {variant} requires revalidation: {error}")

    if not stale and not revalidation.exists():
        print("Historical evaluation files match the current sources.")
        return

    for variant in VARIANTS:
        directory = revalidation / variant
        if not directory.is_dir():
            raise ValueError(f"Missing current real evaluation: artifacts/revalidation/{variant}")
        inputs = _verify_report(directory, variant, root)
        verify_current_sources(inputs, root)
    print("Fresh real evaluations match the current sources.")


if __name__ == "__main__":
    try:
        verify_saved_evaluations()
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError) as error:
        raise SystemExit(f"Evaluation evidence check failed: {error}") from None
