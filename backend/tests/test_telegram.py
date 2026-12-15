import io
import urllib.error
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import telegram
from app.config import settings
from app.db import engine
from app.models import Alert, TelegramChat, TelegramCode, TelegramMessage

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


@pytest.fixture
def sent(monkeypatch):
    """A fake Telegram. Put an error in `sent.errors` to make the next calls fail."""

    class Sent(list):
        errors = []

    calls = Sent()
    calls.errors = []

    def fake(method, payload=None):
        if calls.errors:
            raise calls.errors.pop(0)
        calls.append((method, payload))

    monkeypatch.setattr(telegram, "call", fake)
    return calls


def queue(alert_id, chat_id=FARMER, text="Oxygen is too low"):
    with Session(engine) as db, db.begin():
        db.add(
            TelegramMessage(
                chat_id=chat_id, alert_id=alert_id, text=text, buttons=True, created_at=NOW
            )
        )


def test_queued_message_is_sent_once(sent):
    link()
    queue(open_alert())
    telegram.send_queued(NOW)
    telegram.send_queued(NOW)
    assert [p["text"] for _, p in sent] == ["Oxygen is too low"]


def test_message_waits_while_telegram_is_down_and_then_says_it_is_late(sent):
    link()
    queue(open_alert())
    sent.errors = [telegram.TelegramError(0, "URLError")]
    with pytest.raises(telegram.TelegramError):
        telegram.send_queued(NOW)
    telegram.send_queued(NOW + timedelta(minutes=30))
    [(_, payload)] = sent
    assert payload["text"].startswith("Sent late: this is from 30 minutes ago.")


def test_blocking_the_bot_unlinks_only_that_person(sent):
    link()
    link(2002)
    alert_id = open_alert()
    queue(alert_id)
    queue(alert_id, chat_id=2002)
    sent.errors = [telegram.TelegramError(403, "Forbidden: bot was blocked by the user")]
    telegram.send_queued(NOW)
    assert [chat_id for chat_id, _ in linked()] == [2002]
    assert [p["chat_id"] for _, p in sent] == [2002]


def test_message_that_can_never_be_sent_does_not_block_the_rest(sent):
    link()
    alert_id = open_alert()
    queue(alert_id, text="bad")
    queue(alert_id, text="good")
    sent.errors = [telegram.TelegramError(400, "Bad Request")]
    telegram.send_queued(NOW)
    assert [p["text"] for _, p in sent] == ["good"]
