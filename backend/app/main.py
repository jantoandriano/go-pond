import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from sqlalchemy import func, or_, select, text
from sqlalchemy.orm import Session, joinedload, selectinload

from app import devices, wording
from app.config import settings
from app.db import get_session
from app.models import METRICS, Alert, AlertExplanation, Device, DeviceAction, Pond, Reading
from app.schemas import (
    ActionOut,
    AlertOut,
    CauseOut,
    DeviceOut,
    ExplanationOut,
    HistoryOut,
    HistoryPoint,
    HistorySeries,
    LogEntryOut,
    PondOut,
    Range,
    ReadingIn,
    ReadingOut,
    StepOut,
    WorkOut,
)

app = FastAPI(title="go-pond")
Db = Annotated[Session, Depends(get_session)]


def require_device_key(x_device_key: Annotated[str, Header()] = "") -> None:
    if not secrets.compare_digest(x_device_key.encode(), settings.device_key.encode()):
        raise HTTPException(401, "Invalid device key")


@app.get("/health")
def health(db: Db) -> dict[str, str]:
    db.execute(text("select 1"))
    return {"status": "ok"}


@app.post("/readings", status_code=201, dependencies=[Depends(require_device_key)])
def create_reading(body: ReadingIn, db: Db) -> ReadingOut:
    if db.get(Pond, body.pond_id) is None:
        raise HTTPException(404, "Pond not found")
    reading = Reading(**body.model_dump())
    db.add(reading)
    db.commit()
    return ReadingOut.model_validate(reading)


@app.post("/ponds/{pond_id}/device-work", dependencies=[Depends(require_device_key)])
def device_work(pond_id: int, db: Db) -> WorkOut:
    """Devices call this every few seconds. It also shows that they are still there."""
    if db.get(Pond, pond_id) is None:
        raise HTTPException(404, "Pond not found")
    work = devices.take_work(db, pond_id, datetime.now(UTC))
    db.commit()
    return WorkOut(**work)


@app.post("/device-actions/{action_id}/done", dependencies=[Depends(require_device_key)])
def action_done(action_id: int, db: Db) -> dict[str, str]:
    """The feeder confirms a meal. Confirming twice is harmless."""
    action = db.get(DeviceAction, action_id, with_for_update=True)
    if action is None:
        raise HTTPException(404, "Action not found")
    devices.report_done(db, action, datetime.now(UTC))
    db.commit()
    return {"status": action.status}


@app.get("/ponds")
def list_ponds(db: Db) -> list[PondOut]:
    result = []
    for pond in db.scalars(select(Pond).order_by(Pond.id)):
        latest = db.scalar(
            select(Reading)
            .where(Reading.pond_id == pond.id)
            .order_by(Reading.recorded_at.desc(), Reading.id.desc())
            .limit(1)
        )
        result.append(
            PondOut(
                id=pond.id,
                name=pond.name,
                species=pond.species,
                latest=ReadingOut.model_validate(latest) if latest else None,
            )
        )
    return result


@app.get("/ponds/{pond_id}/readings")
def list_readings(
    pond_id: int,
    db: Db,
    hours: Annotated[int, Query(ge=1, le=168)] = 24,
    limit: Annotated[int, Query(ge=1, le=5000)] = 1000,
) -> list[ReadingOut]:
    """Newest readings in the window, returned oldest first."""
    if db.get(Pond, pond_id) is None:
        raise HTTPException(404, "Pond not found")
    rows = db.scalars(
        select(Reading)
        .where(
            Reading.pond_id == pond_id,
            Reading.recorded_at >= datetime.now(UTC) - timedelta(hours=hours),
        )
        .order_by(Reading.recorded_at.desc(), Reading.id.desc())
        .limit(limit)
    ).all()
    return [ReadingOut.model_validate(r) for r in reversed(rows)]


@app.get("/ponds/{pond_id}/history")
def pond_history(
    pond_id: int,
    db: Db,
    hours: Annotated[int, Query(ge=1, le=168)] = 24,
) -> HistoryOut:
    """Readings summarised into time slots, for charts.

    Each source has its own series, so real and simulated readings are never averaged
    together. A slot with no readings is returned with null values, so a gap stays a gap.
    """
    if db.get(Pond, pond_id) is None:
        raise HTTPException(404, "Pond not found")

    slot = timedelta(minutes=5) if hours <= 24 else timedelta(hours=1)
    end = datetime.now(UTC)
    start = end - timedelta(hours=hours)
    epoch = datetime(2000, 1, 1, tzinfo=UTC)
    start -= (start - epoch) % slot  # begin on a whole slot

    slot_start = func.date_bin(slot, Reading.recorded_at, epoch)
    summaries = []
    for name in METRICS:
        column = getattr(Reading, name)
        summaries += [func.avg(column), func.min(column), func.max(column)]
    rows = db.execute(
        select(Reading.source, slot_start, *summaries)
        .where(
            Reading.pond_id == pond_id,
            Reading.recorded_at >= start,
            Reading.recorded_at <= end,
        )
        .group_by(Reading.source, slot_start)
        .order_by(Reading.source, slot_start)
    )

    series: dict[str, list[HistoryPoint]] = {}
    for source, at, *values in rows:
        points = series.setdefault(source, [])
        while points and points[-1].at + slot < at:
            points.append(HistoryPoint(at=points[-1].at + slot))
        point = HistoryPoint(at=at)
        for i, name in enumerate(METRICS):
            avg, low, high = values[i * 3 : i * 3 + 3]
            if avg is not None:
                setattr(point, name, Range(avg=avg, min=low, max=high))
        points.append(point)

    return HistoryOut(
        start=start,
        end=end,
        slot_seconds=int(slot.total_seconds()),
        series=[HistorySeries(source=s, points=p) for s, p in series.items()],
    )


def latest_explanation(explanations: list[AlertExplanation]) -> ExplanationOut | None:
    usable = [e for e in explanations if e.status == "ok"]
    if not usable:
        return None
    content = usable[-1].content
    return ExplanationOut(
        label=wording.ai_label(usable[-1].model),
        summary=content["summary"],
        causes=[
            CauseOut(
                name=c["name"],
                confidence=c["confidence"],
                evidence=[e["observation"] for e in c["evidence"]],
            )
            for c in content["causes"]
        ],
        steps=[
            StepOut(name=wording.STEP_NAMES[s["action"]], reason=s["reason"])
            for s in content["steps"]
        ],
        questions=content["questions"],
    )


@app.get("/alerts")
def list_alerts(db: Db) -> list[AlertOut]:
    """Every open alert, then those closed in the last 7 days. Newest first, at most 50."""
    week_ago = datetime.now(UTC) - timedelta(days=7)
    alerts = db.scalars(
        select(Alert)
        .options(joinedload(Alert.pond), selectinload(Alert.explanations))
        .where(or_(Alert.resolved_at.is_(None), Alert.resolved_at >= week_ago))
        .order_by(Alert.resolved_at.is_not(None), Alert.opened_at.desc(), Alert.id.desc())
        .limit(50)
    )
    return [
        AlertOut(
            id=a.id,
            pond_id=a.pond_id,
            pond_name=a.pond.name,
            title=wording.title(a),
            detail=wording.detail(a),
            level=a.level,
            source=a.source,
            opened_at=a.opened_at,
            resolved_at=a.resolved_at,
            acknowledged_by=a.acknowledged_by,
            explanation=latest_explanation(a.explanations),
        )
        for a in alerts
    ]


@app.get("/devices")
def list_devices(db: Db) -> list[DeviceOut]:
    active = {
        a.device_id: a
        for a in db.scalars(select(DeviceAction).where(DeviceAction.finished_at.is_(None)))
    }
    return [
        DeviceOut(
            pond_id=d.pond_id,
            kind=d.kind,
            last_seen_at=d.last_seen_at,
            active=ActionOut.model_validate(active[d.id]) if d.id in active else None,
            by_hand_at=devices.by_hand_at(db, d, datetime.now(UTC)),
        )
        for d in db.scalars(select(Device).order_by(Device.pond_id, Device.kind))
    ]


@app.get("/device-actions")
def list_actions(db: Db) -> list[LogEntryOut]:
    """What the devices did or were asked to do. The newest 30."""
    actions = db.scalars(
        select(DeviceAction)
        .options(joinedload(DeviceAction.device).joinedload(Device.pond))
        .order_by(DeviceAction.id.desc())
        .limit(30)
    )
    return [
        LogEntryOut(
            **ActionOut.model_validate(a).model_dump(),
            pond_id=a.device.pond_id,
            pond_name=a.device.pond.name,
            device=a.device.kind,
        )
        for a in actions
    ]
