"""Миграции для выделенного экземпляра PostgreSQL."""

from alembic import context
from sqlalchemy import URL, create_engine

from packages.core.runtime import secret

url = URL.create(
    "postgresql+psycopg",
    username="postgres",
    password=secret("admin"),
    host="db",
    database="shopping",
)
with create_engine(url, hide_parameters=True).connect() as conn:
    context.configure(connection=conn)
    with context.begin_transaction():
        context.run_migrations()
