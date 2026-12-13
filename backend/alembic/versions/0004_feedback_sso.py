"""avis sur les réponses + identité SSO (idempotent)"""
revision = "0004"
down_revision = "0003"
import sqlalchemy as sa
from alembic import op
from app.database.session import Base
import app.models  # noqa


def upgrade():
    b = op.get_bind()
    insp = sa.inspect(b)
    if "message_feedback" not in insp.get_table_names():
        Base.metadata.tables["message_feedback"].create(b)
    if "sso_subject" not in {c["name"] for c in insp.get_columns("users")}:
        op.add_column("users", sa.Column("sso_subject", sa.String(255), nullable=True))
        op.create_index("ix_users_sso_subject", "users", ["sso_subject"])


def downgrade():
    op.drop_index("ix_users_sso_subject", "users")
    op.drop_column("users", "sso_subject")
    op.drop_table("message_feedback")
