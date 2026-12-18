import json
import shutil
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.ollama import OllamaBackend
from pipeline import core, tracking
from scripts import smoke


ROOT = Path(__file__).resolve().parents[1]


def archived_release(variant):
    directory = ROOT / "artifacts/evaluations" / variant
    publication = json.loads((directory / "publication.json").read_bytes())
    data = (ROOT / publication["release_file"]).read_bytes()
    assert sha256(data).hexdigest() == publication["release_sha256"]
    version = json.loads((directory / "model.lock.json").read_bytes())["ollama_version"]
    return data, publication["release_sha256"], version


def stage_release(tmp_path, monkeypatch, variant="v3", *, fresh=False):
    data, expected, version = archived_release(variant)
    manifest = json.loads(data)
    if fresh:
        manifest["ollama_version"] = version
        data = json.dumps(manifest).encode()
        expected = sha256(data).hexdigest()
        monkeypatch.delenv("RELEASE_OLLAMA_VERSION", raising=False)
    else:
        assert "ollama_version" not in manifest
        monkeypatch.setenv("RELEASE_OLLAMA_VERSION", version)
    path = tmp_path / f"{variant}.json"
    path.write_bytes(data)
    monkeypatch.setenv("RELEASE_FILE", str(path))
    monkeypatch.setenv("RELEASE_SHA256", expected)
    return path, manifest, expected, version


def mock_ollama(monkeypatch, manifest, version, *, model_digest=None):
    calls = []

    def handle(request):
        calls.append(request.url.path)
        if request.url.path == "/api/version":
            return httpx.Response(200, json={"version": version})
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{
                "name": manifest["model"], "digest": model_digest or manifest["model_digest"],
            }]})
        assert request.url.path == "/api/chat"
        payload = json.loads(request.content)
        assert payload["options"] == manifest["options"]
        return httpx.Response(200, json={"message": {"content": '{"category":"access"}'}})

    monkeypatch.setattr(OllamaBackend, "from_environment", lambda: OllamaBackend(
        "http://mock", transport=httpx.MockTransport(handle)
    ))
    return calls


@pytest.mark.parametrize("variant,fresh", [("v2", False), ("v3", False), ("v3", True)])
def test_file_startup_and_smoke_bind_exact_manifest(tmp_path, monkeypatch, variant, fresh):
    path, manifest, expected, version = stage_release(tmp_path, monkeypatch, variant, fresh=fresh)
    calls = mock_ollama(monkeypatch, manifest, version)
    with TestClient(create_app()) as client:
        version_body = client.get("/version").json()
        assert version_body["manifest_sha256"] == expected
        assert version_body["ollama_version"] == version
        assert version_body["options"] == manifest["options"]
        assert version_body["release_id"] == manifest["release_id"]

        def request(_base_url, route, payload=None):
            response = client.get(route) if payload is None else client.post(route, json=payload)
            return response.status_code, response.json(), response.headers.get("X-Request-ID")

        monkeypatch.setattr(smoke, "get_json", request)
        args = SimpleNamespace(manifest=path, release_sha256=expected,
                               ollama_version=None if fresh else version,
                               service_commit=None, base_url="http://testserver")
        smoke.verify(args, {})
        original_request = request

        def different_options(base_url, route, payload=None):
            code, result, request_id = original_request(base_url, route, payload)
            if route == "/version":
                result["options"] = {**result["options"], "temperature": 1}
            return code, result, request_id

        monkeypatch.setattr(smoke, "get_json", different_options)
        with pytest.raises(ValueError, match="Version mismatch: options"):
            smoke.verify(args, {})
    assert calls == ["/api/version", "/api/tags", "/api/chat"]
    assert sha256(path.read_bytes()).hexdigest() == expected


@pytest.mark.parametrize("expected,message", [
    (None, "RELEASE_SHA256"), ("", "RELEASE_SHA256"), ("invalid", "RELEASE_SHA256"),
    ("0" * 64, "Release manifest SHA-256 mismatch"),
])
def test_file_startup_requires_expected_sha(tmp_path, monkeypatch, expected, message):
    _, manifest, _, version = stage_release(tmp_path, monkeypatch, fresh=True)
    if expected is None:
        monkeypatch.delenv("RELEASE_SHA256", raising=False)
    else:
        monkeypatch.setenv("RELEASE_SHA256", expected)
    calls = mock_ollama(monkeypatch, manifest, version)
    with pytest.raises(RuntimeError, match=message):
        with TestClient(create_app()):
            pytest.fail("A verified release is required")
    assert calls == []


@pytest.mark.parametrize("option,value", [("temperature", 1), ("num_predict", 1)])
def test_file_startup_and_smoke_reject_options_changed_under_same_release_id(
    tmp_path, monkeypatch, option, value,
):
    path, manifest, expected, version = stage_release(tmp_path, monkeypatch, fresh=True)
    manifest["options"][option] = value
    path.write_text(json.dumps(manifest))
    calls = mock_ollama(monkeypatch, manifest, version)
    with pytest.raises(RuntimeError, match="Release manifest SHA-256 mismatch"):
        with TestClient(create_app()):
            pytest.fail("A modified manifest must never start")
    args = SimpleNamespace(manifest=path, release_sha256=expected, ollama_version=None,
                           service_commit=None, base_url="http://testserver")
    with pytest.raises(ValueError, match="Release manifest SHA-256 mismatch"):
        smoke.verify(args, {})
    assert calls == []


@pytest.mark.parametrize("fresh,configured,actual,message", [
    (False, None, "0.31.2", "RELEASE_OLLAMA_VERSION is required"),
    (False, "0.31.2", "0.31.3", "Installed Ollama version mismatch"),
    (True, "0.31.3", "0.31.2", "RELEASE_OLLAMA_VERSION differs"),
    (True, None, "0.31.3", "Installed Ollama version mismatch"),
])
def test_file_startup_rejects_missing_or_mismatched_runtime_version(
    tmp_path, monkeypatch, fresh, configured, actual, message,
):
    _, manifest, _, _ = stage_release(tmp_path, monkeypatch, fresh=fresh)
    if configured is None:
        monkeypatch.delenv("RELEASE_OLLAMA_VERSION", raising=False)
    else:
        monkeypatch.setenv("RELEASE_OLLAMA_VERSION", configured)
    mock_ollama(monkeypatch, manifest, actual)
    with pytest.raises(RuntimeError, match=message):
        with TestClient(create_app()):
            pytest.fail("A matching engine is required")


def test_file_startup_rejects_mismatched_model_digest(tmp_path, monkeypatch):
    _, manifest, _, version = stage_release(tmp_path, monkeypatch, fresh=True)
    mock_ollama(monkeypatch, manifest, version, model_digest="0" * 64)
    with pytest.raises(RuntimeError, match="Installed model digest mismatch"):
        with TestClient(create_app()):
            pytest.fail("A matching model is required")


def test_rollback_requires_switching_expected_sha_with_manifest(tmp_path, monkeypatch):
    stable_path, stable, stable_sha, version = stage_release(tmp_path, monkeypatch, "v2")
    mock_ollama(monkeypatch, stable, version)
    with TestClient(create_app()) as client:
        assert client.get("/version").json()["release_id"] == stable["release_id"]
    _, candidate, candidate_sha, version = stage_release(tmp_path, monkeypatch, "v3")
    mock_ollama(monkeypatch, candidate, version)
    with TestClient(create_app()) as client:
        assert client.get("/version").json()["release_id"] == candidate["release_id"]

    monkeypatch.setenv("RELEASE_FILE", str(stable_path))
    assert candidate_sha != stable_sha
    with pytest.raises(RuntimeError, match="Release manifest SHA-256 mismatch"):
        with TestClient(create_app()):
            pytest.fail("Wrong release hash must prevent rollback")
    monkeypatch.setenv("RELEASE_SHA256", stable_sha)
    calls = mock_ollama(monkeypatch, stable, version)
    with TestClient(create_app()) as client:
        response = client.get("/version").json()
        assert response["release_id"] == stable["release_id"]
        assert response["manifest_sha256"] == stable_sha
    assert calls == ["/api/version", "/api/tags"]


def stage_publication(tmp_path, monkeypatch, *, reuse_archived):
    source = ROOT / "artifacts/evaluations/v3"
    directory = tmp_path / "runs" / "test-release"
    shutil.copytree(source, directory)
    publication_path = directory / "publication.json"
    publication = json.loads(publication_path.read_bytes())
    release_file = tmp_path / "releases" / f"{publication['release_id']}.json"
    run_id = publication["run_id"]
    uri = publication["prompt_uri"]
    version = int(uri.rsplit("/", 1)[-1])
    if reuse_archived:
        release_file.parent.mkdir()
        release_file.write_bytes((ROOT / publication["release_file"]).read_bytes())
        tags = {"published_prompt_uri": uri}
    else:
        publication_path.unlink()
        tags = {}

    client = SimpleNamespace(
        set_tag=lambda _run_id, name, value: tags.__setitem__(name, value),
        set_trace_tag=lambda *_: None,
    )
    run = SimpleNamespace(info=SimpleNamespace(run_id=run_id), data=SimpleNamespace(tags=tags))
    monkeypatch.setattr(tracking, "approved_run", lambda *_: (client, run))
    monkeypatch.setattr(tracking, "register_prompt", lambda *_: (uri, version))

    def verify_prompt(actual_uri, actual_version, prompt, prompt_tags):
        assert actual_uri == uri and actual_version == version
        assert prompt == (directory / "prompt.txt").read_text()
        assert prompt_tags["run_id"] == run_id

    monkeypatch.setattr(tracking, "verify_prompt", verify_prompt)
    return release_file, publication_path, publication


def test_publish_preserves_legacy_bytes_and_does_not_reapprove_changed_sha(tmp_path, monkeypatch):
    release_file, publication_path, original = stage_publication(tmp_path, monkeypatch, reuse_archived=True)
    original_bytes = release_file.read_bytes()
    assert "ollama_version" not in json.loads(original_bytes)
    repeated = core.publish("test-release", tmp_path)
    assert repeated["reused"] is True
    assert repeated["release_id"] == original["release_id"]
    assert repeated["release_sha256"] == original["release_sha256"]
    assert release_file.read_bytes() == original_bytes

    # Even byte-only changes must not cause publish to replace the trusted hash.
    previous_publication = publication_path.read_bytes()
    release_file.write_bytes(original_bytes + b"\n")
    with pytest.raises(ValueError, match="Stored release manifest SHA-256 differs from publication"):
        core.publish("test-release", tmp_path)
    assert publication_path.read_bytes() == previous_publication


def test_publish_new_manifest_includes_version_and_is_idempotent(tmp_path, monkeypatch):
    release_file, _, original = stage_publication(tmp_path, monkeypatch, reuse_archived=False)
    checked = []
    # The archived evaluation supplies realistic inputs and metrics. Source freshness
    # is tested separately; this unit test exercises publication's format and reuse.
    monkeypatch.setattr(core, "verify_current_sources", lambda inputs, _root: checked.append(inputs))
    publication = core.publish("test-release", tmp_path)
    assert publication["reused"] is False
    data = release_file.read_bytes()
    manifest = json.loads(data)
    assert manifest["ollama_version"] == "0.31.2"
    assert manifest["release_id"] == original["release_id"]
    assert publication["release_sha256"] == sha256(data).hexdigest()
    repeated = core.publish("test-release", tmp_path)
    assert repeated["reused"] is True
    assert repeated["release_sha256"] == publication["release_sha256"]
    assert release_file.read_bytes() == data
    assert len(checked) == 1
