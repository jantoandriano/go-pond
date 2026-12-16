"""The Telegram bot. It only talks to people who linked with a one-time code.

  python -m app.telegram        run the bot (long polling, so no public address is needed)
  python -m app.telegram link   print a one-time code that links one person

The alert rules run in another process and do not depend on this one.
"""

import hashlib
import http.client
import json
import re
import secrets
import sys
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app import devices, wording
from app.config import settings
from app.db import engine
from app.models import METRICS, Alert, Reading, TelegramChat, TelegramCode, TelegramMessage

CODE_LIFETIME = timedelta(minutes=10)
SNOOZE = timedelta(hours=1)
POLL_SECONDS = 5  # also the longest a new alert waits before it is sent

Action = tuple[str, dict]  # a Telegram method and its parameters


class TelegramError(Exception):
    def __init__(self, code: int, description: str, retry_after: int = 0):
        super().__init__(f"{code} {description}")
        self.code = code
        self.retry_after = retry_after


def call(method: str, payload: dict | None = None):
    """Calls the Bot API. Errors never contain the address, because it includes the token."""
    request = urllib.request.Request(
        f"https://api.telegram.org/bot{settings.telegram_bot_token}/{method}",
        data=json.dumps(payload or {}).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=POLL_SECONDS + 15) as response:
            return json.load(response)["result"]
    except urllib.error.HTTPError as error:
        try:
            body = json.load(error)
        except ValueError:
            body = {}
        retry_after = body.get("parameters", {}).get("retry_after", 0)
        raise TelegramError(error.code, body.get("description", ""), retry_after) from None
    except (OSError, http.client.HTTPException, ValueError) as error:
        raise TelegramError(0, type(error).__name__) from None


def hash_code(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


def create_code(db: Session, now: datetime) -> str:
    db.execute(delete(TelegramCode).where(TelegramCode.expires_at <= now))
    code = secrets.token_urlsafe(16)
    db.add(TelegramCode(code_hash=hash_code(code), expires_at=now + CODE_LIFETIME))
    return code


def use_code(db: Session, code: str, now: datetime) -> bool:
    """Deletes the code, so it works only once."""
    used = db.execute(
        delete(TelegramCode)
        .where(TelegramCode.code_hash == hash_code(code), TelegramCode.expires_at > now)
        .returning(TelegramCode.code_hash)
    )
    return used.first() is not None


def say(chat_id: int, text: str) -> Action:
    return "sendMessage", {"chat_id": chat_id, "text": text}


def handle_message(db: Session, message: dict, now: datetime) -> list[Action]:
    if message["chat"]["type"] != "private":
        return []
    chat_id = message["chat"]["id"]
    if db.get(TelegramChat, chat_id):
        return [say(chat_id, "You are linked. Alerts for all ponds arrive here.")]
    code = message.get("text", "").removeprefix("/start").strip()
    if not use_code(db, code, now):
        return []  # unknown people get no answer

    sender = message["from"]
    name = " ".join(filter(None, [sender["first_name"], sender.get("last_name")]))
    db.add(TelegramChat(id=chat_id, name=name[:80]))
    still_open = db.scalars(select(Alert).where(Alert.resolved_at.is_(None)).order_by(Alert.id))
    lines = [f"- {a.pond.name}: {wording.title(a)}" for a in still_open]
    text = "Linked. Alerts for all ponds will arrive here.\n\nOpen alerts now:\n"
    return [say(chat_id, text + ("\n".join(lines) or "none"))]


def buttons(message: TelegramMessage) -> dict:
    if message.action_id:
        row, row_id = [("Approve", "approve"), ("Refuse", "refuse")], message.action_id
        if message.action.device.kind == "aerator":
            row.append(("Already on", "by_hand"))
    else:
        row = [("Acknowledge", "ack"), ("Snooze 1h", "snooze"), ("Show 24h", "day")]
        row_id = message.alert_id
    return {
        "inline_keyboard": [
            [{"text": label, "callback_data": f"{name}:{row_id}"} for label, name in row]
        ]
    }


def day_summary(db: Session, alert: Alert, now: datetime) -> str:
    """Lowest, average and highest values. Only the alert's own source, never a mix."""
    columns = [getattr(Reading, name) for name in METRICS]
    row = db.execute(
        select(*(f(c) for c in columns for f in (func.min, func.avg, func.max))).where(
            Reading.pond_id == alert.pond_id,
            Reading.source == alert.source,
            Reading.recorded_at > now - timedelta(hours=24),
            Reading.recorded_at <= now,
        )
    ).one()
    lines = [
        f"{alert.pond.name}, last 24 hours. {wording.SOURCE_NAMES[alert.source]}.",
        "Lowest / average / highest",
    ]
    for i, name in enumerate(METRICS):
        label, unit = wording.METRIC_NAMES[name]
        low, average, high = row[i * 3 : i * 3 + 3]
        if average is None:
            lines.append(f"{label}: no data")
        else:
            lines.append(f"{label}: {low:.2f} / {average:.2f} / {high:.2f} {unit}".rstrip())
    return "\n".join(lines)


def handle_button(db: Session, query: dict, now: datetime) -> list[Action]:
    # Use the person who pressed, not the message: in a private chat both have the same id.
    chat = db.get(TelegramChat, query["from"]["id"])
    match = re.fullmatch(
        r"(ack|snooze|day|approve|refuse|by_hand):(\d{1,9})", query.get("data", "")
    )
    if chat is None or match is None:
        return []

    # Telegram shows a spinner on the button until it gets this answer.
    def answer(text: str) -> Action:
        return "answerCallbackQuery", {"callback_query_id": query["id"], "text": text}

    if match[1] in ("approve", "refuse", "by_hand"):
        text = devices.decide(db, int(match[2]), match[1], chat.name, now)
        # Also as a message, because the short answer disappears after a moment.
        return [answer(text), say(chat.id, text)]

    alert = db.get(Alert, int(match[2]))
    if alert is None:
        return []
    if match[1] == "ack":
        if alert.acknowledged_at is None:
            alert.acknowledged_at, alert.acknowledged_by = now, chat.name
            return [answer("Acknowledged. The dashboard shows that you saw it.")]
        return [answer(f"Already acknowledged by {alert.acknowledged_by}.")]
    if match[1] == "snooze":
        alert.snoozed_until = now + SNOOZE
        return [answer("Snoozed for 1 hour for everyone. Critical alerts still arrive.")]
    return [answer(""), say(chat.id, day_summary(db, alert, now))]


def handle_update(db: Session, update: dict, now: datetime) -> list[Action]:
    """Changes the database and returns what to send. The caller commits, then sends."""
    if message := update.get("message"):
        return handle_message(db, message, now)
    if query := update.get("callback_query"):
        return handle_button(db, query, now)
    return []


def process(update: dict) -> None:
    """One bad update must not stop the bot, so every error is reported and skipped."""
    try:
        with Session(engine) as db, db.begin():
            actions = handle_update(db, update, datetime.now(UTC))
        for method, payload in actions:
            call(method, payload)
    except Exception as error:
        print(f"Skipped an update: {type(error).__name__}", flush=True)


def send_queued(now: datetime) -> None:
    """Sends saved messages, oldest first. If Telegram is down, they wait for the next try."""
    with Session(engine) as db:
        while message := db.scalar(
            select(TelegramMessage)
            .where(TelegramMessage.sent_at.is_(None))
            .order_by(TelegramMessage.id)
            .limit(1)
        ):
            text = message.text
            late = round((now - message.created_at).total_seconds() / 60)
            if late >= 5:
                text = f"Sent late: this is from {late} minutes ago.\n{text}"
            payload = {"chat_id": message.chat_id, "text": text}
            if message.buttons:
                payload["reply_markup"] = buttons(message)
            try:
                call("sendMessage", payload)
                message.sent_at = now
            except TelegramError as error:
                if error.code == 403:  # the person blocked the bot, which also unlinks them
                    db.execute(delete(TelegramChat).where(TelegramChat.id == message.chat_id))
                elif error.code == 400:  # can never be sent, so do not block the others
                    print(f"Dropped message {message.id}: {error}", flush=True)
                    db.delete(message)
                else:
                    raise
            db.commit()


def run() -> None:
    print("Telegram bot started", flush=True)
    offset = 0
    while True:
        try:
            send_queued(datetime.now(UTC))
            updates = call(
                "getUpdates",
                {
                    "offset": offset,
                    "timeout": POLL_SECONDS,
                    "allowed_updates": ["message", "callback_query"],
                },
            )
            for update in updates:
                offset = update["update_id"] + 1
                process(update)
        except TelegramError as error:
            print(f"Telegram not available, retrying: {error}", flush=True)
            time.sleep(max(error.retry_after, 10))
        except SQLAlchemyError as error:
            print(f"Database not available, retrying: {type(error).__name__}", flush=True)
            time.sleep(10)


def print_link() -> None:
    try:
        username = call("getMe")["username"]
    except TelegramError as error:
        raise SystemExit(f"Telegram did not accept the request: {error}") from None
    with Session(engine) as db, db.begin():
        code = create_code(db, datetime.now(UTC))
    print(
        f"Open this on your phone within 10 minutes and press Start:\n\n"
        f"  https://t.me/{username}?start={code}\n\n"
        f"Or send this message to @{username}:\n\n  /start {code}\n\n"
        "It links one person, once. Do not share it."
    )


def main() -> None:
    linking = sys.argv[1:] == ["link"]
    if not re.fullmatch(r"\d+:[\w-]+", settings.telegram_bot_token):
        problem = "TELEGRAM_BOT_TOKEN is missing or wrong in .env."
        if linking:
            raise SystemExit(problem)
        print(f"{problem} Alerts still appear on the dashboard.", flush=True)
        while True:  # stay up, so Docker Compose does not report a failure
            time.sleep(3600)
    if linking:
        print_link()
    else:
        run()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
