"""Очередь проверки файлов и публикация подготовленных версий."""

from alembic import op

revision = "0005"
down_revision = "0004"


def upgrade() -> None:
    op.execute("""
    CREATE TABLE shop.imports(
       store_id uuid NOT NULL REFERENCES shop.stores,
       job_id uuid PRIMARY KEY, actor_id uuid NOT NULL REFERENCES shop.accounts,
       digest text NOT NULL, format text NOT NULL CHECK(format IN ('csv','xlsx','yml')),
       mapping jsonb NOT NULL, payload bytea CHECK(octet_length(payload)<=4194304),
       state text NOT NULL DEFAULT 'queued' CHECK(state IN ('queued','running','ready','blocked','failed')),
       created_at timestamptz NOT NULL DEFAULT now(),
       available_at timestamptz NOT NULL DEFAULT now(),
       attempts integer NOT NULL DEFAULT 0,
       version_id bigint, message text NOT NULL DEFAULT '',
       preview jsonb NOT NULL DEFAULT '[]', errors jsonb NOT NULL DEFAULT '[]',
       offers jsonb NOT NULL DEFAULT '[]', headers jsonb NOT NULL DEFAULT '[]',
       UNIQUE(store_id,digest),FOREIGN KEY(store_id,version_id) REFERENCES shop.versions
    );
    CREATE INDEX jobs_pending ON shop.imports(available_at) WHERE state IN ('queued','running');
    CREATE INDEX jobs_recent ON shop.imports(store_id,created_at DESC);
    ALTER TABLE shop.imports ENABLE ROW LEVEL SECURITY;
    ALTER TABLE shop.imports FORCE ROW LEVEL SECURITY;
    CREATE POLICY staff ON shop.imports TO shop_office USING (
       store_id=nullif(current_setting('app.store',true),'')::uuid AND EXISTS (
       SELECT 1 FROM shop.members m WHERE m.store_id=imports.store_id AND m.enabled
       AND m.actor_id=nullif(current_setting('app.actor',true),'')::uuid
       AND m.permission IN ('owner','catalog')));
    CREATE POLICY queue ON shop.imports TO shop_loader USING(true);
    GRANT SELECT,INSERT,UPDATE(state,available_at,attempts,message) ON shop.imports TO shop_office;
    GRANT SELECT,UPDATE ON shop.imports TO shop_loader;
    GRANT SELECT ON shop.versions TO shop_office;
    GRANT SELECT ON shop.members TO shop_loader;
    CREATE FUNCTION shop.activate_catalog(target bigint,previous bigint) RETURNS boolean
    LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,shop,pg_temp AS $fn$
    BEGIN
      UPDATE stores s SET live_version=target
      WHERE s.store_id=current_setting('app.store')::uuid
      AND s.live_version IS NOT DISTINCT FROM previous
      AND EXISTS(SELECT 1 FROM versions v WHERE v.store_id=s.store_id AND v.version_id=target AND v.approved)
      AND EXISTS(SELECT 1 FROM members m WHERE m.store_id=s.store_id AND m.enabled
        AND m.actor_id=current_setting('app.actor')::uuid AND m.permission IN ('owner','catalog'));
      RETURN FOUND;
    END $fn$;
    REVOKE ALL ON FUNCTION shop.activate_catalog FROM PUBLIC;
    GRANT CREATE ON SCHEMA shop TO shop_loader;
    ALTER FUNCTION shop.activate_catalog OWNER TO shop_loader;
    REVOKE CREATE ON SCHEMA shop FROM shop_loader;
    GRANT EXECUTE ON FUNCTION shop.activate_catalog TO shop_office;
    GRANT EXECUTE ON FUNCTION shop.apply_offer TO shop_office;
    """)


def downgrade() -> None:
    raise RuntimeError("Для отката очереди восстановите резервную копию.")
