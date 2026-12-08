"""schéma initial (baseline)"""
revision = "0001"
down_revision = None
from alembic import op
from app.database.session import Base
import app.models  # noqa


def upgrade():
    b = op.get_bind()
    if b.dialect.name == "postgresql":
        op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    Base.metadata.create_all(b)
    if b.dialect.name == "postgresql":
        op.execute("CREATE INDEX IF NOT EXISTS ix_chunks_emb ON document_chunks USING hnsw (embedding vector_cosine_ops)")
        op.execute("CREATE INDEX IF NOT EXISTS ix_chunks_fts ON document_chunks USING gin (to_tsvector('french', content))")


def downgrade():
    Base.metadata.drop_all(op.get_bind())
