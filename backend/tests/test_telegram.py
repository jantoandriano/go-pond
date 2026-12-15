import io
import urllib.error
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import telegram
from app.config import settings
from app.db import engine
from app.models import Alert, TelegramChat, TelegramCode

NOW = datetime(2026, 12, 15, 8, 0, tzinfo=UTC)
FARMER = 1001

pytestmark = pytest.mark.usefixtures("clean")


def message(text, chat_id=FARMER, kind="private"):
    chat = {"id": chat_id, "type": kind}
    sender = {"id": chat_id, "first_name": "Budi", "last_name": "S"}
    return {"update_id": 1, "message": {"chat": chat, "from": sender, "text": text}}


def handle(update, now=NOW):
    with Session(engine) as db, db.begin():
        return telegram.handle_update(db, update, now)


def new_code(now=NOW):
    with Session(engine) as db, db.begin():
        return telegram.create_code(db, now)


def linked():
    with Session(engine) as db:
        return [(c.id, c.name) for c in db.scalars(select(TelegramChat))]


def link(chat_id=FARMER):
    handle(message(f"/start {new_code()}", chat_id))


def open_alert(**changes):
    values = {
        "pond_id": 2,
        "metric": "dissolved_oxygen_mg_l",
        "kind": "low",
        "level": "warning",
        "source": "synthetic",
        "value": 2.0,
        "limit": 2.5,
        "opened_at": NOW,
        **changes,
    }
    with Session(engine, expire_on_commit=False) as db, db.begin():
        alert = Alert(**values)
        db.add(alert)
    return alert.id


def test_code_links_one_person_once():
    open_alert()
    code = new_code()
    [(method, reply)] = handle(message(f"/start {code}"))
    assert (method, reply["chat_id"]) == ("sendMessage", FARMER)
    assert "Pond 2: Oxygen is too low" in reply["text"]
    assert linked() == [(FARMER, "Budi S")]
    assert handle(message(f"/start {code}", chat_id=2002)) == []
    assert linked() == [(FARMER, "Budi S")]


def test_code_expires_after_ten_minutes():
    code = new_code()
    assert handle(message(code), NOW + timedelta(minutes=10)) == []
    assert linked() == []


def test_strangers_and_groups_are_ignored():
    code = new_code()
    assert handle(message("/start wrong")) == []
    assert handle(message("/start")) == []
    assert handle(message(f"/start {code}", kind="group")) == []
    assert linked() == []


def test_only_the_hash_of_a_code_is_stored():
    code = new_code()
    with Session(engine) as db:
        assert code not in db.scalars(select(TelegramCode.code_hash)).one()


def test_errors_never_contain_the_token(monkeypatch):
    monkeypatch.setattr(settings, "telegram_bot_token", "123:SECRET")

    def fail(request, timeout):
        body = io.BytesIO(b'{"description": "Too Many Requests", "parameters": {"retry_after": 7}}')
        raise urllib.error.HTTPError(request.full_url, 429, "x", {}, body)

    monkeypatch.setattr("urllib.request.urlopen", fail)
    with pytest.raises(telegram.TelegramError) as caught:
        telegram.call("getMe")
    assert "SECRET" not in str(caught.value)
    assert (caught.value.code, caught.value.retry_after) == (429, 7)
    assert caught.value.__suppress_context__
