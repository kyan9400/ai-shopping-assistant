"""Личная история и согласованная передача диалога владельцу."""

from alembic import op

revision = "0007"
down_revision = "0006"


def upgrade() -> None:
    op.execute("""
    CREATE TABLE shop.customers(
      store_id uuid NOT NULL REFERENCES shop.stores,
      customer text NOT NULL,
      profile jsonb NOT NULL,
      favorites text[] NOT NULL DEFAULT '{}',
      expires_at timestamptz NOT NULL DEFAULT now()+interval '90 days',
      PRIMARY KEY(store_id,customer),
      CHECK(cardinality(favorites)<=50)
    );
    CREATE INDEX customer_expiry ON shop.customers(expires_at);
    CREATE TABLE shop.dialogs(
      store_id uuid NOT NULL,
      customer text NOT NULL,
      id uuid PRIMARY KEY,
      title text NOT NULL DEFAULT 'Новый диалог',
      status text NOT NULL DEFAULT 'bot' CHECK(status IN ('bot','waiting','active')),
      agent uuid REFERENCES shop.accounts,
      revision integer NOT NULL DEFAULT 0,
      messages jsonb NOT NULL DEFAULT '[]',
      updated timestamptz NOT NULL DEFAULT now(),
      FOREIGN KEY(store_id,customer) REFERENCES shop.customers ON DELETE CASCADE,
      CHECK((status='active')=(agent IS NOT NULL)),
      CHECK(jsonb_array_length(messages)<=60)
    );
    CREATE INDEX dialogs_recent ON shop.dialogs(store_id,customer,updated DESC);
    CREATE INDEX dialogs_queue ON shop.dialogs(store_id,updated) WHERE status<>'bot';
    """)
    for table in ("customers", "dialogs"):
        op.execute(f"""
        ALTER TABLE shop.{table} ENABLE ROW LEVEL SECURITY;
        ALTER TABLE shop.{table} FORCE ROW LEVEL SECURITY;
        CREATE POLICY personal ON shop.{table} TO shop_reader USING (
         store_id=nullif(current_setting('app.store',true),'')::uuid AND
         customer=nullif(current_setting('app.customer',true),''));
        GRANT SELECT,INSERT,UPDATE,DELETE ON shop.{table} TO shop_reader;
        """)
    op.execute("""
    CREATE POLICY shared ON shop.dialogs FOR SELECT TO shop_office USING (
      store_id=nullif(current_setting('app.store',true),'')::uuid AND status<>'bot'
      AND EXISTS(SELECT 1 FROM shop.members m WHERE m.store_id=dialogs.store_id
        AND m.actor_id=nullif(current_setting('app.actor',true),'')::uuid
        AND m.enabled AND m.permission='owner'));
    CREATE POLICY respond ON shop.dialogs FOR UPDATE TO shop_office USING (
      status='waiting' OR agent=nullif(current_setting('app.actor',true),'')::uuid)
    WITH CHECK (store_id=nullif(current_setting('app.store',true),'')::uuid
      AND (status='bot' OR agent=nullif(current_setting('app.actor',true),'')::uuid));
    GRANT SELECT(id,title,status,agent,revision,messages,updated,store_id),
      UPDATE(status,agent,revision,messages,updated) ON shop.dialogs TO shop_office;
    """)


def downgrade() -> None:
    op.execute("DROP TABLE shop.dialogs,shop.customers")
