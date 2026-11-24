from alembic import context
from sqlalchemy import create_engine

from app import config as app_config
from app.db import Base

# Implemented module metadata; each task registers its own models here.
from app.jobs import models as jobs_models  # noqa: F401
from app.modules.applications import models as applications_models  # noqa: F401
from app.modules.candidates import models as candidates_models  # noqa: F401
from app.modules.candidates import profile_models as candidates_profile_models  # noqa: F401
from app.modules.documents import models as documents_models  # noqa: F401
from app.modules.evaluation import models as evaluations_models  # noqa: F401
from app.modules.evaluation import ranking_models  # noqa: F401
from app.modules.retrieval import models as retrieval_models  # noqa: F401
from app.modules.settings import models as settings_models  # noqa: F401
from app.modules.vacancies import models as vacancies_models  # noqa: F401
from app.modules.vacancies import suggestion_models as vacancies_suggestion_models  # noqa: F401

# Only implemented model metadata is registered; bootstrap uses an explicit table.
alembic_config = context.config
target_metadata = Base.metadata
settings = app_config.settings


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
elif alembic_config.attributes.get("connection") is not None:
    migrate(alembic_config.attributes["connection"])
else:
    engine = create_engine(settings.database_url, pool_pre_ping=True)
    with engine.connect() as connection:
        migrate(connection)
    engine.dispose()
