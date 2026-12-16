"""Tests need Postgres. They only run against a database whose name ends in _test."""

import os

os.environ.setdefault("DB_NAME", "gopond_test")
os.environ.setdefault("DB_PASSWORD", "test")
os.environ["DEVICE_KEY"] = "test-key"

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.config import settings
from app.db import engine
from app.main import app

if not settings.db_name.endswith("_test"):
    raise RuntimeError("Refusing to run tests: DB_NAME must end in _test")


@pytest.fixture(scope="session", autouse=True)
def migrated():
    command.upgrade(Config("alembic.ini"), "head")


@pytest.fixture
def clean():
    with engine.begin() as conn:
        # cascade also empties the explanations and messages that belong to the alerts
        conn.execute(text("truncate readings, alerts, telegram_chats, telegram_codes cascade"))
        conn.execute(text("truncate device_actions cascade"))
        conn.execute(text("update devices set last_seen_at = null"))


@pytest.fixture
def client(clean):
    return TestClient(app, headers={"X-Device-Key": "test-key"})
