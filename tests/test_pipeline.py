import json

import pytest

from pipeline import core
from pipeline.core import evaluate, prepare, publish, run_directory, validate


@pytest.mark.parametrize("scenario,status", [("pass", "PASS"), ("fail", "FAIL")])
def test_fixture_gate(tmp_path, scenario, status):
    prepare("v1", scenario, "fixture", scenario, tmp_path)
    report = evaluate(scenario, tmp_path)
    decision = validate(scenario, tmp_path)
    assert decision["status"] == status
    assert report["metrics"]["inference_calls"] == 14
    assert report["metrics"]["invalid_correct"] == 2
    assert report["observed_model"] is None
    assert report["run_id"] is report["trace"] is None
    with pytest.raises(ValueError, match="Fixture runs cannot be published"):
        publish(scenario, tmp_path)
    assert not (tmp_path / "releases").exists()
    assert all(
        row["status"] == 422 and row["inference_calls"] == 0
        for row in report["predictions"] if row["kind"] == "invalid"
    )


def test_idempotence_and_input_mismatch(tmp_path):
    inputs = prepare("v1", "same", "fixture", "pass", tmp_path)
    report = evaluate("same", tmp_path)
    decision = validate("same", tmp_path)
    assert prepare("v1", "same", "fixture", "pass", tmp_path) == inputs
    assert evaluate("same", tmp_path) == report
    assert validate("same", tmp_path) == decision
    with pytest.raises(ValueError, match="different inputs"):
        prepare("v1", "same", "fixture", "fail", tmp_path)
    path = run_directory("same", tmp_path) / "evaluation.json"
    tampered = json.loads(path.read_text())
    tampered["metrics"]["correct"] = 0
    path.write_text(json.dumps(tampered))
    with pytest.raises(ValueError, match="metrics mismatch"):
        validate("same", tmp_path)


def test_tampered_snapshot_and_unsafe_key(tmp_path):
    with pytest.raises(ValueError, match="run key"):
        prepare("v1", "../escape", "fixture", "pass", tmp_path)
    prepare("v1", "snap", "fixture", "pass", tmp_path)
    (run_directory("snap", tmp_path) / "prompt.txt").write_text("changed")
    with pytest.raises(ValueError, match="Snapshot SHA-256 mismatch"):
        evaluate("snap", tmp_path)


def test_publish_requires_pass_before_tracking(tmp_path, monkeypatch):
    directory = run_directory("failed", tmp_path)
    result = {"status": "FAIL"}
    (directory / "gate.json").write_text(json.dumps(result))
    monkeypatch.setattr(core, "verify_inputs", lambda _: {"mode": "ollama"})
    monkeypatch.setattr(core, "validation", lambda *_: ({}, result))
    with pytest.raises(ValueError, match="matching PASS gate"):
        publish("failed", tmp_path)
    assert not (tmp_path / "releases").exists()
