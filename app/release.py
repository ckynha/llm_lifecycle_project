from hashlib import sha256
from pathlib import Path
import re

from pydantic import BaseModel, Field, ValidationError


class Release(BaseModel):
    release_id: str = Field(min_length=1)
    variant: str = Field(min_length=1)
    model: str = Field(min_length=1)
    model_digest: str = Field(min_length=1)
    ollama_version: str | None = Field(default=None, min_length=1)
    options: dict
    prompt: str = Field(min_length=1)
    prompt_sha256: str
    git_commit: str = Field(min_length=1)
    run_id: str = Field(min_length=1)
    prompt_uri: str
    prompt_version: int | None = None
    gate: str | None = None

    def public_version(self, manifest_sha256=None):
        return {**self.model_dump(exclude={"prompt", "gate"}), "manifest_sha256": manifest_sha256}


def load_release(manifest, path, *, expected_sha256=None):
    manifest_sha256 = None
    try:
        if manifest is None:
            if not isinstance(expected_sha256, str) or not re.fullmatch(r"[a-fA-F0-9]{64}", expected_sha256):
                raise RuntimeError("RELEASE_SHA256 must contain the expected manifest SHA-256")
            data = Path(path).read_bytes()
            manifest_sha256 = sha256(data).hexdigest()
            if manifest_sha256 != expected_sha256.lower():
                raise RuntimeError("Release manifest SHA-256 mismatch")
            release = Release.model_validate_json(data)
        else:
            release = Release.model_validate(manifest)
    except (OSError, ValidationError):
        raise RuntimeError("Invalid release manifest") from None
    if sha256(release.prompt.encode()).hexdigest() != release.prompt_sha256:
        raise RuntimeError("Release prompt SHA-256 mismatch")
    return release, manifest_sha256


def expected_ollama_version(release, configured_version):
    if release.ollama_version:
        if configured_version and configured_version != release.ollama_version:
            raise RuntimeError("RELEASE_OLLAMA_VERSION differs from the release manifest")
        return release.ollama_version
    if not configured_version or not configured_version.strip():
        raise RuntimeError("RELEASE_OLLAMA_VERSION is required for archived releases")
    return configured_version
