import os
os.environ["ELYSION_SECRET_KEY"] = "test-secret-key-0123456789-abcdefghijkl"
os.environ.setdefault("ELYSION_INDEX_BACKGROUND", "false")  # tests : indexation synchrone (tests dédiés pour le fil de fond)
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from app.database import session as dbs
from app.database.session import Base, get_db
from app.main import create_app
import app.models  # noqa
from app.security.ratelimit import limiter


@pytest.fixture(autouse=True)
def _reset_limiter():
    limiter.reset()


PG_URL = os.environ.get("ELYSION_TEST_DATABASE_URL")  # ex. postgresql+psycopg://...  → toute la suite sur PostgreSQL


@pytest.fixture
def db():
    if PG_URL:
        from sqlalchemy import text
        from app.database import pg_extras
        eng = create_engine(PG_URL)
        with eng.begin() as c:
            c.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        Base.metadata.drop_all(eng); Base.metadata.create_all(eng)
        with eng.begin() as c:
            pg_extras.apply(c)
    else:
        eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(eng)
    with sessionmaker(eng, expire_on_commit=False)() as s:
        yield s
    if PG_URL:
        eng.dispose()


@pytest.fixture
def client(db):
    from app.services.search.rerank import get_reranker
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_reranker] = lambda: None  # pas de modèle réel en test (activé explicitement si besoin)
    return TestClient(app)
