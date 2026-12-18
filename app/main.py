import json
import os
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from time import perf_counter
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from app.ollama import (
    BackendError, BackendTimeout, BackendUnavailable, InvalidModelResponse, OllamaBackend,
)
from app.release import expected_ollama_version, load_release
from app.schemas import ModelAnswer, PredictRequest, PredictResponse


def error_response(request, status, code):
    request.state.error_code = code
    return JSONResponse(status_code=status, content={
        "error_code": code, "request_id": request.state.request_id,
    })


def normalized_digest(value):
    return value.lower().removeprefix("sha256:")


def create_app(release: dict | None = None, backend=None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app):
        manifest, manifest_sha256 = load_release(
            release, os.getenv("RELEASE_FILE", ".runtime/releases/selected.json"),
            expected_sha256=os.getenv("RELEASE_SHA256"),
        )
        verify_deployment = release is None or backend is None
        if verify_deployment:
            if manifest.gate != "PASS" or not manifest.prompt_uri:
                raise RuntimeError("An approved release is required")
            version = expected_ollama_version(manifest, os.getenv("RELEASE_OLLAMA_VERSION"))
            manifest = manifest.model_copy(update={"ollama_version": version})
        app.state.release = manifest
        app.state.manifest_sha256 = manifest_sha256
        app.state.backend = backend if backend is not None else OllamaBackend.from_environment()
        try:
            if verify_deployment:
                try:
                    actual_version = app.state.backend.version()
                    actual_digest = app.state.backend.model_digest(manifest.model)
                except BackendError:
                    raise RuntimeError("Installed Ollama runtime could not be verified") from None
                if actual_version != manifest.ollama_version:
                    raise RuntimeError("Installed Ollama version mismatch")
                if normalized_digest(actual_digest) != normalized_digest(manifest.model_digest):
                    raise RuntimeError("Installed model digest mismatch")
            yield
        finally:
            if backend is None:
                app.state.backend.close()

    app = FastAPI(title="Student Helpdesk Router", lifespan=lifespan)

    @app.middleware("http")
    async def request_log(request: Request, call_next):
        start = perf_counter()
        state = request.state
        state.request_id = str(uuid4())
        try:
            response = await call_next(request)
        except Exception:
            response = error_response(request, 500, "internal_error")
        response.headers["X-Request-ID"] = state.request_id
        path = request.url.path
        method = request.method
        print(json.dumps({
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "request_id": state.request_id,
            "release_id": app.state.release.release_id,
            "method": method if method in {"GET", "POST", "HEAD", "OPTIONS", "PUT", "PATCH", "DELETE"} else "OTHER",
            "path": path if path in {"/health", "/version", "/predict", "/docs", "/openapi.json", "/redoc"} else "<unmatched>",
            "status_code": response.status_code,
            "latency_ms": round((perf_counter() - start) * 1000, 3),
            "error_code": getattr(state, "error_code", f"http_{response.status_code}" if response.status_code >= 400 else None),
            "input_len": getattr(state, "input_len", None),
            "output_len": getattr(state, "output_len", None),
            "input_tokens": getattr(state, "input_tokens", None),
            "output_tokens": getattr(state, "output_tokens", None),
        }, ensure_ascii=False), flush=True)
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, error: RequestValidationError):
        if isinstance(error.body, dict) and isinstance(error.body.get("text"), str):
            request.state.input_len = len(error.body["text"])
        return error_response(request, 422, "invalid_request")

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/version")
    def version():
        return {
            **app.state.release.public_version(app.state.manifest_sha256),
            "service_git_commit": os.getenv("SERVICE_GIT_COMMIT"),
        }

    @app.post("/predict", response_model=PredictResponse)
    def predict(payload: PredictRequest, request: Request):
        manifest = app.state.release
        request.state.input_len = len(payload.text)
        try:
            result = app.state.backend.predict(
                prompt=manifest.prompt, text=payload.text.strip(),
                model=manifest.model, options=manifest.options,
            )
            answer = ModelAnswer(category=result.category)
        except BackendTimeout:
            return error_response(request, 504, "backend_timeout")
        except BackendUnavailable:
            return error_response(request, 503, "backend_unavailable")
        except (InvalidModelResponse, ValidationError):
            return error_response(request, 502, "invalid_model_response")
        request.state.output_len = len(answer.category)
        request.state.input_tokens = result.input_tokens
        request.state.output_tokens = result.output_tokens
        return PredictResponse(
            category=answer.category,
            request_id=request.state.request_id,
            release_id=manifest.release_id,
        )

    return app


app = create_app()
