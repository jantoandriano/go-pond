"""alerts, linked Telegram chats, one-time codes and outgoing messages"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

TIME = sa.DateTime(timezone=True)


def upgrade():
    op.create_table(
        "alerts",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("pond_id", sa.Integer, sa.ForeignKey("ponds.id"), nullable=False),
        sa.Column("metric", sa.String(40), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("level", sa.String(10), nullable=False),
        sa.Column("source", sa.String(20), nullable=False),
        sa.Column("value", sa.Float),
        sa.Column("limit", sa.Float),
        sa.Column("opened_at", TIME, nullable=False),
        sa.Column("ok_since", TIME),
        sa.Column("resolved_at", TIME),
        sa.Column("acknowledged_at", TIME),
        sa.Column("acknowledged_by", sa.String(80)),
        sa.Column("snoozed_until", TIME),
    )
    op.create_index(
        "ix_alerts_one_open",
        "alerts",
        ["pond_id", "metric", "kind"],
        unique=True,
        postgresql_where=sa.text("resolved_at is null"),
    )
    op.create_table(
        "telegram_chats",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("linked_at", TIME, nullable=False, server_default=sa.func.now()),
    )
    op.create_table(
        "telegram_codes",
        sa.Column("code_hash", sa.String(64), primary_key=True),
        sa.Column("expires_at", TIME, nullable=False),
    )
    op.create_table(
        "telegram_messages",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column(
            "chat_id",
            sa.BigInteger,
            sa.ForeignKey("telegram_chats.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("alert_id", sa.Integer, sa.ForeignKey("alerts.id"), nullable=False),
        sa.Column("text", sa.String, nullable=False),
        sa.Column("buttons", sa.Boolean, nullable=False),
        sa.Column("created_at", TIME, nullable=False),
        sa.Column("sent_at", TIME),
    )
    op.create_index(
        "ix_telegram_messages_unsent",
        "telegram_messages",
        ["id"],
        postgresql_where=sa.text("sent_at is null"),
    )


def downgrade():
    op.drop_table("telegram_messages")
    op.drop_table("telegram_codes")
    op.drop_table("telegram_chats")
    op.drop_table("alerts")
