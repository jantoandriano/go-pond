from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

# Wide physical limits that reject impossible values. These are NOT alert thresholds.


class ReadingIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pond_id: int
    recorded_at: AwareDatetime
    source: Literal["synthetic", "replay", "device"]
    temperature_c: float | None = Field(None, ge=-5, le=60)
    ph: float | None = Field(None, ge=0, le=14)
    dissolved_oxygen_mg_l: float | None = Field(None, ge=0, le=40)
    ammonia_mg_l: float | None = Field(None, ge=0, le=100)
    turbidity_ntu: float | None = Field(None, ge=0, le=5000)


class ReadingOut(ReadingIn):
    model_config = ConfigDict(from_attributes=True)

    id: int


class PondOut(BaseModel):
    id: int
    name: str
    species: str
    latest: ReadingOut | None
