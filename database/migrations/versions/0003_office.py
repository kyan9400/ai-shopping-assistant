"""Кабинет магазина. Учетные записи, сеансы, полномочия и журнал."""

from alembic import op

revision = "0003"
down_revision = "0002"


def upgrade() -> None:
    op.execute("""
    CREATE ROLE shop_office NOLOGIN;
    GRANT USAGE ON SCHEMA shop TO shop_office;
    CREATE TABLE shop.accounts(
      actor_id uuid PRIMARY KEY, email text UNIQUE NOT NULL, password_hash text NOT NULL,
      can_create boolean NOT NULL DEFAULT false, active boolean NOT NULL DEFAULT true
    );
    CREATE TABLE shop.sessions(
      digest text PRIMARY KEY, actor_id uuid NOT NULL REFERENCES shop.accounts,
      expires_at timestamptz NOT NULL
    );
    CREATE INDEX session_expiry ON shop.sessions(expires_at);
    CREATE INDEX session_actor ON shop.sessions(actor_id);
    ALTER TABLE shop.stores ADD COLUMN name text;
    UPDATE shop.stores SET name=host;
    CREATE INDEX memberships ON shop.members(actor_id) WHERE enabled;
    CREATE POLICY self_read ON shop.members FOR SELECT TO shop_office
      USING (actor_id=nullif(current_setting('app.actor',true),'')::uuid AND enabled);
    CREATE TABLE shop.audit(
       entry bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
       store_id uuid NOT NULL REFERENCES shop.stores,
       actor_id uuid NOT NULL REFERENCES shop.accounts,
       action text NOT NULL, target text NOT NULL,
       created_at timestamptz NOT NULL DEFAULT now()
    );
    CREATE INDEX audit_recent ON shop.audit(store_id,entry DESC);
    ALTER TABLE shop.audit ENABLE ROW LEVEL SECURITY;
    ALTER TABLE shop.audit FORCE ROW LEVEL SECURITY;
    CREATE POLICY scope ON shop.audit USING
      (store_id=nullif(current_setting('app.store',true),'')::uuid);
    GRANT SELECT ON shop.accounts,shop.stores,shop.members,shop.offers,shop.items,shop.events,shop.audit TO shop_office;
    GRANT SELECT,INSERT,DELETE ON shop.sessions TO shop_office;
    GRANT INSERT(store_id,host,region,name),UPDATE(name,region) ON shop.stores TO shop_office;
    GRANT INSERT,UPDATE(permission,enabled) ON shop.members TO shop_office;
    GRANT INSERT ON shop.audit TO shop_office;
    GRANT UPDATE(price_minor,stock,confirmed_at) ON shop.offers TO shop_office;
    """)


def downgrade() -> None:
    raise RuntimeError("Откат удалит учётные записи и аудит. Восстановите резервную копию.")
