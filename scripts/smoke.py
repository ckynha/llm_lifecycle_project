"""Check the running API against an approved release manifest."""

import argparse
import json
import os
import re
from hashlib import sha256
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import UUID


VERSION_FIELDS = (
    "variant", "release_id", "git_commit", "model", "model_digest", "prompt_sha256", "run_id", "prompt_uri",
)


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
    check(bool(args.release_sha256 and re.fullmatch(r"[a-fA-F0-9]{64}", args.release_sha256)),
          "Expected manifest SHA-256 is required; use --release-sha256 or RELEASE_SHA256")
    data = args.manifest.read_bytes()
    expected_hash = args.release_sha256.lower()
    check(sha256(data).hexdigest() == expected_hash, "Release manifest SHA-256 mismatch")
    manifest = json.loads(data)
    check(manifest["gate"] == "PASS", "Release manifest is not approved")
    expected = {field: manifest[field] for field in VERSION_FIELDS}
    for field, value in expected.items():
        check(isinstance(value, str) and bool(value), f"Invalid manifest field: {field}")
    embedded_version = manifest.get("ollama_version")
    if embedded_version and args.ollama_version:
        check(embedded_version == args.ollama_version, "Expected Ollama version differs from the release manifest")
    ollama_version = embedded_version or args.ollama_version
    check(isinstance(ollama_version, str) and bool(ollama_version.strip()),
          "Expected Ollama version is required for archived releases")
    check(isinstance(manifest["options"], dict), "Invalid manifest options")
    expected.update({
        "manifest_sha256": expected_hash,
        "ollama_version": ollama_version,
        "options": manifest["options"],
        "prompt_version": manifest["prompt_version"],
    })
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
    parser.add_argument("--release-sha256", default=os.getenv("RELEASE_SHA256"),
                        help="expected SHA-256 from the approved publication.json")
    parser.add_argument("--ollama-version", default=os.getenv("RELEASE_OLLAMA_VERSION"),
                        help="expected locked engine version for an archived manifest")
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
