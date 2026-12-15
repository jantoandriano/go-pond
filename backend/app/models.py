from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class Pond(Base):
    __tablename__ = "ponds"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80), unique=True)
    species: Mapped[str] = mapped_column(String(40))


class Reading(Base):
    __tablename__ = "readings"
    __table_args__ = (Index("ix_readings_pond_time", "pond_id", "recorded_at"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    pond_id: Mapped[int] = mapped_column(ForeignKey("ponds.id"))
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    source: Mapped[str] = mapped_column(String(20))
    # Replay only: when the pond was really measured, on the dataset's own clock.
    original_recorded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=False))
    # A missing value means the sensor sent nothing. Never fill it with 0.
    temperature_c: Mapped[float | None]
    ph: Mapped[float | None]
    dissolved_oxygen_mg_l: Mapped[float | None]
    ammonia_mg_l: Mapped[float | None]
    turbidity_ntu: Mapped[float | None]
