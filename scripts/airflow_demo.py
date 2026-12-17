"""Exercise the actual DAG with passing, blocked and repeated inputs."""

import argparse
import json
import os
import sys
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEPENDENCIES = {
    "prepare": ["evaluate"], "evaluate": ["validate"], "validate": ["publish"], "publish": [],
}


def read_json(path):
    return json.loads(path.read_text()) if path.exists() else None


def release_hashes(runtime):
    return {path.name: sha256(path.read_bytes()).hexdigest()
            for path in sorted((runtime / "releases").glob("*.json"))}


def execute(dag, runtime, variant, key_function):
    before = release_hashes(runtime)
    dag_run = dag.test(run_conf={"variant": variant})
    key = key_function(dag_run.run_id)
    directory = runtime / "runs" / key
    tasks = {
        instance.task_id: {"state": str(instance.state), "try_number": instance.try_number}
        for instance in dag_run.get_task_instances()
    }
    after = release_hashes(runtime)
    return {
        "dag_id": dag.dag_id, "run_id": dag_run.run_id, "run_key": key, "variant": variant,
        "state": str(dag_run.state), "tasks": tasks, "dependencies": DEPENDENCIES,
        "gate": read_json(directory / "gate.json"),
        "publication": read_json(directory / "publication.json"),
        "release_hashes_before": before, "release_hashes_after": after,
        "prior_releases_preserved": all(after.get(name) == digest for name, digest in before.items()),
    }


def check(report, blocked):
    states = {name: info["state"] for name, info in report["tasks"].items()}
    expected = dict.fromkeys(DEPENDENCIES, "success")
    before = report["release_hashes_before"]
    after = report["release_hashes_after"]
    gate = report["gate"]
    publication = report["publication"]
    if not report["prior_releases_preserved"]:
        raise RuntimeError("An existing manifest has changed")
    if blocked:
        expected.update(validate="failed", publish="upstream_failed")
        if (report["state"] != "failed" or states != expected or not gate or gate["status"] != "FAIL"
                or publication is not None or before != after):
            raise RuntimeError("Blocked evaluation did not fail safely before publication")
        return
    if (report["state"] != "success" or states != expected or not gate or gate["status"] != "PASS"
            or not publication or publication["run_id"] != gate["run_id"] or publication["reused"]):
        raise RuntimeError("Passing evaluation did not complete as a new release")
    manifest = Path(publication["release_file"])
    if (not manifest.is_file() or after.get(manifest.name) != publication["release_sha256"]
            or set(after) - set(before) != {manifest.name}):
        raise RuntimeError("Passing evaluation did not create exactly one verified manifest")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    project = Path(os.getenv("PROJECT_ROOT", str(ROOT))).resolve()
    runtime = Path(os.getenv("PIPELINE_RUNTIME_DIR", ".runtime"))
    if not runtime.is_absolute():
        runtime = project / runtime
    os.environ["PIPELINE_RUNTIME_DIR"] = str(runtime)
    output = args.output or runtime / "airflow-results"
    output.mkdir(parents=True, exist_ok=True)

    sys.path.insert(0, str(ROOT / "dags"))
    from student_helpdesk_release import run_key, student_helpdesk_release as dag

    actual_dependencies = {task.task_id: sorted(task.downstream_task_ids) for task in dag.tasks}
    if actual_dependencies != DEPENDENCIES:
        raise RuntimeError("Unexpected DAG dependencies")
    results = {}
    for label, variant in (("success", "v3"), ("blocked", "v1"), ("repeat", "v3")):
        report = execute(dag, runtime, variant, run_key)
        if label == "repeat" and report["gate"] and report["publication"]:
            first = results["success"]
            report["repeat_comparison"] = {
                "original_dag_run_id": first["run_id"],
                "original_release_id": first["publication"]["release_id"],
                "same_input_fingerprint": first["gate"]["input_fingerprint"] == report["gate"]["input_fingerprint"],
                "same_quality_metrics": first["gate"]["metrics"] == report["gate"]["metrics"],
                "distinct_release": first["publication"]["release_id"] != report["publication"]["release_id"],
                "distinct_dag_run": first["run_id"] != report["run_id"],
            }
        path = output / f"{label}.json"
        path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
        print(f"{label}: {path}", flush=True)
        check(report, blocked=label == "blocked")
        results[label] = report
    comparison = results["repeat"]["repeat_comparison"]
    if not all(comparison[field] for field in (
        "same_input_fingerprint", "same_quality_metrics", "distinct_release", "distinct_dag_run"
    )):
        raise RuntimeError("Repeated inputs did not produce the same quality and a distinct release")


if __name__ == "__main__":
    main()
