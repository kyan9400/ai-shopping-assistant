"""Удаление профилей с истекшим сроком и связанных переписок."""

from database.bootstrap import admin

if __name__ == "__main__":
    with admin() as db:
        deleted = db.execute("DELETE FROM shop.customers WHERE expires_at<=now()")
        print("Удалено просроченных профилей", deleted.rowcount)
