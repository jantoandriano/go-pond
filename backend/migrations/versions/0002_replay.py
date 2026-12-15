"""original time of replayed readings, and a catfish pond to replay into"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("readings", sa.Column("original_recorded_at", sa.DateTime(timezone=False)))
    op.execute("insert into ponds (name, species) values ('Pond 4', 'catfish')")


def downgrade():
    op.execute("delete from readings where pond_id = (select id from ponds where name = 'Pond 4')")
    op.execute("delete from ponds where name = 'Pond 4'")
    op.drop_column("readings", "original_recorded_at")
