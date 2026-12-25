from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TabMetadata(StrictModel):
    title: str = Field(default="Вкладка созвона", max_length=500)
    url: str | None = Field(default=None, max_length=4000)
    service_hint: str = Field(default="generic_browser_call", max_length=64)


class AudioConfig(StrictModel):
    encoding: Literal["pcm_s16le"]
    sample_rate: int = Field(ge=8000, le=192000)
    channels: Literal[1]
    chunk_ms: int = Field(default=250, ge=20, le=1000)


class AsrCorrection(StrictModel):
    wrong: str = Field(min_length=1, max_length=80)
    correct: str = Field(min_length=1, max_length=80)


class TriggerConfig(StrictModel):
    user_name: str = Field(default="Иван", min_length=1, max_length=80)
    strong: list[str] = Field(default_factory=lambda: ["Ваня", "Вань", "Ванёк", "Вонёк", "Ване", "Ваню", "Вдовин"])
    domain: list[str] = Field(default_factory=lambda: ["iOS", "айос", "ай оэс"])
    asr_corrections: list[AsrCorrection] = Field(default_factory=lambda: [
        AsrCorrection(wrong="айос", correct="iOS"),
        AsrCorrection(wrong="ай ос", correct="iOS"),
        AsrCorrection(wrong="ай оэс", correct="iOS"),
    ], max_length=50)
    strong_cooldown_sec: int = Field(default=10, ge=0, le=3600)
    domain_cooldown_sec: int = Field(default=60, ge=0, le=3600)
    episode_default_sec: int = Field(default=12, ge=3, le=120)
    episode_hard_cap_sec: int = Field(default=20, ge=5, le=300)


class RetentionConfig(StrictModel):
    save_transcript: bool = True
    save_audio: bool = False


class SessionStartPayload(StrictModel):
    auth_token: str = Field(min_length=16, max_length=512)
    tab: TabMetadata = Field(default_factory=TabMetadata)
    locale: str = Field(default="ru", max_length=16)
    audio: AudioConfig
    triggers: TriggerConfig = Field(default_factory=TriggerConfig)
    retention: RetentionConfig = Field(default_factory=RetentionConfig)


class Envelope(StrictModel):
    v: Literal[1]
    type: str = Field(min_length=3, max_length=64)
    session_id: UUID
    event_id: str = Field(min_length=1, max_length=128)
    ts: datetime
    payload: dict
