import subprocess
import sys
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from app import ai, explain
from app.config import settings
from app.db import engine
from app.main import app
from app.models import Alert, AlertExplanation, Reading, TelegramChat, TelegramMessage

NOW = datetime(2026, 12, 15, 8, 0, tzinfo=UTC)
OXYGEN = "dissolved_oxygen_mg_l"

pytestmark = pytest.mark.usefixtures("clean")


@pytest.fixture(autouse=True)
def no_key(monkeypatch):
    monkeypatch.setattr(settings, "anthropic_api_key", "")
    monkeypatch.setattr(settings, "gemini_api_key", "")


@pytest.fixture
def linked():
    with Session(engine) as db, db.begin():
        db.add(TelegramChat(id=1001, name="Budi"))


def add_alert(**changes):
    since = changes.pop("since", NOW - timedelta(minutes=1))
    values = {
        "pond_id": 2,
        "metric": OXYGEN,
        "kind": "low",
        "level": "warning",
        "source": "synthetic",
        "value": 2.0,
        "limit": 2.5,
        "opened_at": since,
        "level_since": since,
        **changes,
    }
    with Session(engine) as db, db.begin():
        rows = [
            {"pond_id": 2, "source": "synthetic", "recorded_at": NOW - timedelta(minutes=m)}
            | {OXYGEN: 2.0}
            for m in range(1, 60)
        ]
        db.execute(insert(Reading), rows)
        alert = Alert(**values)
        db.add(alert)
        db.flush()
        return alert.id


def saved():
    with Session(engine) as db:
        rows = db.scalars(select(AlertExplanation).order_by(AlertExplanation.id))
        return [(r.level, r.status, r.attempts) for r in rows]


def messages():
    with Session(engine) as db:
        return db.scalars(select(TelegramMessage.text)).all()


def change(alert_id, **values):
    with Session(engine) as db, db.begin():
        for name, value in values.items():
            setattr(db.get_one(Alert, alert_id), name, value)


def failing(error):
    def ask(facts):
        raise error

    return ask


def test_each_level_is_explained_once(linked):
    alert_id = add_alert()
    assert explain.explain_next(NOW)
    assert not explain.explain_next(NOW)
    change(alert_id, level="critical", level_since=NOW)
    assert explain.explain_next(NOW)
    assert not explain.explain_next(NOW)
    assert saved() == [("warning", "ok", 1), ("critical", "ok", 1)]
    assert len(messages()) == 2
    assert "Example text, not from AI. No API key is set." in messages()[0]


def test_rejected_answer_is_saved_with_its_reason_but_not_sent(linked, monkeypatch):
    add_alert()
    answer = ai.example({"alert": {"problem": "x"}})
    answer.explanation.summary = "Add 5 kg of lime."
    monkeypatch.setattr(ai, "ask", lambda facts: answer)
    explain.explain_next(NOW)
    assert saved() == [("warning", "rejected", 1)]
    assert messages() == []
    assert not explain.explain_next(NOW + timedelta(minutes=5))


def test_outage_is_retried_with_longer_and_longer_waits(linked, monkeypatch):
    add_alert()
    monkeypatch.setattr(ai, "ask", failing(ai.AiError("APIConnectionError", True)))
    tried = [m for m in range(0, 120) if explain.explain_next(NOW + timedelta(minutes=m))]
    assert tried == [0, 1, 4, 14, 44]
    assert saved() == [("warning", "failed", 5)]


def test_explanation_arrives_after_an_outage(linked, monkeypatch):
    add_alert()
    with monkeypatch.context() as outage:
        outage.setattr(ai, "ask", failing(ai.AiError("Error 503", True)))
        explain.explain_next(NOW)
    assert explain.explain_next(NOW + timedelta(minutes=1))
    assert saved() == [("warning", "ok", 2)]
    assert len(messages()) == 1


def test_wrong_key_is_not_retried(monkeypatch):
    add_alert()
    monkeypatch.setattr(ai, "ask", failing(ai.AiError("key", False)))
    explain.explain_next(NOW)
    assert saved() == [("warning", "failed", 1)]


def test_unexpected_error_is_saved_and_does_not_stop_the_service(linked, monkeypatch):
    add_alert()
    monkeypatch.setattr(ai, "ask", failing(RuntimeError("a bug")))
    assert explain.explain_next(NOW)
    assert saved() == [("warning", "failed", 1)]
    assert messages() == []


def test_old_and_finished_alerts_are_skipped():
    add_alert(since=NOW - timedelta(hours=2))
    add_alert(metric="ph", resolved_at=NOW)
    assert not explain.explain_next(NOW)


def test_old_alert_that_just_became_critical_is_explained():
    add_alert(since=NOW - timedelta(hours=5), level="critical", level_since=NOW)
    assert explain.explain_next(NOW)


def test_alert_that_ends_while_ai_is_thinking_sends_nothing(linked, monkeypatch):
    alert_id = add_alert()

    def ask(facts):
        change(alert_id, resolved_at=NOW)
        return ai.example(facts)

    monkeypatch.setattr(ai, "ask", ask)
    explain.explain_next(NOW)
    assert messages() == []


def test_snoozed_warning_gets_no_message(linked):
    add_alert(snoozed_until=NOW + timedelta(hours=1))
    explain.explain_next(NOW)
    assert saved() == [("warning", "ok", 1)]
    assert messages() == []


def test_daily_limit_stops_new_requests(monkeypatch):
    monkeypatch.setattr(explain, "MAX_PER_DAY", 1)
    add_alert()
    add_alert(metric="temperature_c")
    assert explain.explain_next(NOW)
    assert not explain.explain_next(NOW)
    assert explain.explain_next(NOW + timedelta(days=1)) is False  # by then the alert is old


def test_api_shows_only_usable_explanations(monkeypatch):
    client = TestClient(app)
    alert_id = add_alert()
    assert client.get("/alerts").json()[0]["explanation"] is None
    explain.explain_next(NOW)
    shown = client.get("/alerts").json()[0]["explanation"]
    assert shown["label"] == "Example text, not from AI. No API key is set."
    assert shown["steps"][0]["name"] == "Check the fish"

    # A failed newer one must not hide the older one.
    change(alert_id, level="critical", level_since=NOW)
    monkeypatch.setattr(ai, "ask", failing(ai.AiError("key", False)))
    explain.explain_next(NOW)
    assert client.get("/alerts").json()[0]["explanation"] == shown


@pytest.mark.parametrize("module", ["app.alerts", "app.telegram", "app.main"])
def test_alerts_telegram_and_api_work_without_the_ai_packages(module):
    hide = "sys.modules['anthropic'] = sys.modules['google.genai'] = None"
    code = f"import sys; {hide}; import {module}"
    subprocess.run([sys.executable, "-c", code], check=True, capture_output=True)
