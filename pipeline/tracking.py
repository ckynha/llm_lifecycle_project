"""MLflow tracking for real evaluations and approved prompt publications."""

import os
from contextlib import contextmanager
from hashlib import sha256

import mlflow
from mlflow.environment_variables import MLFLOW_ENABLE_ASYNC_TRACE_LOGGING
from mlflow.tracking import MlflowClient

EXPERIMENT = "student_helpdesk_router"
PROMPT_NAME = "student_helpdesk_router"


def client():
    uri = os.getenv("MLFLOW_TRACKING_URI", "http://127.0.0.1:5050")
    mlflow.set_tracking_uri(uri)
    mlflow.set_registry_uri(uri)
    MLFLOW_ENABLE_ASYNC_TRACE_LOGGING.set(False)
    return MlflowClient()


def parameters(inputs):
    model = inputs["model"]
    hashes = inputs["hashes"]
    params = {
        "variant": inputs["variant"], "mode": inputs["mode"],
        "run_key": inputs["run_key"], "git_commit": inputs["git_commit"],
        "input_fingerprint": inputs["input_fingerprint"], "python": inputs["python"],
        "model": model["model"], "model_digest": model["digest"],
        "ollama_version": model["ollama_version"],
        "prompt_sha256": hashes["prompt.txt"], "golden_sha256": hashes["golden.jsonl"],
        "thresholds_sha256": hashes["thresholds.json"],
        "model_lock_sha256": hashes["model.lock.json"],
    }
    params.update({f"generation.{name}": value for name, value in model["options"].items()})
    for name, package in inputs["packages"].items():
        params.update({f"package.{name}.{field}": value for field, value in package.items()})
    return {key: str(value) for key, value in params.items()}


@contextmanager
def start(inputs, directory):
    client()
    mlflow.set_experiment(EXPERIMENT)
    tags = {name: inputs[name] for name in ("git_commit", "variant", "mode", "input_fingerprint")}
    tags["golden_sha256"] = inputs["hashes"]["golden.jsonl"]
    with mlflow.start_run(run_name=inputs["run_key"], tags=tags) as run:
        mlflow.log_params(parameters(inputs))
        mlflow.log_artifact(str(directory / "inputs.json"))
        yield run.info.run_id


def prediction_span():
    return mlflow.start_span(name="POST /predict")


def record_prediction(span, row, run_id, input_fingerprint):
    span.set_inputs({"case_id": row["id"], "kind": row["kind"]})
    span.set_outputs({"result": row["predicted"], "status": row["status"]})
    span.set_attributes({"run_id": run_id, "request_id": row["request_id"]})
    mlflow.update_current_trace(
        tags={"eval_run_id": run_id, "input_fingerprint": input_fingerprint},
        client_request_id=row["request_id"],
        state="OK" if row["status"] == 200 else "ERROR",
    )
    return {"trace_id": span.trace_id, "case_id": row["id"], "run_id": run_id,
            "request_id": row["request_id"]}


def verify_trace(report):
    reference = report["trace"]
    row = next(row for row in report["predictions"] if row["id"] == reference["case_id"])
    trace = mlflow.get_trace(reference["trace_id"])
    if trace is None or (
        trace.info.trace_metadata.get("mlflow.sourceRun") != reference["run_id"]
        or trace.info.client_request_id != reference["request_id"]
        or trace.info.tags.get("eval_run_id") != reference["run_id"]
        or trace.info.tags.get("input_fingerprint") != report["input_fingerprint"]
    ) or not any(
        span.attributes.get("run_id") == reference["run_id"]
        and span.attributes.get("request_id") == reference["request_id"]
        and (span.inputs or {}).get("case_id") == reference["case_id"]
        and (span.inputs or {}).get("kind") == row["kind"]
        and span.outputs == {"result": row["predicted"], "status": row["status"]}
        for span in trace.data.spans
    ):
        raise ValueError("MLflow trace does not match evaluation request")


def log_report(report, evaluation_bytes):
    verify_trace(report)
    mlflow.log_metrics({name: value for name, value in report["metrics"].items()
                        if isinstance(value, (int, float))})
    mlflow.log_metric("elapsed_seconds", report["elapsed_seconds"])
    mlflow.log_param("evaluation_sha256", sha256(evaluation_bytes).hexdigest())
    mlflow.log_text(evaluation_bytes.decode(), "evaluation.json")


def gate_tags(result, gate_sha256):
    return {
        "gate_status": result["status"], "gate_sha256": gate_sha256,
        "evaluation_sha256": result["evaluation_sha256"],
        "input_fingerprint": result["input_fingerprint"],
    }


def log_gate(path, result, gate_sha256, inputs):
    tracking = client()
    run_id = result["run_id"]
    finished_run(tracking, run_id, inputs, result)
    tracking.log_artifact(run_id, str(path))
    for key, value in gate_tags(result, gate_sha256).items():
        tracking.set_tag(run_id, key, value)


def finished_run(tracking, run_id, inputs, result):
    run = tracking.get_run(run_id)
    experiment = tracking.get_experiment(run.info.experiment_id)
    if run.info.status != "FINISHED" or experiment.name != EXPERIMENT:
        raise ValueError("A finished evaluation run is required")
    if any(run.data.params.get(key) != value for key, value in parameters(inputs).items()):
        raise ValueError("MLflow run parameters differ from prepared inputs")
    if any(run.data.tags.get(key) != inputs[key] for key in (
        "git_commit", "variant", "mode", "input_fingerprint"
    )):
        raise ValueError("MLflow run tags differ from prepared inputs")
    if run.data.params.get("evaluation_sha256") != result["evaluation_sha256"]:
        raise ValueError("MLflow evaluation digest differs from local report")
    return run


def approved_run(inputs, report, result, gate_sha256):
    tracking = client()
    run = finished_run(tracking, report["run_id"], inputs, result)
    if any(run.data.tags.get(key) != value for key, value in gate_tags(result, gate_sha256).items()):
        raise ValueError("MLflow gate tags differ from local gate")
    verify_trace(report)
    return tracking, run


def register_prompt(prompt, tags):
    registered = mlflow.genai.register_prompt(name=PROMPT_NAME, template=prompt, tags=tags.copy())
    version = int(registered.version)
    return f"prompts:/{PROMPT_NAME}/{version}", version


def verify_prompt(uri, version, prompt, tags):
    if uri != f"prompts:/{PROMPT_NAME}/{version}":
        raise ValueError("Invalid versioned prompt reference")
    loaded = mlflow.genai.load_prompt(PROMPT_NAME, version, link_to_model=False, cache_ttl_seconds=0)
    if loaded.template != prompt or int(loaded.version) != version:
        raise ValueError("Stored prompt reference differs from registry")
    if any(loaded.tags.get(key) != value for key, value in tags.items()):
        raise ValueError("Prompt registry tags differ from approved run")
