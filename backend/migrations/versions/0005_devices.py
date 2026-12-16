"""simulated aerators and feeders for ponds 1 to 3, and a log of what they did"""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

TIME = sa.DateTime(timezone=True)


def upgrade():
    op.add_column("ponds", sa.Column("fish_count", sa.Integer))
    op.add_column("ponds", sa.Column("average_weight_g", sa.Float))
    op.create_table(
        "devices",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("pond_id", sa.Integer, sa.ForeignKey("ponds.id"), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("last_seen_at", TIME),
        sa.UniqueConstraint("pond_id", "kind"),
    )
    op.create_table(
        "device_actions",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("device_id", sa.Integer, sa.ForeignKey("devices.id"), nullable=False),
        sa.Column("alert_id", sa.Integer, sa.ForeignKey("alerts.id")),
        sa.Column("trigger", sa.String(10), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("reason", sa.String(200)),
        sa.Column("grams", sa.Integer),
        sa.Column("created_at", TIME, nullable=False),
        sa.Column("decided_at", TIME),
        sa.Column("decided_by", sa.String(80)),
        sa.Column("started_at", TIME),
        sa.Column("ends_at", TIME),
        sa.Column("finished_at", TIME),
    )
    op.create_index(
        "ix_device_actions_one_active",
        "device_actions",
        ["device_id"],
        unique=True,
        postgresql_where=sa.text("finished_at is null"),
    )
    op.add_column(
        "telegram_messages",
        sa.Column("action_id", sa.Integer, sa.ForeignKey("device_actions.id")),
    )
    op.alter_column("telegram_messages", "alert_id", nullable=True)

    demo = "name in ('Pond 1', 'Pond 2', 'Pond 3')"
    op.execute(f"update ponds set fish_count = 1000, average_weight_g = 150 where {demo}")
    op.execute(
        "insert into devices (pond_id, kind) select id, kind from ponds, "
        f"(values ('aerator'), ('feeder')) as kinds (kind) where {demo} order by id, kind"
    )


def downgrade():
    op.execute("delete from telegram_messages where alert_id is null")
    op.alter_column("telegram_messages", "alert_id", nullable=False)
    op.drop_column("telegram_messages", "action_id")
    op.drop_table("device_actions")
    op.drop_table("devices")
    op.drop_column("ponds", "average_weight_g")
    op.drop_column("ponds", "fish_count")
