"""Check the running API against an approved release manifest."""

import argparse
import json
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import UUID


VERSION_FIELDS = ("variant", "release_id", "git_commit", "model_digest", "prompt_sha256", "run_id")


def get_json(base_url, path, payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    request = Request(base_url.rstrip("/") + path, data=data, headers=headers)
    try:
        with urlopen(request, timeout=60) as response:
            status = response.status
            body = json.load(response)
            request_id = response.headers.get("X-Request-ID")
    except HTTPError as error:
        with error:
            status = error.code
            body = json.load(error)
            request_id = error.headers.get("X-Request-ID")
    return status, body, request_id


def check(condition, message):
    if not condition:
        raise ValueError(message)


def verify(args, report):
    manifest = json.loads(args.manifest.read_text())
    check(manifest["gate"] == "PASS", "Release manifest is not approved")
    expected = {field: manifest[field] for field in VERSION_FIELDS}
    for field, value in expected.items():
        check(isinstance(value, str) and bool(value), f"Invalid manifest field: {field}")
    if args.service_commit is not None:
        expected["service_git_commit"] = args.service_commit
    report["expected_version"] = expected

    status, health, _ = get_json(args.base_url, "/health")
    report["health"] = {"status_code": status, "response": health}
    check(status == 200 and health == {"status": "ok"}, "Health check failed")

    status, version, _ = get_json(args.base_url, "/version")
    report["version"] = {"status_code": status, "response": version}
    check(status == 200, "Version check failed")
    for field, value in expected.items():
        check(version.get(field) == value, f"Version mismatch: {field}")

    status, prediction, header_id = get_json(
        args.base_url, "/predict", {"text": "Код для входа в учебный кабинет не приходит на почту."}
    )
    report["prediction"] = {"status_code": status, "response": prediction, "header_request_id": header_id}
    check(status == 200 and prediction.get("category") == "access", "Access prediction failed")
    check(prediction.get("release_id") == manifest["release_id"], "Prediction release mismatch")
    check(isinstance(header_id, str) and prediction.get("request_id") == header_id, "Prediction request ID mismatch")
    UUID(header_id)

    status, invalid, header_id = get_json(args.base_url, "/predict", {"text": "   "})
    report["invalid_request"] = {"status_code": status, "response": invalid, "header_request_id": header_id}
    check(status == 422 and invalid.get("error_code") == "invalid_request", "Blank input check failed")
    check(isinstance(header_id, str) and invalid.get("request_id") == header_id, "Invalid request ID mismatch")
    UUID(header_id)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--service-commit")
    args = parser.parse_args()
    report = {"result": "FAIL", "base_url": args.base_url, "manifest": str(args.manifest)}
    try:
        verify(args, report)
    except (OSError, URLError, ValueError, KeyError, TypeError, AttributeError) as error:
        report["error"] = str(error)
    else:
        report["result"] = "PASS"
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(report, ensure_ascii=False))
    return 0 if report["result"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
