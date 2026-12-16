from datetime import datetime
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, NaiveDatetime, model_validator

# Wide physical limits that reject impossible values. These are NOT alert thresholds.


class ReadingIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pond_id: int
    recorded_at: AwareDatetime
    source: Literal["synthetic", "replay", "device"]
    # Replayed readings get a new recorded_at, so they must also say when they were measured.
    original_recorded_at: NaiveDatetime | None = None
    temperature_c: float | None = Field(None, ge=-5, le=60)
    ph: float | None = Field(None, ge=0, le=14)
    dissolved_oxygen_mg_l: float | None = Field(None, ge=0, le=40)
    ammonia_mg_l: float | None = Field(None, ge=0, le=100)
    turbidity_ntu: float | None = Field(None, ge=0, le=5000)

    @model_validator(mode="after")
    def original_time_only_for_replay(self):
        if (self.source == "replay") != (self.original_recorded_at is not None):
            raise ValueError("original_recorded_at is required for replay, and only for replay")
        return self


class ReadingOut(ReadingIn):
    model_config = ConfigDict(from_attributes=True)

    id: int


class PondOut(BaseModel):
    id: int
    name: str
    species: str
    latest: ReadingOut | None


class Range(BaseModel):
    avg: float
    min: float
    max: float


class HistoryPoint(BaseModel):
    """One time slot. A metric is null when no reading in the slot had a value."""

    at: datetime  # start of the slot
    temperature_c: Range | None = None
    ph: Range | None = None
    dissolved_oxygen_mg_l: Range | None = None
    ammonia_mg_l: Range | None = None
    turbidity_ntu: Range | None = None


class HistorySeries(BaseModel):
    source: str
    points: list[HistoryPoint]


class HistoryOut(BaseModel):
    start: datetime
    end: datetime
    slot_seconds: int
    series: list[HistorySeries]


class ActionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    trigger: Literal["alert", "emergency", "schedule"]
    status: str
    reason: str | None
    grams: int | None
    created_at: datetime
    decided_by: str | None
    started_at: datetime | None
    ends_at: datetime | None
    finished_at: datetime | None


class LogEntryOut(ActionOut):
    pond_id: int
    pond_name: str
    device: Literal["aerator", "feeder"]


class DeviceOut(BaseModel):
    pond_id: int
    kind: Literal["aerator", "feeder"]
    last_seen_at: datetime | None
    active: ActionOut | None  # the action that is not finished yet
    by_hand_at: datetime | None  # when a person last said they switched it on themselves


class FeedOut(BaseModel):
    action_id: int
    grams: int


class WorkOut(BaseModel):
    aerator_until: datetime | None  # run until then. None means off
    feed: FeedOut | None  # one meal, handed out only once


class CauseOut(BaseModel):
    name: str
    confidence: Literal["low", "medium", "high"]
    evidence: list[str]


class StepOut(BaseModel):
    name: str
    reason: str


class ExplanationOut(BaseModel):
    label: str  # says that this comes from AI, or that it is only an example
    summary: str
    causes: list[CauseOut]
    steps: list[StepOut]
    questions: list[str]


class AlertOut(BaseModel):
    id: int
    pond_id: int
    pond_name: str
    title: str
    detail: str
    level: Literal["warning", "critical"]
    source: str
    opened_at: datetime
    resolved_at: datetime | None
    acknowledged_by: str | None
    explanation: ExplanationOut | None
