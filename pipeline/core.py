"""Local evaluation with immutable per-run inputs and reports."""

import fcntl
import json
import os
import platform
import re
import subprocess
import tempfile
from contextlib import contextmanager, nullcontext
from datetime import datetime, timezone
from hashlib import sha256
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from time import perf_counter

from fastapi.testclient import TestClient

from app.main import create_app, normalized_digest
from app.ollama import OllamaBackend, Prediction
from app.schemas import CATEGORIES
from pipeline.provenance import source_hashes, verify_current_sources
from pipeline.quality import gate, score

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOTS = ("prompt.txt", "golden.jsonl", "thresholds.json", "model.lock.json")
KEY_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}")


def digest(data):
    return sha256(data).hexdigest()


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()


def read_json(path):
    return json.loads(path.read_bytes())


def atomic_write(path, data, mode=0o600):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temporary = Path(handle.name)
        try:
            handle.write(data)
            handle.flush()
            os.fchmod(handle.fileno(), mode)
            os.fsync(handle.fileno())
            handle.close()
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def git(*args):
    return subprocess.check_output(["git", "-C", str(ROOT), *args], text=True).strip()


def runtime_dir(value=None):
    return Path(value or os.getenv("PIPELINE_RUNTIME_DIR", ".runtime")).resolve()


def run_directory(key, runtime=None):
    if not KEY_PATTERN.fullmatch(key):
        raise ValueError("Invalid run key")
    directory = runtime_dir(runtime) / "runs" / key
    directory.mkdir(parents=True, exist_ok=True)
    return directory


@contextmanager
def locked(directory):
    with (directory / ".lock").open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def sources(variant, mode, scenario):
    if not KEY_PATTERN.fullmatch(variant):
        raise ValueError("Invalid variant")
    if mode not in ("ollama", "fixture") or scenario not in ("pass", "fail"):
        raise ValueError("Invalid mode or fixture scenario")
    if mode == "ollama" and scenario != "pass":
        raise ValueError("Explicit failure scenario is only for fixtures")
    if mode == "ollama" and git(
        "status", "--porcelain", "--untracked-files=all", "--",
        "app", "pipeline", "prompts", "eval", "model.lock.json", "requirements*.txt",
    ):
        raise ValueError("Commit evaluation sources before running real inference")
    originals = [ROOT / "prompts" / f"{variant}.txt", ROOT / "eval/golden.jsonl",
                 ROOT / "eval/gate.json", ROOT / "model.lock.json"]
    snapshots = {name: path.read_bytes() for name, path in zip(SNAPSHOTS, originals)}
    expected_hash = (ROOT / "eval/golden.sha256").read_text().split()[0]
    if digest(snapshots["golden.jsonl"]) != expected_hash:
        raise ValueError("Golden dataset SHA-256 mismatch")
    pins = {}
    requirements = sorted(ROOT.glob("requirements*.txt"))
    for file in requirements:
        for line in file.read_text().splitlines():
            if "==" in line and not line.startswith("#"):
                package, pinned = line.strip().split("==", 1)
                pins[package] = pinned
    # Some separate deployment dependencies need not exist in this environment.
    packages = {}
    for package, pinned in pins.items():
        try:
            installed = version(package)
        except PackageNotFoundError:
            installed = None
        packages[package] = {"pinned": pinned, "installed": installed}
    metadata = {
        "variant": variant, "mode": mode, "scenario": scenario if mode == "fixture" else None,
        "git_commit": git("rev-parse", "HEAD"), "python": platform.python_version(),
        "packages": packages, "hashes": {name: digest(data) for name, data in snapshots.items()},
        "source_hashes": source_hashes(ROOT),
        "model": json.loads(snapshots["model.lock.json"]),
    }
    return snapshots, metadata


def prepare(variant, key, mode="ollama", scenario="pass", runtime=None):
    directory = run_directory(key, runtime)
    with locked(directory):
        snapshots, metadata = sources(variant, mode, scenario)
        fingerprint = digest(json_bytes(metadata))
        inputs_path = directory / "inputs.json"
        if inputs_path.exists():
            existing = verify_inputs(directory)
            if existing["input_fingerprint"] != fingerprint:
                raise ValueError("Run key already used with different inputs")
            return existing
        for name, data in snapshots.items():
            atomic_write(directory / name, data)
        inputs = {
            **metadata, "input_fingerprint": fingerprint, "run_key": key,
            "prepared_at": datetime.now(timezone.utc).isoformat(),
        }
        atomic_write(inputs_path, json_bytes(inputs))
        return inputs


def verify_inputs(directory):
    inputs = read_json(directory / "inputs.json")
    metadata = {k: v for k, v in inputs.items() if k not in (
        "input_fingerprint", "run_key", "prepared_at"
    )}
    if digest(json_bytes(metadata)) != inputs["input_fingerprint"]:
        raise ValueError("Input fingerprint mismatch")
    for name in SNAPSHOTS:
        if digest((directory / name).read_bytes()) != inputs["hashes"][name]:
            raise ValueError(f"Snapshot SHA-256 mismatch: {name}")
    return inputs


def cases(directory):
    rows = [json.loads(line) for line in (directory / "golden.jsonl").read_text().splitlines() if line]
    if len({case["id"] for case in rows}) != len(rows):
        raise ValueError("Duplicate evaluation case IDs")
    return rows


class FixtureBackend:
    def __init__(self, examples, scenario):
        self.labels = {case["text"].strip(): case["expected_category"] for case in examples}
        self.scenario = scenario

    def predict(self, *, prompt, text, model, options):
        expected = self.labels[text]
        if self.scenario == "fail":
            expected = next(category for category in CATEGORIES if category != expected)
        return Prediction(expected)


class CountingBackend:
    def __init__(self, backend):
        self.backend = backend
        self.calls = 0
        self.last = None

    def predict(self, **kwargs):
        self.calls += 1
        self.last = self.backend.predict(**kwargs)
        return self.last


def evaluate(key, runtime=None):
    directory = run_directory(key, runtime)
    with locked(directory):
        inputs = verify_inputs(directory)
        path = directory / "evaluation.json"
        if path.exists():
            report = read_json(path)
            check_report(report, inputs, directory)
            return report
        examples = cases(directory)
        mode = inputs["mode"]
        if mode == "ollama":
            # Never label execution on changed code with the original commit.
            _, current = sources(inputs["variant"], mode, "pass")
            if digest(json_bytes(current)) != inputs["input_fingerprint"]:
                raise ValueError("Current code or environment differs from prepared inputs")
            backend = OllamaBackend.from_environment()
        else:
            backend = FixtureBackend(examples, inputs["scenario"])
        try:
            if mode == "ollama":
                from pipeline import tracking

                context = tracking.start(inputs, directory)
            else:
                tracking = None
                context = nullcontext(None)
            with context as run_id:
                report = run_evaluation(inputs, directory, backend, examples, run_id, tracking)
                if tracking:
                    tracking.log_report(report, json_bytes(report))
        finally:
            if mode == "ollama":
                backend.close()
        atomic_write(path, json_bytes(report))
        return report


def run_evaluation(inputs, directory, backend, examples, run_id, tracking):
    snapshot = inputs["model"]
    observed = None
    trace = None
    start = perf_counter()
    if tracking:
        observed = {"version": backend.version(), "digest": backend.model_digest(snapshot["model"])}
        if observed["version"] != snapshot["ollama_version"] or (
            normalized_digest(observed["digest"]) != normalized_digest(snapshot["digest"])
        ):
            raise ValueError("Installed Ollama version or model digest differs from lock")
    counting = CountingBackend(backend)
    release = {
        "release_id": f"eval-{inputs['run_key']}", "variant": inputs["variant"],
        "model": snapshot["model"], "model_digest": snapshot["digest"],
        "ollama_version": snapshot["ollama_version"],
        "options": snapshot["options"], "prompt": (directory / "prompt.txt").read_text(),
        "prompt_sha256": inputs["hashes"]["prompt.txt"],
        "git_commit": inputs["git_commit"], "run_id": run_id or inputs["run_key"], "prompt_uri": "",
    }
    predictions = []
    with TestClient(create_app(release, counting)) as client:
        for case in examples:
            trace_this = tracking and trace is None and case["kind"] != "invalid"
            context = tracking.prediction_span() if trace_this else nullcontext(None)
            with context as span:
                before = counting.calls
                counting.last = None
                request_start = perf_counter()
                response = client.post("/predict", json={"text": case["text"]})
                prediction = counting.last
                row = {
                    "id": case["id"], "kind": case["kind"], "expected": case["expected_category"],
                    "predicted": response.json().get("category"), "status": response.status_code,
                    "inference_calls": counting.calls - before,
                    "latency_ms": round((perf_counter() - request_start) * 1000, 3),
                    "request_id": response.headers.get("X-Request-ID"),
                    "input_tokens": prediction.input_tokens if prediction else None,
                    "output_tokens": prediction.output_tokens if prediction else None,
                }
                predictions.append(row)
                if trace_this:
                    trace = tracking.record_prediction(span, row, run_id, inputs["input_fingerprint"])
    return {
        "input_fingerprint": inputs["input_fingerprint"], "git_commit": inputs["git_commit"],
        "variant": inputs["variant"], "mode": inputs["mode"], "scenario": inputs["scenario"],
        "observed_model": observed, "elapsed_seconds": perf_counter() - start,
        "metrics": score(predictions), "predictions": predictions, "run_id": run_id, "trace": trace,
    }


def check_report(report, inputs, directory):
    for field in ("input_fingerprint", "git_commit", "variant", "mode", "scenario"):
        if report[field] != inputs[field]:
            raise ValueError(f"Inconsistent evaluation {field}")
    expected = [(case["id"], case["kind"], case["expected_category"]) for case in cases(directory)]
    actual = [(row["id"], row["kind"], row["expected"]) for row in report["predictions"]]
    if actual != expected:
        raise ValueError("Evaluation cases do not match frozen dataset")
    if any(
        type(row["inference_calls"]) is not int or row["inference_calls"] < 0
        or row["predicted"] not in (*CATEGORIES, None)
        for row in report["predictions"]
    ):
        raise ValueError("Invalid prediction evidence")
    if inputs["mode"] == "ollama":
        observed = report["observed_model"]
        model = inputs["model"]
        if not observed or observed["version"] != model["ollama_version"] or (
            normalized_digest(observed["digest"]) != normalized_digest(model["digest"])
        ):
            raise ValueError("Observed model differs from lock")
        trace = report["trace"]
        first = next(row for row in report["predictions"] if row["kind"] != "invalid")
        if not report["run_id"] or not trace or not trace.get("trace_id") or (
            trace.get("run_id") != report["run_id"] or trace.get("case_id") != first["id"]
            or trace.get("request_id") != first["request_id"]
        ):
            raise ValueError("Missing or inconsistent tracked evaluation trace")
    elif any(report[field] is not None for field in ("observed_model", "run_id", "trace")):
        raise ValueError("Fixture report cannot claim tracked model observations")
    if report["metrics"] != score(report["predictions"]):
        raise ValueError("Evaluation metrics mismatch")


def validation(directory, inputs):
    evaluation_bytes = (directory / "evaluation.json").read_bytes()
    report = json.loads(evaluation_bytes)
    check_report(report, inputs, directory)
    result = {
        **gate(report["metrics"], read_json(directory / "thresholds.json")),
        "input_fingerprint": inputs["input_fingerprint"],
        "evaluation_sha256": digest(evaluation_bytes),
        "run_id": report["run_id"], "variant": inputs["variant"],
        "mode": inputs["mode"], "git_commit": inputs["git_commit"],
    }
    return report, result


def validate(key, runtime=None):
    directory = run_directory(key, runtime)
    with locked(directory):
        inputs = verify_inputs(directory)
        _, result = validation(directory, inputs)
        path = directory / "gate.json"
        if path.exists():
            if read_json(path) != result:
                raise ValueError("Stored validation differs from current evaluation")
        else:
            atomic_write(path, json_bytes(result))
        if inputs["mode"] == "ollama":
            from pipeline import tracking

            tracking.log_gate(path, result, digest(path.read_bytes()), inputs)
        return result


def publish(key, runtime=None):
    directory = run_directory(key, runtime)
    with locked(directory):
        inputs = verify_inputs(directory)
        if inputs["mode"] != "ollama":
            raise ValueError("Fixture runs cannot be published")
        report, result = validation(directory, inputs)
        gate_path = directory / "gate.json"
        if read_json(gate_path) != result or result["status"] != "PASS":
            raise ValueError("Publish requires a matching PASS gate")
        gate_sha256 = digest(gate_path.read_bytes())
        from pipeline import tracking

        client, run = tracking.approved_run(inputs, report, result, gate_sha256)
        run_id = run.info.run_id
        release_id = f"{inputs['git_commit'][:12]}-{run_id}"
        releases = runtime_dir(runtime) / "releases"
        release_file = releases / f"{release_id}.json"
        reused = release_file.exists()
        publication_path = directory / "publication.json"
        if publication_path.exists() and not reused:
            raise ValueError("Published release manifest is missing")
        if not reused:
            # A new release must be evaluated using the current source files.
            verify_current_sources(inputs, ROOT)
        releases.mkdir(parents=True, exist_ok=True)
        model = inputs["model"]
        manifest = {
            "release_id": release_id, "variant": inputs["variant"], "model": model["model"],
            "model_digest": model["digest"], "ollama_version": model["ollama_version"],
            "options": model["options"],
            "prompt": (directory / "prompt.txt").read_text(),
            "prompt_sha256": inputs["hashes"]["prompt.txt"], "git_commit": inputs["git_commit"],
            "run_id": run_id, "gate": result["status"], "gate_sha256": gate_sha256,
            "golden_sha256": inputs["hashes"]["golden.jsonl"],
            "input_fingerprint": inputs["input_fingerprint"],
            "evaluation_sha256": result["evaluation_sha256"], "trace": report["trace"],
        }
        prompt_tags = {
            "variant": manifest["variant"], "git_commit": manifest["git_commit"],
            "run_id": run_id, "trace_id": report["trace"]["trace_id"],
            "prompt_sha256": manifest["prompt_sha256"],
        }
        published_uri = run.data.tags.get("published_prompt_uri")
        if reused:
            release_bytes = release_file.read_bytes()
            if publication_path.exists() and (
                read_json(publication_path)["release_sha256"] != digest(release_bytes)
            ):
                raise ValueError("Stored release manifest SHA-256 differs from publication")
            existing = json.loads(release_bytes)
            uri, version = existing["prompt_uri"], existing["prompt_version"]
            if uri != published_uri:
                raise ValueError("Stored prompt reference differs from tracked release")
        else:
            uri = published_uri
            version = int(uri.rsplit("/", 1)[-1]) if uri else None
            if uri is None:
                uri, version = tracking.register_prompt(manifest["prompt"], prompt_tags)
        tracking.verify_prompt(uri, version, manifest["prompt"], prompt_tags)
        manifest.update({"prompt_uri": uri, "prompt_version": version})
        if reused:
            # Previously published manifests have no embedded Ollama version.
            # Their immutable bytes and publication SHA must be preserved.
            comparable = {"ollama_version": model["ollama_version"], **existing}
            if comparable != manifest:
                raise ValueError("Stored release manifest differs from approved release")
        else:
            client.set_tag(run_id, "published_prompt_uri", uri)
            release_bytes = json_bytes(manifest)
            atomic_write(release_file, release_bytes, mode=0o644)
        client.set_tag(run_id, "published_release_id", release_id)
        client.set_trace_tag(report["trace"]["trace_id"], "published_prompt_uri", uri)
        publication = {
            "release_file": str(release_file), "release_id": release_id,
            "release_sha256": digest(release_bytes), "prompt_uri": uri,
            "run_id": run_id, "reused": reused,
        }
        atomic_write(publication_path, json_bytes(publication))
        return publication
