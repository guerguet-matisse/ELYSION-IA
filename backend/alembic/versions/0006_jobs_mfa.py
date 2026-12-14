"""indexation en arrière-plan + double authentification (idempotent)"""
revision = "0006"
down_revision = "0005"
import sqlalchemy as sa
from alembic import op

ADD = {"indexing_jobs": [("trigger", sa.String(20), "manual"), ("requested_by", sa.String(36), None)],
       "users": [("mfa_secret", sa.Text(), None), ("mfa_enabled_at", sa.DateTime(timezone=True), None),
                 ("mfa_last_step", sa.Integer(), None), ("mfa_recovery", sa.JSON(), None)]}


def upgrade():
    insp = sa.inspect(op.get_bind())
    for table, cols in ADD.items():
        have = {c["name"] for c in insp.get_columns(table)}
        for name, typ, default in cols:
            if name not in have:
                op.add_column(table, sa.Column(name, typ, nullable=True, server_default=default))


def downgrade():
    for table, cols in ADD.items():
        for name, _, _ in cols:
            op.drop_column(table, name)
