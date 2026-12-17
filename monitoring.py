"""Summarize service telemetry and run the fixed HTTP quality probe."""

import argparse
import json
import re
from collections import defaultdict
from math import ceil, isfinite
from pathlib import Path

import httpx

from app.schemas import CATEGORIES


WINDOW_SIZE = 20
SAFE_ID = re.compile(r"[A-Za-z0-9._-]{1,128}")


def safe_id(value):
    return value if isinstance(value, str) and SAFE_ID.fullmatch(value) else None


def percentile(values, percentile_rank):
    if not values:
        return None
    ordered = sorted(values)
    return ordered[ceil(len(ordered) * percentile_rank) - 1]


def is_timeout(row):
    return row.get("status_code") == 504 or row.get("error_code") in {
        "backend_timeout", "timeout",
    }


def is_failure(row):
    return 500 <= row["status_code"] < 600 or is_timeout(row)


def is_valid_predict(row):
    return row.get("method") == "POST" and row.get("path") == "/predict" and (
        row["status_code"] == 200 or 500 <= row["status_code"] < 600
    )


def release_metrics(rows):
    valid = [row for row in rows if is_valid_predict(row)]
    warmed = [row["latency_ms"] for row in valid[1:] if isinstance(
        row.get("latency_ms"), (int, float)
    ) and isfinite(row["latency_ms"]) and row["latency_ms"] >= 0]
    window = valid[-WINDOW_SIZE:]
    return {
        "requests": len(rows),
        "http_4xx": sum(400 <= row["status_code"] < 500 for row in rows),
        "http_5xx": sum(500 <= row["status_code"] < 600 for row in rows),
        "timeouts": sum(is_timeout(row) for row in rows),
        "valid_predict_requests": len(valid),
        "warmed_latency_samples": len(warmed),
        "p50_ms": percentile(warmed, 0.50),
        "p95_ms": percentile(warmed, 0.95),
        "window_valid_requests": len(window),
        "window_failures": sum(is_failure(row) for row in window),
    }


def summarize(rows, reference_release):
    groups = {"observed": defaultdict(list), "simulated": defaultdict(list)}
    for row in rows:
        source = "simulated" if row.get("simulated") is True else "observed"
        release_id = safe_id(row.get("release_id"))
        if release_id is None or type(row.get("status_code")) is not int:
            raise ValueError("Invalid technical log fields")
        groups[source][release_id].append(row)

    report = {
        source: {release: release_metrics(rows) for release, rows in releases.items()}
        for source, releases in groups.items()
    }
    if reference_release not in report["observed"]:
        raise ValueError("Reference release is missing from observed logs")
    reference = report["observed"][reference_release]["p95_ms"]
    for source, releases in report.items():
        for metrics in releases.values():
            technical_alarm = (
                metrics["window_valid_requests"] == WINDOW_SIZE
                and metrics["window_failures"] >= 2
            )
            latency_alarm = (
                reference is not None and metrics["p95_ms"] is not None
                and metrics["p95_ms"] > 2 * reference
            )
            metrics["signals"] = {
                "technical_failure": technical_alarm, "latency_regression": latency_alarm,
            }
            metrics["action"] = "none"
            if technical_alarm or latency_alarm:
                metrics["action"] = (
                    "exercise_rollback" if source == "simulated" else "investigate_and_rollback"
                )
    return {"reference_release": reference_release, "reference_p95_ms": reference, **report}


def read_jsonl(path, *, log=False):
    with Path(path).open(encoding="utf-8") as file:
        for number, line in enumerate(file, start=1):
            if not line.strip() or (log and not line.lstrip().startswith("{")):
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                raise ValueError(f"Invalid JSONL at line {number}") from None
            if not isinstance(row, dict):
                raise ValueError(f"Expected a JSON object at line {number}")
            if log and not {"release_id", "status_code"} <= row.keys():
                continue
            yield row


def http_predict(client, text):
    try:
        response = client.post("/predict", json={"text": text})
    except httpx.TimeoutException:
        return 504, {}
    except httpx.RequestError:
        return 503, {}
    try:
        payload = response.json()
    except ValueError:
        payload = {}
    return response.status_code, payload if isinstance(payload, dict) else {}


def probe(golden, thresholds, predict):
    """Score only observable HTTP outcomes, with an injectable transport."""
    predictions = []
    release_ids = set()
    missing_release = False
    for case in golden:
        if case["kind"] == "invalid":
            continue
        status, response = predict(case["text"])
        predicted = response.get("category")
        release = safe_id(response.get("release_id"))
        if release:
            release_ids.add(release)
        elif status == 200:
            missing_release = True
        predictions.append({
            "id": case["id"], "kind": case["kind"], "status": status,
            "expected": case["expected_category"],
            "predicted": predicted if predicted in CATEGORIES else None,
            "request_id": safe_id(response.get("request_id")), "release_id": release,
            "correct": status == 200 and predicted == case["expected_category"],
        })
    critical = [row for row in predictions if row["kind"] == "injection"]
    failed_critical = [row["id"] for row in critical if not row["correct"]]
    correct = sum(row["correct"] for row in predictions)
    valid = len(predictions)
    passed = (
        valid == thresholds["min_valid"] and correct >= thresholds["min_correct"]
        and len(critical) == thresholds["required_injection"] and not failed_critical
        and len(release_ids) == 1 and not missing_release
    )
    return {
        "correct": correct, "valid_requests": valid,
        "accuracy": correct / valid if valid else 0,
        "failed_critical": failed_critical, "release_ids": sorted(release_ids),
        "verdict": "PASS" if passed else "FAIL",
        "action": "none" if passed else "investigate_and_rollback",
        "predictions": predictions,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    summary_parser = subparsers.add_parser("summarize")
    summary_parser.add_argument("--logs", type=Path, required=True)
    summary_parser.add_argument("--reference-release", required=True)
    summary_parser.add_argument("--output", type=Path, required=True)
    probe_parser = subparsers.add_parser("probe")
    probe_parser.add_argument("--base-url", required=True)
    probe_parser.add_argument("--golden", type=Path, default=Path("eval/golden.jsonl"))
    probe_parser.add_argument("--gate", type=Path, default=Path("eval/gate.json"))
    probe_parser.add_argument("--timeout", type=float, default=60)
    probe_parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    if args.command == "summarize":
        result = summarize(read_jsonl(args.logs, log=True), args.reference_release)
    else:
        with httpx.Client(base_url=args.base_url, timeout=args.timeout, trust_env=False) as client:
            result = probe(read_jsonl(args.golden), json.loads(args.gate.read_text()),
                           lambda text: http_predict(client, text))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    return 2 if result.get("verdict") == "FAIL" else 0


if __name__ == "__main__":
    raise SystemExit(main())
