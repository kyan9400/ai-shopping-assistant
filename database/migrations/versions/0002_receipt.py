"""Проверка содержимого повторного события без прямого чтения аналитики."""

from alembic import op

revision = "0002"
down_revision = "0001"


def upgrade() -> None:
    op.execute("""GRANT SELECT, INSERT ON shop.events TO shop_writer""")
    op.execute("""CREATE FUNCTION shop.record_event(e uuid,s uuid,k text,c text,t timestamptz)
    RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,shop,pg_temp AS $$
    DECLARE tenant uuid := current_setting('app.store')::uuid;
    BEGIN
      INSERT INTO events VALUES(tenant,e,s,k,c,t) ON CONFLICT DO NOTHING;
      IF FOUND THEN RETURN 'new'; END IF;
      IF EXISTS(SELECT 1 FROM events WHERE store_id=tenant AND event_id=e
          AND (session_id,kind,cohort,occurred_at)=(s,k,c,t)) THEN RETURN 'duplicate'; END IF;
      RETURN 'conflict';
    END $$""")
    op.execute("REVOKE ALL ON FUNCTION shop.record_event FROM PUBLIC")
    op.execute("GRANT CREATE ON SCHEMA shop TO shop_writer")
    op.execute("ALTER FUNCTION shop.record_event OWNER TO shop_writer")
    op.execute("REVOKE CREATE ON SCHEMA shop FROM shop_writer")
    op.execute("GRANT EXECUTE ON FUNCTION shop.record_event TO shop_reader")
    op.execute("REVOKE INSERT ON shop.events FROM shop_reader")


def downgrade() -> None:
    op.execute("DROP FUNCTION shop.record_event")
    op.execute("REVOKE SELECT,INSERT ON shop.events FROM shop_writer")
    op.execute("GRANT INSERT ON shop.events TO shop_reader")
