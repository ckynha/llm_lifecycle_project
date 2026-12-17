"""Orchestrate the real local evaluation and release CLI through Airflow."""

import os
import subprocess
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path

from airflow.sdk import Param, dag, get_current_context, task

ROOT = Path(__file__).resolve().parents[1]


def run_key(run_id):
    return "airflow-" + sha256(run_id.encode()).hexdigest()[:24]


@task
def pipeline_step(stage):
    context = get_current_context()
    project = Path(os.getenv("PROJECT_ROOT", str(ROOT))).resolve()
    python = os.getenv("PROJECT_PYTHON") or os.getenv("PYTHON") or str(project / ".venv/bin/python")
    command = [python, "-m", "pipeline", stage, "--run-key", run_key(context["run_id"])]
    if stage == "prepare":
        command.extend(["--variant", context["params"]["variant"], "--mode", "ollama"])
    subprocess.run(command, cwd=project, check=True)


@dag(
    dag_id="student_helpdesk_release",
    start_date=datetime(2025, 1, 1, tzinfo=timezone.utc),
    schedule=None,
    catchup=False,
    max_active_runs=1,
    params={"variant": Param("v3", type="string", pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,79}$")},
)
def release_pipeline():
    prepare = pipeline_step.override(task_id="prepare")("prepare")
    evaluate = pipeline_step.override(task_id="evaluate")("evaluate")
    validate = pipeline_step.override(task_id="validate")("validate")
    publish = pipeline_step.override(task_id="publish")("publish")
    prepare >> evaluate >> validate >> publish


student_helpdesk_release = release_pipeline()
