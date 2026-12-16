"""Saves Telegram messages. The bot sends them, and retries when Telegram is not available."""

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import TelegramChat, TelegramMessage


def queue(
    db: Session,
    text: str,
    now: datetime,
    buttons: bool = False,
    alert_id: int | None = None,
    action_id: int | None = None,
) -> None:
    """One message per linked person, saved together with what it is about."""
    for chat_id in db.scalars(select(TelegramChat.id)):
        db.add(
            TelegramMessage(
                chat_id=chat_id,
                alert_id=alert_id,
                action_id=action_id,
                text=text,
                buttons=buttons,
                created_at=now,
            )
        )
