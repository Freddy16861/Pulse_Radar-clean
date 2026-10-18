from alembic import context
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool
from app.models import Base

# NullPool: release the SQLite file handle as soon as migrations finish.
with create_engine(context.config.get_main_option('sqlalchemy.url'), poolclass=NullPool).connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata, render_as_batch=True)
    with context.begin_transaction():
        context.run_migrations()
