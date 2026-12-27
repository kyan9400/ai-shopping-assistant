"""Завершение обслуживания без доступа сотрудника к закрытой истории."""

from alembic import op

revision = "0008"
down_revision = "0007"


def upgrade() -> None:
    op.execute("""
    ALTER TABLE shop.dialogs ADD COLUMN expires_at timestamptz;
    UPDATE shop.dialogs d SET expires_at=c.expires_at FROM shop.customers c
    WHERE (d.store_id,d.customer)=(c.store_id,c.customer);
    ALTER TABLE shop.dialogs ALTER COLUMN expires_at SET NOT NULL;
    CREATE POLICY live_customer ON shop.dialogs AS RESTRICTIVE USING (expires_at>now());
    CREATE POLICY shared_only ON shop.dialogs AS RESTRICTIVE TO shop_office USING (
      store_id=nullif(current_setting('app.store',true),'')::uuid AND
      (status='waiting' OR agent=nullif(current_setting('app.actor',true),'')::uuid)
      AND EXISTS(SELECT 1 FROM shop.members m WHERE m.store_id=dialogs.store_id
        AND m.actor_id=nullif(current_setting('app.actor',true),'')::uuid
        AND m.enabled AND m.permission='owner'));

    CREATE FUNCTION shop.finish_dialog(target uuid, expected int) RETURNS boolean
    LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $fn$
    BEGIN
      UPDATE shop.dialogs d SET agent=null,status='bot',revision=revision+1,updated=now()
      WHERE d.id=target AND d.revision=expected AND d.status='active' AND d.expires_at>now()
        AND d.store_id=nullif(current_setting('app.store',true),'')::uuid
        AND d.agent=nullif(current_setting('app.actor',true),'')::uuid
        AND EXISTS(SELECT 1 FROM shop.members m WHERE m.store_id=d.store_id
          AND m.actor_id=d.agent AND m.enabled AND m.permission='owner');
      RETURN FOUND;
    END;
    $fn$;
    REVOKE ALL ON FUNCTION shop.finish_dialog(uuid,int) FROM PUBLIC;
    GRANT EXECUTE ON FUNCTION shop.finish_dialog(uuid,int) TO shop_office;
    """)


def downgrade() -> None:
    op.execute("""
    DROP FUNCTION shop.finish_dialog(uuid,int);
    DROP POLICY shared_only ON shop.dialogs;
    DROP POLICY live_customer ON shop.dialogs;
    ALTER TABLE shop.dialogs DROP COLUMN expires_at;
    """)
