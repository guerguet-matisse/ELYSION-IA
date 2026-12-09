import os
os.environ["ELYSION_SECRET_KEY"] = "test-secret-key-0123456789-abcdefghijkl"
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


@pytest.fixture
def db():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    with sessionmaker(eng, expire_on_commit=False)() as s:
        yield s


@pytest.fixture
def client(db):
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    return TestClient(app)
