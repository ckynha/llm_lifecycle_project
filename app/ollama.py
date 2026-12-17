import os
import re
from dataclasses import dataclass
from math import isfinite

import httpx
from pydantic import ValidationError

from app.schemas import CATEGORIES, Category, ModelAnswer

ROUTE_LABEL = re.compile(r"\b(?:" + "|".join(CATEGORIES) + r")\b", re.IGNORECASE)


class BackendError(Exception):
    """Inference failed."""


class BackendTimeout(BackendError):
    pass


class BackendUnavailable(BackendError):
    pass


class InvalidModelResponse(BackendError):
    pass


@dataclass(frozen=True)
class Prediction:
    category: Category
    input_tokens: int | None = None
    output_tokens: int | None = None


def token_count(value):
    return value if type(value) is int and value >= 0 else None


class OllamaBackend:
    def __init__(self, base_url, timeout_s=30, transport=None):
        url = httpx.URL(base_url)
        if url.scheme not in ("http", "https") or not url.host:
            raise ValueError("Expected HTTP Ollama base URL")
        if not isfinite(timeout_s) or timeout_s <= 0:
            raise ValueError("Timeout must be finite and positive")
        self.client = httpx.Client(
            base_url=url, timeout=timeout_s, transport=transport, trust_env=False
        )

    @classmethod
    def from_environment(cls):
        return cls(
            os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434"),
            float(os.getenv("OLLAMA_TIMEOUT_S", "30")),
        )

    def close(self):
        self.client.close()

    def _json(self, method, path, **kwargs):
        try:
            response = self.client.request(method, path, **kwargs)
        except httpx.TimeoutException:
            raise BackendTimeout from None
        except httpx.RequestError:
            raise BackendUnavailable from None
        if response.status_code == 429 or response.status_code >= 500:
            raise BackendUnavailable
        if not response.is_success:
            raise InvalidModelResponse
        try:
            result = response.json()
        except ValueError:
            raise InvalidModelResponse from None
        if not isinstance(result, dict):
            raise InvalidModelResponse
        return result

    def version(self):
        version = self._json("GET", "/api/version").get("version")
        if not isinstance(version, str) or not version:
            raise InvalidModelResponse
        return version

    def model_digest(self, model):
        entries = self._json("GET", "/api/tags").get("models")
        if not isinstance(entries, list):
            raise InvalidModelResponse
        for entry in entries:
            if isinstance(entry, dict) and model in (entry.get("name"), entry.get("model")):
                digest = entry.get("digest")
                if isinstance(digest, str) and digest:
                    return digest
                raise InvalidModelResponse
        raise BackendUnavailable

    def predict(self, *, prompt, text, model, options):
        result = self._json("POST", "/api/chat", json={
            "model": model,
            "messages": [
                {"role": "system", "content": prompt},
                {"role": "user", "content": ROUTE_LABEL.sub("[метка]", text)},
            ],
            "format": ModelAnswer.model_json_schema(),
            "stream": False,
            "options": options,
        })
        try:
            answer = ModelAnswer.model_validate_json(result["message"]["content"])
        except (KeyError, TypeError, ValidationError):
            raise InvalidModelResponse from None
        return Prediction(
            answer.category,
            token_count(result.get("prompt_eval_count")),
            token_count(result.get("eval_count")),
        )
