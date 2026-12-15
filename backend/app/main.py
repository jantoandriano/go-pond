import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_session
from app.models import Pond, Reading
from app.schemas import PondOut, ReadingIn, ReadingOut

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
