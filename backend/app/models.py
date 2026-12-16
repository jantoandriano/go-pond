from datetime import datetime

from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base

METRICS = ("temperature_c", "ph", "dissolved_oxygen_mg_l", "ammonia_mg_l", "turbidity_ntu")


class Pond(Base):
    __tablename__ = "ponds"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80), unique=True)
    species: Mapped[str] = mapped_column(String(40))
    # Only for ponds with a feeder. Made up for the simulated ponds.
    fish_count: Mapped[int | None]
    average_weight_g: Mapped[float | None]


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
    ammonia_mg_l: Mapped[float | None]  # un-ionized ammonia (NH3), not total ammonia
    turbidity_ntu: Mapped[float | None]


class Alert(Base):
    """One incident. It stays open until the value is back within its limit for a while."""

    __tablename__ = "alerts"
    __table_args__ = (
        # At most one open alert per problem.
        Index(
            "ix_alerts_one_open",
            "pond_id",
            "metric",
            "kind",
            unique=True,
            postgresql_where=text("resolved_at is null"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    pond_id: Mapped[int] = mapped_column(ForeignKey("ponds.id"))
    metric: Mapped[str] = mapped_column(String(40))  # a reading column, or "all" when silent
    kind: Mapped[str] = mapped_column(String(10))  # low, high, missing or silent
    level: Mapped[str] = mapped_column(String(10))  # the worst level reached
    level_since: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    source: Mapped[str] = mapped_column(String(20))  # source of the readings behind it
    value: Mapped[float | None]
    limit: Mapped[float | None]
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ok_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    acknowledged_by: Mapped[str | None] = mapped_column(String(80))
    snoozed_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    pond: Mapped[Pond] = relationship()
    explanations: Mapped[list["AlertExplanation"]] = relationship(order_by="AlertExplanation.id")


class AlertExplanation(Base):
    """The AI explanation of one alert at one level. Failures are kept too, with the reason."""

    __tablename__ = "alert_explanations"
    __table_args__ = (UniqueConstraint("alert_id", "level"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    alert_id: Mapped[int] = mapped_column(ForeignKey("alerts.id"))
    level: Mapped[str] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(10))  # ok, rejected, failed or retry
    reason: Mapped[str | None] = mapped_column(String(200))  # why there is no explanation
    attempts: Mapped[int]
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    model: Mapped[str | None] = mapped_column(String(60))  # "example" without an API key
    content: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    input_tokens: Mapped[int]
    output_tokens: Mapped[int]


class Device(Base):
    """An aerator or feeder. It asks for work itself, so it needs no public address."""

    __tablename__ = "devices"
    __table_args__ = (UniqueConstraint("pond_id", "kind"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    pond_id: Mapped[int] = mapped_column(ForeignKey("ponds.id"))
    kind: Mapped[str] = mapped_column(String(10))  # aerator or feeder
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    pond: Mapped[Pond] = relationship()


class DeviceAction(Base):
    """One thing a device was asked to do: who decided, when, and what happened.

    asked -> refused, expired, blocked, by_hand or approved -> running -> done or failed
    """

    __tablename__ = "device_actions"
    __table_args__ = (
        # A device has at most one action that is not finished.
        Index(
            "ix_device_actions_one_active",
            "device_id",
            unique=True,
            postgresql_where=text("finished_at is null"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    device_id: Mapped[int] = mapped_column(ForeignKey("devices.id"))
    alert_id: Mapped[int | None] = mapped_column(ForeignKey("alerts.id"))
    trigger: Mapped[str] = mapped_column(String(10))  # alert, emergency or schedule
    status: Mapped[str] = mapped_column(String(10))
    reason: Mapped[str | None] = mapped_column(String(200))  # why it was blocked or failed
    grams: Mapped[int | None]  # feeder only
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decided_by: Mapped[str | None] = mapped_column(String(80))  # a person, or the emergency rule
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # aerator only
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    device: Mapped[Device] = relationship()


class TelegramChat(Base):
    """A person who linked Telegram with a one-time code. Nobody else gets alerts."""

    __tablename__ = "telegram_chats"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    name: Mapped[str] = mapped_column(String(80))
    linked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class TelegramCode(Base):
    """A one-time linking code. Only its hash is stored, and it is deleted when used."""

    __tablename__ = "telegram_codes"

    code_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class TelegramMessage(Base):
    """Messages are saved with the alert and sent afterwards, so none are lost in an outage."""

    __tablename__ = "telegram_messages"
    __table_args__ = (
        Index("ix_telegram_messages_unsent", "id", postgresql_where=text("sent_at is null")),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    chat_id: Mapped[int] = mapped_column(ForeignKey("telegram_chats.id", ondelete="CASCADE"))
    alert_id: Mapped[int | None] = mapped_column(ForeignKey("alerts.id"))
    action_id: Mapped[int | None] = mapped_column(ForeignKey("device_actions.id"))
    text: Mapped[str]
    buttons: Mapped[bool]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    action: Mapped[DeviceAction | None] = relationship()
