"""Каталог, политики доступа и гибридный поиск."""

from pathlib import Path

from alembic import op

revision = "0001"
down_revision = None


def upgrade() -> None:
    for name in ("001_catalog.sql", "002_search.sql"):
        sql = (Path(__file__).resolve().parents[3] / "db" / name).read_text("utf8")
        _, start, body = sql.partition("BEGIN;")
        body, end, tail = body.rpartition("COMMIT;")
        if not start or not end or tail.strip():
            raise ValueError("Отсутствуют границы транзакции")
        op.get_bind().exec_driver_sql(body, execution_options={"no_parameters": True})
        op.execute("RESET search_path")


def downgrade() -> None:
    raise RuntimeError("Удаление каталога запрещено. Восстановите отдельную копию.")
