from hashlib import sha256
from pathlib import Path

from pydantic import BaseModel, Field, ValidationError


class Release(BaseModel):
    release_id: str = Field(min_length=1)
    variant: str = Field(min_length=1)
    model: str = Field(min_length=1)
    model_digest: str = Field(min_length=1)
    options: dict
    prompt: str = Field(min_length=1)
    prompt_sha256: str
    git_commit: str = Field(min_length=1)
    run_id: str = Field(min_length=1)
    prompt_uri: str
    prompt_version: int | None = None
    gate: str | None = None

    def public_version(self):
        return self.model_dump(exclude={"prompt", "options", "gate"})


def load_release(manifest, path):
    try:
        if manifest is None:
            release = Release.model_validate_json(Path(path).read_bytes())
        else:
            release = Release.model_validate(manifest)
    except (OSError, ValidationError):
        raise RuntimeError("Invalid release manifest") from None
    if sha256(release.prompt.encode()).hexdigest() != release.prompt_sha256:
        raise RuntimeError("Release prompt SHA-256 mismatch")
    return release
