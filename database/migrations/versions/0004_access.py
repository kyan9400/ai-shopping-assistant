"""Вторая проверка полномочий для данных магазина внутри PostgreSQL."""

from alembic import op

revision = "0004"
down_revision = "0003"

# Имена объектов и роли заданы самой миграцией.
rules = {
    "stores": ("SELECT", "'owner','catalog','analyst'"),
    "offers": ("ALL", "'owner','catalog'"),
    "items": ("SELECT", "'owner','catalog'"),
    "events": ("SELECT", "'owner','analyst'"),
    "audit": ("SELECT", "'owner'"),
}


def upgrade() -> None:
    op.execute("""ALTER POLICY self_read ON shop.members USING (
    nullif(current_setting('app.store',true),'') IS NULL
    AND actor_id=nullif(current_setting('app.actor',true),'')::uuid AND enabled)""")
    for table, (operation, permissions) in rules.items():
        op.execute(f"""CREATE POLICY office_access ON shop.{table} AS RESTRICTIVE
            FOR {operation} TO shop_office USING (EXISTS (
            SELECT 1 FROM shop.members m WHERE m.store_id={table}.store_id AND m.enabled
            AND m.actor_id=nullif(current_setting('app.actor',true),'')::uuid
            AND m.permission IN ({permissions})))""")
    op.execute("""CREATE POLICY office_owner ON shop.stores AS RESTRICTIVE FOR UPDATE TO shop_office
        USING (EXISTS(SELECT 1 FROM shop.members m WHERE m.store_id=stores.store_id
        AND m.enabled AND m.actor_id=nullif(current_setting('app.actor',true),'')::uuid
        AND m.permission='owner'))""")


def downgrade() -> None:
    op.execute("DROP POLICY office_owner ON shop.stores")
    for table in rules:
        op.execute(f"DROP POLICY office_access ON shop.{table}")
    op.execute("""ALTER POLICY self_read ON shop.members USING (
    actor_id=nullif(current_setting('app.actor',true),'')::uuid AND enabled)""")
