"""sécurité : verrouillage des comptes + table des sessions (idempotent)"""
revision = "0002"
down_revision = "0001"
import sqlalchemy as sa
from alembic import op
from app.database.session import Base
import app.models  # noqa


def upgrade():
    b = op.get_bind()
    insp = sa.inspect(b)
    cols = {c["name"] for c in insp.get_columns("users")}
    if "failed_logins" not in cols:
        op.add_column("users", sa.Column("failed_logins", sa.Integer(), nullable=False, server_default="0"))
    if "locked_until" not in cols:
        op.add_column("users", sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True))
    if "sessions" not in insp.get_table_names():
        Base.metadata.tables["sessions"].create(b)


def downgrade():
    op.drop_table("sessions")
    op.drop_column("users", "locked_until")
    op.drop_column("users", "failed_logins")
