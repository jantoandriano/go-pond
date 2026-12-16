import io
import urllib.error
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from app import devices, telegram
from app.config import settings
from app.db import engine
from app.models import (
    Alert,
    DeviceAction,
    Reading,
    TelegramChat,
    TelegramCode,
    TelegramMessage,
)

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
        "level_since": NOW,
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


def press(data, chat_id=FARMER, now=NOW):
    query = {"id": "q1", "from": {"id": chat_id, "first_name": "Budi"}, "data": data}
    return handle({"update_id": 1, "callback_query": query}, now)


def get_alert(alert_id):
    with Session(engine) as db:
        return db.get_one(Alert, alert_id)


def test_alert_message_has_three_buttons_that_fit_telegrams_limit(sent):
    link()
    alert_id = open_alert()
    queue(alert_id)
    telegram.send_queued(NOW)
    [row] = sent[0][1]["reply_markup"]["inline_keyboard"]
    assert [b["text"] for b in row] == ["Acknowledge", "Snooze 1h", "Show 24h"]
    assert all(len(b["callback_data"]) <= 64 for b in row)


def test_acknowledge_records_the_first_person():
    link()
    link(2002)
    alert_id = open_alert()
    [(method, _)] = press(f"ack:{alert_id}")
    assert method == "answerCallbackQuery"
    press(f"ack:{alert_id}", chat_id=2002, now=NOW + timedelta(minutes=1))
    alert = get_alert(alert_id)
    assert (alert.acknowledged_by, alert.acknowledged_at) == ("Budi S", NOW)
    assert alert.resolved_at is None  # seeing a problem does not fix it


def test_snooze_lasts_one_hour():
    link()
    alert_id = open_alert()
    press(f"snooze:{alert_id}")
    assert get_alert(alert_id).snoozed_until == NOW + timedelta(hours=1)


def test_show_24h_uses_only_the_alerts_own_source_and_last_day():
    link()
    alert_id = open_alert()
    rows = [(1, "synthetic", 2.0), (2, "synthetic", 4.0), (3, "device", 0.0), (30, "synthetic", 0)]
    with Session(engine) as db, db.begin():
        db.execute(
            insert(Reading),
            [
                {
                    "pond_id": 2,
                    "source": source,
                    "recorded_at": NOW - timedelta(hours=hours),
                    "dissolved_oxygen_mg_l": oxygen,
                }
                for hours, source, oxygen in rows
            ],
        )
    _, (_, reply) = press(f"day:{alert_id}")
    assert "Pond 2, last 24 hours. Simulated data." in reply["text"]
    assert "Oxygen: 2.00 / 3.00 / 4.00 mg/L" in reply["text"]
    assert "pH: no data" in reply["text"]


def test_buttons_do_nothing_for_strangers_and_bad_data():
    link()
    alert_id = open_alert()
    assert press(f"ack:{alert_id}", chat_id=666) == []
    for data in ("ack:999", "ack:", "delete:1", f"ack:{alert_id}; x", ""):
        assert press(data) == []
    assert get_alert(alert_id).acknowledged_at is None


@pytest.fixture
def request_id():
    """An open request to start the aerator in Pond 2, sent to two linked people."""
    link()
    link(2002)
    open_alert()
    devices.manage_all(NOW)
    with Session(engine) as db:
        return db.scalars(select(DeviceAction.id)).one()


def get_action(action_id):
    with Session(engine) as db:
        return db.get_one(DeviceAction, action_id)


def test_request_has_three_buttons(sent, request_id):
    telegram.send_queued(NOW)
    [row] = sent[0][1]["reply_markup"]["inline_keyboard"]
    assert [(b["text"], b["callback_data"]) for b in row] == [
        ("Approve", f"approve:{request_id}"),
        ("Refuse", f"refuse:{request_id}"),
        ("Already on", f"by_hand:{request_id}"),
    ]


def test_first_answer_counts(request_id):
    [(_, popup), (method, reply)] = press(f"approve:{request_id}")
    assert method == "sendMessage"
    assert popup["text"] == reply["text"] == "Approved. The aerator starts within a few seconds."
    _, (_, late) = press(f"refuse:{request_id}", chat_id=2002)
    assert late["text"] == "Too late: this request is already approved by Budi S."
    action = get_action(request_id)
    assert (action.status, action.decided_by, action.decided_at) == ("approved", "Budi S", NOW)


def test_refused_request_starts_nothing(request_id):
    press(f"refuse:{request_id}")
    assert get_action(request_id).status == "refused"
    with Session(engine) as db, db.begin():
        assert devices.take_work(db, 2, NOW)["aerator_until"] is None


def test_approval_after_15_minutes_is_too_late(request_id):
    _, (_, reply) = press(f"approve:{request_id}", now=NOW + timedelta(minutes=15))
    assert "expired" in reply["text"]
    assert get_action(request_id).status == "expired"


def test_stranger_cannot_approve(request_id):
    assert press(f"approve:{request_id}", chat_id=666) == []
    assert get_action(request_id).status == "asked"
    _, (_, reply) = press("approve:999999")
    assert reply["text"] == "This request does not exist."


def test_already_on_is_noted(request_id):
    _, (_, reply) = press(f"by_hand:{request_id}")
    assert reply["text"].startswith("Noted: you switched the aerator on by hand.")
    _, (_, late) = press(f"approve:{request_id}", chat_id=2002)
    assert late["text"] == "Too late: this request is already answered with 'Already on' by Budi S."
