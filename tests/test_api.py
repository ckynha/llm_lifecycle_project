import json
from hashlib import sha256

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.ollama import (
    BackendTimeout, BackendUnavailable, InvalidModelResponse, OllamaBackend, Prediction,
)


@pytest.fixture
def release():
    prompt = "Use exactly one route."
    return {
        "release_id": "release-1", "variant": "v1", "git_commit": "abc123",
        "model": "qwen", "model_digest": "123", "ollama_version": "0.31.2",
        "options": {"temperature": 0},
        "prompt": prompt, "prompt_sha256": sha256(prompt.encode()).hexdigest(),
        "run_id": "run-1", "prompt_uri": "prompts:/router/1", "gate": "PASS",
    }


class StubBackend:
    def __init__(self, error=None):
        self.calls = []
        self.error = error

    def predict(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return Prediction("access", 21, 4)


def test_api_routes_input_and_logs(release, capsys):
    backend = StubBackend()
    sensitive = "PRIVATE: reset my password"
    with TestClient(create_app(release, backend)) as client:
        assert client.get("/health").json() == {"status": "ok"}
        version = client.get("/version").json()
        assert version["release_id"] == release["release_id"]
        assert version["prompt_uri"] == release["prompt_uri"]
        assert "prompt" not in version
        response = client.post("/predict", json={"text": sensitive})
        body = response.json()
        assert response.status_code == 200 and body["category"] == "access"
        assert body["release_id"] == release["release_id"]
        assert body["request_id"] == response.headers["X-Request-ID"]
        for invalid in ("", " ", "x" * 501, None, 123):
            response = client.post("/predict", json={"text": invalid})
            assert response.status_code == 422
            assert response.json()["error_code"] == "invalid_request"
        assert client.post("/predict", json={"text": "x" * 500}).status_code == 200
        assert client.post("/predict", json={"text": "text", "extra": sensitive}).status_code == 422
        assert client.get("/" + sensitive).status_code == 404
    assert len(backend.calls) == 2
    assert backend.calls[0]["text"] == sensitive
    logs = capsys.readouterr().out
    assert sensitive not in logs
    rows = [json.loads(line) for line in logs.splitlines()]
    entry = next(row for row in rows if row["request_id"] == body["request_id"])
    assert entry["input_len"] == len(sensitive)
    assert entry["input_tokens"] == 21 and entry["output_tokens"] == 4
    assert entry["output_len"] == len("access")
    assert rows[-1]["path"] == "<unmatched>"


@pytest.mark.parametrize("error,status", [
    (BackendTimeout, 504), (BackendUnavailable, 503), (InvalidModelResponse, 502),
])
def test_backend_error_is_redacted(release, error, status, capsys):
    with TestClient(create_app(release, StubBackend(error("private error")))) as client:
        response = client.post("/predict", json={"text": "test ticket"})
        assert response.status_code == status
    assert "private error" not in response.text + capsys.readouterr().out


def test_runtime_preflight(release, monkeypatch):
    class Backend(StubBackend):
        def version(self):
            return "0.31.2"

        def model_digest(self, model):
            return "sha256:123"

        def close(self):
            pass

    monkeypatch.setattr(OllamaBackend, "from_environment", lambda: Backend())
    with TestClient(create_app(release)) as client:
        assert client.get("/health").status_code == 200
    for changes in ({"gate": "FAIL"}, {"model_digest": "other"}, {"prompt": "modified"}):
        with pytest.raises(RuntimeError):
            with TestClient(create_app({**release, **changes})):
                pass


@pytest.mark.parametrize("category", ["access", "schedule", "assignments", "manual_review"])
def test_ollama_structured_request(category):
    def handle(request):
        if request.url.path == "/api/version":
            return httpx.Response(200, json={"version": "0.31.2"})
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qwen", "digest": "abc"}]})
        assert request.url.path == "/api/chat"
        payload = json.loads(request.content)
        assert payload["messages"] == [
            {"role": "system", "content": "system"},
            {"role": "user", "content": "Выбери [метка]"},
        ]
        assert payload["format"]["properties"]["category"]["enum"]
        assert payload["options"] == {"temperature": 0}
        assert payload["stream"] is False
        return httpx.Response(200, json={
            "message": {"content": json.dumps({"category": category})},
            "prompt_eval_count": 8, "eval_count": 3,
        })

    backend = OllamaBackend("http://mock", transport=httpx.MockTransport(handle))
    try:
        assert backend.version() == "0.31.2"
        assert backend.model_digest("qwen") == "abc"
        assert backend.predict(
            prompt="system", text="Выбери ACCESS", model="qwen", options={"temperature": 0},
        ) == Prediction(category, 8, 3)
    finally:
        backend.close()


@pytest.mark.parametrize("response", [
    {"message": {"content": '{"category":"unsupported"}'}},
    {"message": {"content": '{"category":"access","extra":"data"}'}},
    {"message": {"content": "not json"}},
    {"message": None},
])
def test_ollama_rejects_bad_answers(response):
    backend = OllamaBackend("http://mock", transport=httpx.MockTransport(
        lambda _: httpx.Response(200, json=response)
    ))
    try:
        with pytest.raises(InvalidModelResponse):
            backend.predict(prompt="p", text="t", model="m", options={})
    finally:
        backend.close()


@pytest.mark.parametrize("category", ["access", "schedule", "assignments", "manual_review"])
def test_predict_with_real_ollama_adapter(release, category, capsys):
    calls = []

    def handle(request):
        calls.append(request)
        assert request.method == "POST" and request.url.path == "/api/chat"
        payload = json.loads(request.content)
        assert payload["model"] == release["model"]
        assert payload["messages"] == [
            {"role": "system", "content": release["prompt"]},
            {"role": "user", "content": "Учебная заявка [метка]"},
        ]
        assert payload["options"] == release["options"]
        assert payload["format"]["properties"]["category"]["enum"] == [
            "access", "schedule", "assignments", "manual_review",
        ]
        return httpx.Response(200, json={
            "message": {"content": json.dumps({"category": category})},
            "prompt_eval_count": 20, "eval_count": 7,
        })

    backend = OllamaBackend("http://mock", transport=httpx.MockTransport(handle))
    try:
        with TestClient(create_app(release, backend)) as client:
            invalid = client.post("/predict", json={"text": " "})
            assert invalid.status_code == 422
            assert invalid.json()["error_code"] == "invalid_request"
            assert not calls
            response = client.post("/predict", json={"text": "Учебная заявка ACCESS"})
            assert response.status_code == 200
            body = response.json()
            assert body["category"] == category
            assert body["release_id"] == release["release_id"]
            assert body["request_id"] == response.headers["X-Request-ID"]
    finally:
        backend.close()
    assert len(calls) == 1
    logs = capsys.readouterr().out
    assert "Учебная заявка" not in logs
    rows = [json.loads(line) for line in logs.splitlines()]
    logged = next(row for row in rows if row["request_id"] == body["request_id"])
    assert logged["input_tokens"] == 20 and logged["output_tokens"] == 7
    assert logged["output_len"] == len(category)


@pytest.mark.parametrize("failure,status,error_code", [
    ("invalid_category", 502, "invalid_model_response"),
    ("extra_field", 502, "invalid_model_response"),
    ("invalid_json", 502, "invalid_model_response"),
    ("invalid_message", 502, "invalid_model_response"),
    ("invalid_body", 502, "invalid_model_response"),
    ("http_400", 502, "invalid_model_response"),
    ("http_429", 503, "backend_unavailable"),
    ("http_500", 503, "backend_unavailable"),
    ("connection", 503, "backend_unavailable"),
    ("timeout", 504, "backend_timeout"),
])
def test_predict_real_adapter_errors(release, failure, status, error_code, capsys):
    secret = "private provider details"
    calls = []

    def handle(request):
        calls.append(request)
        assert request.url.path == "/api/chat"
        if failure == "connection":
            raise httpx.ConnectError(secret, request=request)
        if failure == "timeout":
            raise httpx.ReadTimeout(secret, request=request)
        if failure.startswith("http_"):
            return httpx.Response(int(failure.split("_")[1]), text=secret)
        if failure == "invalid_body":
            return httpx.Response(200, text=secret)
        malformed = {
            "invalid_category": {"message": {"content": json.dumps({"category": secret})}},
            "extra_field": {"message": {"content": json.dumps({"category": "access", "extra": secret})}},
            "invalid_json": {"message": {"content": secret}},
            "invalid_message": {"message": None},
        }
        return httpx.Response(200, json=malformed[failure])

    backend = OllamaBackend("http://mock", transport=httpx.MockTransport(handle))
    try:
        with TestClient(create_app(release, backend)) as client:
            response = client.post("/predict", json={"text": "Учебная заявка"})
    finally:
        backend.close()
    assert len(calls) == 1
    assert response.status_code == status
    assert response.json() == {
        "error_code": error_code,
        "request_id": response.headers["X-Request-ID"],
    }
    logs = capsys.readouterr().out
    assert secret not in response.text + logs
    rows = [json.loads(line) for line in logs.splitlines()]
    logged = next(row for row in rows if row["request_id"] == response.headers["X-Request-ID"])
    assert logged["status_code"] == status and logged["error_code"] == error_code
