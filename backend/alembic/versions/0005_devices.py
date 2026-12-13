"""agent ELYSION sur les PC (idempotent)"""
revision = "0005"
down_revision = "0004"
import sqlalchemy as sa
from alembic import op
from app.database.session import Base
import app.models  # noqa


def upgrade():
    b = op.get_bind()
    if "devices" not in sa.inspect(b).get_table_names():
        Base.metadata.tables["devices"].create(b)


def downgrade():
    op.drop_table("devices")
