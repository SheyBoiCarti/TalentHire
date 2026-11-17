from alembic import context
from sqlalchemy import create_engine

from app.config import settings
from app.db import Base

# Only implemented model metadata is registered; bootstrap uses an explicit table.
config = context.config
target_metadata = Base.metadata


def migrate(connection):
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    context.configure(
        url=settings.database_url, target_metadata=target_metadata, literal_binds=True
    )
    with context.begin_transaction():
        context.run_migrations()
elif config.attributes.get("connection") is not None:
    migrate(config.attributes["connection"])
else:
    engine = create_engine(settings.database_url, pool_pre_ping=True)
    with engine.connect() as connection:
        migrate(connection)
    engine.dispose()
