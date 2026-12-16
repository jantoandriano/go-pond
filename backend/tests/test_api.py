from datetime import UTC, datetime, timedelta

from alembic import command
from alembic.config import Config
from sqlalchemy.orm import Session

from app.db import engine
from app.models import Alert


def reading(**overrides):
    return {
        "pond_id": 1,
        "recorded_at": datetime.now(UTC).isoformat(),
        "source": "synthetic",
        "temperature_c": 29.5,
        **overrides,
    }


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_reading_shows_as_latest_and_missing_values_stay_null(client):
    assert client.post("/readings", json=reading()).status_code == 201
    pond = client.get("/ponds").json()[0]
    assert pond["latest"]["temperature_c"] == 29.5
    assert pond["latest"]["ph"] is None


def test_late_arriving_old_reading_is_not_latest(client):
    old = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
    client.post("/readings", json=reading(temperature_c=30))
    client.post("/readings", json=reading(temperature_c=20, recorded_at=old))
    assert client.get("/ponds").json()[0]["latest"]["temperature_c"] == 30


def test_wrong_device_key_is_rejected(client):
    for key in ("", "wrong"):
        res = client.post("/readings", json=reading(), headers={"X-Device-Key": key})
        assert res.status_code == 401


def test_bad_readings_are_rejected(client):
    assert client.post("/readings", json=reading(ph=15)).status_code == 422
    naive = reading(recorded_at="2026-01-01T00:00:00")
    assert client.post("/readings", json=naive).status_code == 422
    assert client.post("/readings", json=reading(temprature=1)).status_code == 422
    assert client.post("/readings", json=reading(pond_id=999)).status_code == 404


def test_history_window_order_and_limit(client):
    now = datetime.now(UTC)
    for hours_ago in (30, 3, 1, 2):
        at = (now - timedelta(hours=hours_ago)).isoformat()
        client.post("/readings", json=reading(recorded_at=at, temperature_c=hours_ago))
    temps = [r["temperature_c"] for r in client.get("/ponds/1/readings").json()]
    assert temps == [3, 2, 1]
    newest = client.get("/ponds/1/readings?limit=2").json()
    assert [r["temperature_c"] for r in newest] == [2, 1]


def test_models_match_migrations():
    command.check(Config("alembic.ini"))


def test_replay_needs_its_original_time_and_only_replay_has_one(client):
    original = "2021-07-21T14:03:00"
    pond_id = next(p["id"] for p in client.get("/ponds").json() if p["name"] == "Pond 4")
    replay = reading(pond_id=pond_id, source="replay", original_recorded_at=original)
    assert client.post("/readings", json=replay).status_code == 201
    pond = client.get("/ponds").json()[3]
    assert pond["species"] == "catfish"
    assert pond["latest"]["original_recorded_at"] == original

    assert client.post("/readings", json=reading(source="replay")).status_code == 422
    fake = reading(source="synthetic", original_recorded_at=original)
    assert client.post("/readings", json=fake).status_code == 422


def test_alerts_lists_open_first_and_leaves_out_old_ones(client):
    now = datetime.now(UTC)
    common = {"pond_id": 1, "source": "synthetic", "level": "warning", "level_since": now}
    oxygen = {"metric": "dissolved_oxygen_mg_l", "kind": "low", "value": 2.0, "limit": 2.5}
    with Session(engine) as db, db.begin():
        db.add_all(
            [
                Alert(**common, **oxygen, opened_at=now - timedelta(days=9)),
                Alert(
                    **common,
                    metric="ph",
                    kind="missing",
                    opened_at=now - timedelta(hours=2),
                    resolved_at=now - timedelta(hours=1),
                ),
                Alert(
                    **common,
                    metric="all",
                    kind="silent",
                    opened_at=now - timedelta(days=9),
                    resolved_at=now - timedelta(days=8),
                ),
            ]
        )
    alerts = client.get("/alerts").json()
    assert [a["title"] for a in alerts] == ["Oxygen is too low", "pH sensor sends no values"]
    assert alerts[0]["pond_name"] == "Pond 1"
    assert alerts[0]["detail"] == "2.00 mg/L when detected (10-minute median). Limit: 2.50 mg/L."
