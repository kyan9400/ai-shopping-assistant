"""Повторяемые команды магазину и журнал входящих обновлений."""

from alembic import op

revision = "0010"
down_revision = "0009"


def upgrade() -> None:
    op.execute("""
    CREATE TABLE shop.deliveries(
      store_id uuid REFERENCES shop.stores,
      id uuid NOT NULL,
      subject uuid NOT NULL,
      session_id uuid NOT NULL,
      kind text NOT NULL CHECK(kind IN ('cart','crm')),
      payload jsonb NOT NULL,
      state text NOT NULL DEFAULT 'queued' CHECK(state IN ('queued','sending','done','failed')),
      attempts integer NOT NULL DEFAULT 0,
      next_try timestamptz NOT NULL DEFAULT now(),
      created timestamptz NOT NULL DEFAULT now(),
      message text NOT NULL DEFAULT 'В очереди',
      remote_id text,
      PRIMARY KEY(store_id,id)
    );
    CREATE INDEX delivery_next ON shop.deliveries(store_id,next_try) WHERE state IN ('queued','sending');
    CREATE TABLE shop.incoming(
      store_id uuid REFERENCES shop.stores,
      id uuid NOT NULL, payload jsonb NOT NULL,received timestamptz NOT NULL DEFAULT now(),
      PRIMARY KEY(store_id,id)
    );
    """)
    for table in ("deliveries", "incoming"):
        op.execute(f"""
        ALTER TABLE shop.{table} ENABLE ROW LEVEL SECURITY;
        ALTER TABLE shop.{table} FORCE ROW LEVEL SECURITY;
        CREATE POLICY tenant ON shop.{table} USING (store_id=nullif(current_setting('app.store',true),'')::uuid);
        """)
    op.execute("""
    GRANT SELECT,INSERT ON shop.deliveries TO shop_reader;
    GRANT SELECT,UPDATE(state,attempts,next_try,message,remote_id) ON shop.deliveries TO shop_dispatch;
    GRANT EXECUTE ON FUNCTION shop.record_event TO shop_dispatch;
    GRANT SELECT,INSERT ON shop.incoming TO shop_writer;
    CREATE FUNCTION shop.receive_offer(e uuid,sku text,price bigint,amount int,stamp timestamptz)
    RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,shop,pg_temp AS $f$
    DECLARE
      tenant uuid:=current_setting('app.store')::uuid;
      body jsonb:=jsonb_build_array(sku,price,amount,extract(epoch from stamp));
    BEGIN
      INSERT INTO incoming(store_id,id,payload) VALUES(tenant,e,body) ON CONFLICT DO NOTHING;
      IF NOT FOUND THEN
         IF EXISTS(SELECT 1 FROM incoming WHERE store_id=tenant AND id=e AND payload=body)
           THEN RETURN 'duplicate'; END IF;
         RETURN 'conflict';
      END IF;
      IF shop.apply_offer(sku,price,amount,stamp) THEN RETURN 'applied'; END IF;
      RETURN 'stale';
    END $f$;
    REVOKE ALL ON FUNCTION shop.receive_offer FROM PUBLIC;
    GRANT CREATE ON SCHEMA shop TO shop_writer;
    ALTER FUNCTION shop.receive_offer OWNER TO shop_writer;
    REVOKE CREATE ON SCHEMA shop FROM shop_writer;
    GRANT EXECUTE ON FUNCTION shop.receive_offer TO shop_reader;
    """)


def downgrade() -> None:
    op.execute("""DROP FUNCTION shop.receive_offer;
    REVOKE EXECUTE ON FUNCTION shop.record_event FROM shop_dispatch;
    DROP TABLE shop.incoming,shop.deliveries""")
