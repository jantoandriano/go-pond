"""Claude's explanations of alerts"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("alerts", sa.Column("level_since", sa.DateTime(timezone=True)))
    op.execute("update alerts set level_since = opened_at")
    op.alter_column("alerts", "level_since", nullable=False)
    op.create_table(
        "alert_explanations",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("alert_id", sa.Integer, sa.ForeignKey("alerts.id"), nullable=False),
        sa.Column("level", sa.String(10), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("reason", sa.String(200)),
        sa.Column("attempts", sa.Integer, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("model", sa.String(60)),
        sa.Column("content", JSONB),
        sa.Column("input_tokens", sa.Integer, nullable=False),
        sa.Column("output_tokens", sa.Integer, nullable=False),
        sa.UniqueConstraint("alert_id", "level"),
    )


def downgrade():
    op.drop_table("alert_explanations")
    op.drop_column("alerts", "level_since")
