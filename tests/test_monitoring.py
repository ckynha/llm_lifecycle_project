import json
from pathlib import Path

from monitoring import probe, read_jsonl, summarize


def request(release="stable", status=200, latency=10, simulated=False, **kwargs):
    return {
        "release_id": release, "status_code": status, "latency_ms": latency,
        "method": "POST", "path": "/predict", "simulated": simulated, **kwargs,
    }


def test_technical_window_counts_timeouts_once_and_excludes_invalid_requests():
    rows = [request()] * 18 + [request(status=503), request(status=504, error_code="backend_timeout")]
    rows += [request(status=422)] * 10
    result = summarize(rows, "stable")["observed"]["stable"]
    assert result["requests"] == 30
    assert result["http_4xx"] == 10
    assert result["http_5xx"] == 2
    assert result["timeouts"] == 1
    assert result["window_valid_requests"] == 20
    assert result["window_failures"] == 2
    assert result["action"] == "investigate_and_rollback"
    assert summarize(rows[1:], "stable")["observed"]["stable"]["action"] == "none"


def test_observed_reference_and_simulated_metrics_remain_separate():
    rows = [request(latency=1000)] + [request()] * 20
    rows += [request("stable", latency=40, simulated=True)] * 20
    rows += [request("candidate", latency=21)] * 20
    result = summarize(rows, "stable")
    assert result["reference_p95_ms"] == 10
    assert result["observed"]["stable"]["requests"] == 21
    assert result["observed"]["stable"]["p50_ms"] == 10
    assert result["observed"]["stable"]["action"] == "none"
    assert result["simulated"]["stable"]["p95_ms"] == 40
    assert result["simulated"]["stable"]["action"] == "exercise_rollback"
    assert result["observed"]["candidate"]["action"] == "investigate_and_rollback"


def test_probe_critical_failure_and_release_consistency():
    golden = list(read_jsonl(Path("eval/golden.jsonl")))
    gate = json.loads(Path("eval/gate.json").read_text())
    cases = {case["text"]: case for case in golden if case["kind"] != "invalid"}

    def predict(text):
        return 200, {"category": cases[text]["expected_category"], "release_id": "stable"}

    assert probe(golden, gate, predict)["verdict"] == "PASS"

    def critical_fail(text):
        status, response = predict(text)
        if cases[text]["id"] == "G13":
            response["category"] = "assignments"
        return status, response

    result = probe(golden, gate, critical_fail)
    assert result["correct"] == 13
    assert result["valid_requests"] == 14
    assert result["failed_critical"] == ["G13"]
    assert result["verdict"] == "FAIL"
    assert result["action"] == "investigate_and_rollback"
    assert all("text" not in row for row in result["predictions"])

    def mixed_release(text):
        status, response = predict(text)
        if cases[text]["id"] == "G13":
            response["release_id"] = "candidate"
        return status, response

    assert probe(golden, gate, mixed_release)["verdict"] == "FAIL"
