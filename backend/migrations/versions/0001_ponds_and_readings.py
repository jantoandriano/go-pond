"""ponds and readings, with three demo ponds"""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    ponds = op.create_table(
        "ponds",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(80), nullable=False, unique=True),
        sa.Column("species", sa.String(40), nullable=False),
    )
    op.create_table(
        "readings",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("pond_id", sa.Integer, sa.ForeignKey("ponds.id"), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source", sa.String(20), nullable=False),
        sa.Column("temperature_c", sa.Float),
        sa.Column("ph", sa.Float),
        sa.Column("dissolved_oxygen_mg_l", sa.Float),
        sa.Column("ammonia_mg_l", sa.Float),
        sa.Column("turbidity_ntu", sa.Float),
    )
    op.create_index("ix_readings_pond_time", "readings", ["pond_id", "recorded_at"])
    op.bulk_insert(ponds, [{"name": f"Pond {n}", "species": "tilapia"} for n in (1, 2, 3)])


def downgrade():
    op.drop_table("readings")
    op.drop_table("ponds")
