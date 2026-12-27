"""Обезличенные измерения ответов и назначение вариантов поиска."""

from alembic import op

revision = "0009"
down_revision = "0008"


def upgrade() -> None:
    op.execute("""
    CREATE TABLE shop.visits(
      store_id uuid REFERENCES shop.stores,
      session_id uuid,
      visitor text,
      cohort text NOT NULL CHECK(cohort IN ('A','B','C')),
      started timestamptz NOT NULL DEFAULT clock_timestamp(),
      PRIMARY KEY(store_id,session_id)
    );
    CREATE INDEX visits_window ON shop.visits(store_id,started);
    CREATE INDEX event_time ON shop.events(store_id,occurred_at);
    CREATE TABLE shop.quality(
      store_id uuid REFERENCES shop.stores,
      measured timestamptz NOT NULL DEFAULT clock_timestamp(),
      mode text NOT NULL CHECK(mode IN ('llm','catalog','empty','unknown','error','cancelled')),
      channel text NOT NULL CHECK(channel IN ('hybrid','lexical','fallback','catalog','none')),
      elapsed_ms integer NOT NULL CHECK(elapsed_ms>=0),
      first_ms integer CHECK(first_ms>=0),
      claims integer NOT NULL CHECK(claims>=0),
      supported integer NOT NULL CHECK(supported BETWEEN 0 AND claims),
      found boolean NOT NULL
    );
    CREATE INDEX quality_window ON shop.quality(store_id,measured);
    """)
    for table in ("visits", "quality"):
        op.execute(f"""
        ALTER TABLE shop.{table} ENABLE ROW LEVEL SECURITY;
        ALTER TABLE shop.{table} FORCE ROW LEVEL SECURITY;
        CREATE POLICY tenant ON shop.{table} USING (store_id=nullif(current_setting('app.store',true),'')::uuid);
        CREATE POLICY report ON shop.{table} AS RESTRICTIVE FOR SELECT TO shop_office USING (
          EXISTS(SELECT 1 FROM shop.members m WHERE m.store_id={table}.store_id AND m.enabled
          AND m.actor_id=nullif(current_setting('app.actor',true),'')::uuid AND m.permission IN ('owner','analyst')));
        GRANT SELECT ON shop.{table} TO shop_office;
        GRANT INSERT ON shop.{table} TO shop_reader;
        """)
    op.execute("""GRANT SELECT ON shop.visits TO shop_reader;
    CREATE TABLE shop.benchmarks(
      store_id uuid REFERENCES shop.stores,
      version bigint NOT NULL, measured timestamptz NOT NULL DEFAULT clock_timestamp(),
      total int NOT NULL CHECK(total>0), hits int NOT NULL CHECK(hits BETWEEN 0 AND total),
      mrr double precision NOT NULL CHECK(mrr BETWEEN 0 AND 1), channel text NOT NULL
    );
    ALTER TABLE shop.benchmarks ENABLE ROW LEVEL SECURITY;
    ALTER TABLE shop.benchmarks FORCE ROW LEVEL SECURITY;
    CREATE POLICY benchmark ON shop.benchmarks TO shop_office USING (
       store_id=nullif(current_setting('app.store',true),'')::uuid AND EXISTS (
       SELECT 1 FROM shop.members m WHERE m.store_id=benchmarks.store_id AND m.enabled
       AND m.actor_id=nullif(current_setting('app.actor',true),'')::uuid AND m.permission IN ('owner','analyst')));
    CREATE POLICY evaluate ON shop.benchmarks FOR INSERT TO shop_reader WITH CHECK(
       store_id=nullif(current_setting('app.store',true),'')::uuid);
    GRANT SELECT ON shop.benchmarks TO shop_office;
    GRANT INSERT ON shop.benchmarks TO shop_reader""")


def downgrade() -> None:
    op.execute("DROP TABLE shop.benchmarks,shop.quality,shop.visits; DROP INDEX shop.event_time")
