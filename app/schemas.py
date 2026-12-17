from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, StrictStr, field_validator

Category = Literal["access", "schedule", "assignments", "manual_review"]
CATEGORIES = get_args(Category)


class PredictRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: StrictStr = Field(max_length=500)

    @field_validator("text")
    @classmethod
    def validate_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Text must not be blank")
        return value


class ModelAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    category: Category


class PredictResponse(ModelAnswer):
    request_id: str
    release_id: str
