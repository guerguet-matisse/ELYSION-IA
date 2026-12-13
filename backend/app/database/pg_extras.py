"""Objets propres à PostgreSQL (extension, fonction, index de recherche). Idempotent ; partagé par Alembic et les tests."""
from sqlalchemy import text

_FROM = "àâäáãåçéèêëíìîïñóòôöõúùûüýÿÀÂÄÁÃÅÇÉÈÊËÍÌÎÏÑÓÒÔÖÕÚÙÛÜÝ"
_TO = "aaaaaaceeeeiiiinooooouuuuyyAAAAAACEEEEIIIINOOOOOUUUUY"
assert len(_FROM) == len(_TO)

STATEMENTS = [
    "CREATE EXTENSION IF NOT EXISTS vector",
    # Retire les accents sans dépendre de l'extension « unaccent » (absente de certains PostgreSQL gérés).
    # translate/replace sont IMMUTABLE : la fonction est utilisable dans un index.
    f"""CREATE OR REPLACE FUNCTION elysion_unaccent(text) RETURNS text AS $$
        SELECT replace(replace(replace(replace(translate($1, '{_FROM}', '{_TO}'), 'œ', 'oe'), 'æ', 'ae'), 'Œ', 'Oe'), 'Æ', 'Ae')
        $$ LANGUAGE sql IMMUTABLE PARALLEL SAFE STRICT""",
    "DROP INDEX IF EXISTS ix_chunks_fts",
    "CREATE INDEX IF NOT EXISTS ix_chunks_fts_unaccent ON document_chunks USING gin (to_tsvector('french', elysion_unaccent(content)))",
    "CREATE INDEX IF NOT EXISTS ix_chunks_emb ON document_chunks USING hnsw (embedding vector_cosine_ops)",
]


def apply(conn) -> None:
    for s in STATEMENTS:
        conn.execute(text(s))
