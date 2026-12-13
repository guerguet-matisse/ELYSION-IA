"""PostgreSQL : recherche plein texte insensible aux accents (fonction elysion_unaccent) + index hnsw (no-op hors PostgreSQL)"""
revision = "0003"
down_revision = "0002"
from alembic import op
from app.database import pg_extras


def upgrade():
    b = op.get_bind()
    if b.dialect.name == "postgresql":
        pg_extras.apply(b)


def downgrade():
    b = op.get_bind()
    if b.dialect.name == "postgresql":
        op.execute("DROP INDEX IF EXISTS ix_chunks_fts_unaccent")
        op.execute("CREATE INDEX IF NOT EXISTS ix_chunks_fts ON document_chunks USING gin (to_tsvector('french', content))")
