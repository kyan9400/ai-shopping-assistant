"""Миграции и отдельные учётные записи только для локального стенда."""

import psycopg
from alembic import command
from alembic.config import Config
from psycopg import sql

from packages.core.runtime import secret


def admin() -> psycopg.Connection[tuple[object, ...]]:
    return psycopg.connect(host="db", dbname="shopping", user="postgres", password=secret("admin"))


if __name__ == "__main__":
    command.upgrade(Config("alembic.ini"), "head")
    with admin() as db:
        for name, group in [
            ("api", "shop_reader"),
            ("worker", "shop_dispatch"),
            ("office", "shop_office"),
            ("loader", "shop_loader"),
        ]:
            login = "shop_" + name + "_login"
            if not db.execute("SELECT 1 FROM pg_roles WHERE rolname=%s", (login,)).fetchone():
                db.execute(sql.SQL("CREATE ROLE {} LOGIN").format(sql.Identifier(login)))
            db.execute(
                sql.SQL("ALTER ROLE {} PASSWORD {}").format(
                    sql.Identifier(login), sql.Literal(secret(name))
                )
            )
            db.execute(
                sql.SQL("GRANT {} TO {}").format(sql.Identifier(group), sql.Identifier(login))
            )
    print("Схема и права обновлены.")
