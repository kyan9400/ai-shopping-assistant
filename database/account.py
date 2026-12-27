"""Администратор стенда создаёт учётную запись или меняет пароль через терминал."""

import argparse
import getpass
import sys
from uuid import UUID, uuid4

import psycopg

from database.bootstrap import admin
from packages.core.credentials import normalize, password_hash


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("email")
    parser.add_argument("--create-stores", action="store_true", help="Разрешить создание магазинов")
    parser.add_argument("--owner", type=UUID, help="Назначить владельцем магазина")
    parser.add_argument("--reset", action="store_true", help="Сменить пароль и отозвать сеансы")
    args = parser.parse_args()
    email = normalize(args.email)
    if args.reset and (args.owner or args.create_stores):
        raise SystemExit("Меняйте пароль отдельной командой.")
    pwd = (
        getpass.getpass("Пароль от 15 символов: ")
        if sys.stdin.isatty()
        else sys.stdin.readline().rstrip("\r\n")
    )
    digest = password_hash(pwd)
    with admin() as db:
        if args.reset:
            db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (email,))
            row = db.execute(
                "UPDATE shop.accounts SET password_hash=%s WHERE email=%s RETURNING actor_id",
                (digest, email),
            ).fetchone()
            if not row:
                raise SystemExit("Учётная запись не найдена.")
            db.execute("DELETE FROM shop.sessions WHERE actor_id=%s", row)
        else:
            actor = uuid4()
            db.execute(
                "INSERT INTO shop.accounts(actor_id,email,password_hash,can_create) VALUES(%s,%s,%s,%s)",
                (actor, email, digest, args.create_stores),
            )
            if args.owner:
                db.execute(
                    "INSERT INTO shop.members(store_id,actor_id,permission) VALUES(%s,%s,'owner')",
                    (args.owner, actor),
                )
                db.execute(
                    "INSERT INTO shop.audit(store_id,actor_id,action,target) VALUES(%s,%s,'Назначение при настройке',%s)",
                    (args.owner, actor, email),
                )
    print("Учётная запись обновлена." if args.reset else "Учётная запись создана.")


if __name__ == "__main__":
    try:
        main()
    except ValueError as exc:
        raise SystemExit("Проверьте адрес и длину пароля.") from exc
    except psycopg.IntegrityError as exc:
        raise SystemExit("Проверьте уникальность адреса и идентификатор магазина.") from exc
