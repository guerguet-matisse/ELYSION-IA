from alembic import context
from sqlalchemy import create_engine
from app.core.config import get_settings
from app.database.session import Base
import app.models  # noqa

url = get_settings().database_url


def run():
    eng = create_engine(url)
    try:
        with eng.connect() as c:
            context.configure(connection=c, target_metadata=Base.metadata)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        eng.dispose()  # ne laisse aucune connexion ouverte


run()
