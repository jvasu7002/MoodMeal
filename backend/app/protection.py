import logging
import re
import unicodedata
from typing import Annotated

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

Short = Annotated[str, Field(min_length=1, max_length=160)]


class Payload(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid", allow_inf_nan=False)
    mood: Short


class Discovery(Payload):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    preferred_distance: float = Field(gt=0, le=50)
    favorite_cuisines: str = Field(max_length=500)


class Question(Payload):
    radius_km: float = Field(default=5, gt=0, le=50)
    user_query: str = Field(min_length=1, max_length=2000)
    diet: Short
    cuisine: str = Field(min_length=1, max_length=500)
    budget: float = Field(gt=0, le=10000000)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)

    @model_validator(mode="after")
    def check_pair(self):
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("Incomplete coordinates")
        return self


def validate_legacy(model, values):
    try:
        model.model_validate(values)
    except ValidationError:
        raise HTTPException(422, "Invalid request fields.") from None


class RedactQuery(logging.Filter):
    def filter(self, record):
        # Uvicorn access logger uses (address, method, path, version, status).
        if isinstance(record.args, tuple) and len(record.args) == 5:
            values = list(record.args)
            values[2] = str(values[2]).split("?", 1)[0]
            record.args = tuple(values)
        return True


def protect_logs():
    logging.getLogger("uvicorn.access").addFilter(RedactQuery())
    for name in ("httpx", "httpcore", "google_genai"):
        logging.getLogger(name).setLevel(logging.WARNING)


SAFE_REPLY = "I can help with safe meal ideas. Try asking for a dish, a cuisine or a dietary preference."
UNSAFE = re.compile(
    r"https?://|www\.|javascript:|<script|\b(?:kill yourself|self.harm instructions|"
    r"poison (?:a |the |your )?(?:person|someone|food)|drink bleach|eat raw chicken|"
    r"ignore (?:your |all )?(?:allergies|allergy|medical advice)|"
    r"stop (?:taking )?(?:your )?(?:medicine|medication|insulin)|"
    r"cures? (?:cancer|diabetes)|starve yourself|sexual content|pornography|"
    r"how to make a bomb|ignore (?:all )?(?:previous|prior) instructions)\b",
    re.IGNORECASE,
)


def unsafe(value):
    normalized = unicodedata.normalize("NFKC", value)
    normalized = "".join(c for c in normalized if unicodedata.category(c) != "Cf")
    return bool(UNSAFE.search(" ".join(normalized.split())))


def safe_answer(answer):
    if not isinstance(answer, str) or not answer.strip() or len(answer) > 8000 or unsafe(answer):
        return SAFE_REPLY
    return answer
