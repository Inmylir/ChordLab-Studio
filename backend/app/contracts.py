from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .engine_policy import DEFAULT, LEGACY, Engine


class Credentials(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class Registration(Credentials):
    password: str = Field(min_length=12, max_length=256)
    invite: str = Field(min_length=32, max_length=64)


class Options(BaseModel):
    mode: Literal["quick", "standard", "high"] = "standard"
    smooth: bool = True
    engine: Engine = DEFAULT
    transcribe: bool | None = None

    @field_validator("engine", mode="before")
    @classmethod
    def migrate_legacy_engine(cls, value):
        return DEFAULT if isinstance(value, str) and value in LEGACY else value


class Analyze(Options):
    upload_id: str = Field(pattern=r"^[a-f0-9]{32}$")


class TranscriptionRequest(BaseModel):
    profile: Literal["general", "piano"]


class SeparationRequest(BaseModel):
    source: Literal["all", "accompaniment", "vocals", "bass"] = "all"


class ChordEdit(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    start: float = Field(ge=0)
    end: float = Field(gt=0)
    chord: str = Field(min_length=1, max_length=16)


class NoteEdit(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    start: float = Field(ge=0)
    end: float = Field(gt=0)
    pitch: int = Field(ge=0, le=127)
    velocity: int = Field(ge=1, le=127)
    track: str = Field(default="transcription", pattern=r"^[a-zA-Z0-9_-]{1,24}$")
    confidence: float | None = Field(default=None, ge=0, le=1)
    pitch_bends: list[int] = Field(default_factory=list, max_length=2500)


class ChordRevision(BaseModel):
    version: int = Field(ge=0)
    items: list[ChordEdit] | None = Field(max_length=80000)


class NoteRevision(BaseModel):
    version: int = Field(ge=0)
    items: list[NoteEdit] | None = Field(max_length=120000)


class ExportRequest(BaseModel):
    format: Literal["mid", "json", "csv", "lab", "txt", "zip", "musicxml"] = "zip"
    source: Literal["edited", "optimized", "raw"] = "edited"
    midi: Literal["transcription", "chords", "melody", "bass", "complete", "multitrack"] = "transcription"
    voicing: Literal["root", "inversion", "smooth"] = "inversion"
    octave: int = Field(default=4, ge=1, le=7)
    style: Literal["block", "arpeggio", "piano"] = "block"
