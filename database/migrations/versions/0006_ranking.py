"""Поиск по активной версии магазина, объединение рангов и предпочтения."""

from alembic import op

revision = "0006"
down_revision = "0005"


def upgrade() -> None:
    op.execute("""ALTER TABLE shop.imports ADD COLUMN encoder_request text;
    CREATE FUNCTION shop.rank_catalog(
      q text, vec vector, model text, expected bigint,
      cap bigint, ram int, grams int, priority text, favorites text[], reference_sku text, keywords text
    ) RETURNS TABLE(
      sku text,title text,price_minor bigint,weight_g int,ram_gb int,version bigint,
      confirmed_at timestamptz,path text,score double precision,lexical boolean,
      semantic boolean,personal boolean,exact_match boolean
    ) LANGUAGE sql STABLE SET search_path=pg_catalog,shop,public,pg_temp AS $rank$
    WITH context AS MATERIALIZED (
      SELECT s.store_id,s.live_version,
        replace(plainto_tsquery('russian',keywords)::text,' & ',' | ')::tsquery AS terms
      FROM stores s JOIN versions v ON (s.store_id,s.live_version)=(v.store_id,v.version_id)
      WHERE s.store_id=nullif(current_setting('app.store',true),'')::uuid
        AND s.live_version=expected AND v.approved AND v.encoder=model
    ), profile AS MATERIALIZED (
      SELECT avg(i.embedding) AS centroid
      FROM items i JOIN context c ON (i.store_id,i.version_id)=(c.store_id,c.live_version)
      WHERE i.sku=ANY(favorites) AND model<>'fixture'
    ), permitted AS MATERIALIZED (
      SELECT i.sku,i.title,o.price_minor,i.weight_g,i.ram_gb,i.version_id,
       o.confirmed_at,i.path,
       (lower(i.sku)=lower(q) OR replace(lower(i.title),'ё','е')=lower(q)) AS hit,
       ts_rank_cd(i.words,c.terms) AS lex,
       i.embedding <=> vec AS distance,
       i.embedding <=> p.centroid AS affinity
      FROM context c JOIN items i ON (i.store_id,i.version_id)=(c.store_id,c.live_version)
      JOIN offers o ON (i.store_id,i.sku)=(o.store_id,o.sku)
      CROSS JOIN profile p
      WHERE i.category='Ноутбуки' AND o.stock>0
       AND o.confirmed_at BETWEEN statement_timestamp()-interval '15 minutes' AND statement_timestamp()
       AND (cap IS NULL OR o.price_minor<=cap)
       AND (ram IS NULL OR i.ram_gb>=ram)
       AND (grams IS NULL OR i.weight_g<=grams)
       AND i.sku IS DISTINCT FROM reference_sku
    ), ranked AS (
      SELECT a.*,
        dense_rank() OVER(ORDER BY lex DESC) AS lr,
        dense_rank() OVER(ORDER BY distance) AS vr,
        dense_rank() OVER(ORDER BY affinity) AS pr,
        dense_rank() OVER(ORDER BY CASE priority WHEN 'light' THEN a.weight_g
            WHEN 'budget' THEN a.price_minor WHEN 'memory' THEN -a.ram_gb END NULLS LAST) AS pref
      FROM permitted a
    ), scored AS (
      SELECT r.*,
        CASE WHEN hit THEN 3.0 ELSE 0 END
        + CASE WHEN lex>0 THEN 1.1*8/(7+lr) ELSE 0 END
        + CASE WHEN distance IS NOT NULL THEN 8.0/(7+vr) ELSE 0 END
        + CASE WHEN affinity IS NOT NULL THEN 0.65*2/(1+pr) ELSE 0 END
        + CASE WHEN priority='budget' OR priority='light' AND r.weight_g IS NOT NULL
            OR priority='memory' AND r.ram_gb IS NOT NULL THEN 0.6*3/(2+pref) ELSE 0 END AS total
      FROM ranked r
    )
    SELECT t.sku,t.title,t.price_minor,t.weight_g,t.ram_gb,t.version_id,
       t.confirmed_at,t.path,total::float8,lex>0,distance IS NOT NULL,affinity IS NOT NULL,hit
    FROM scored t ORDER BY total DESC,t.price_minor,t.sku LIMIT 5
    $rank$;
    REVOKE ALL ON FUNCTION shop.rank_catalog FROM PUBLIC;
    GRANT EXECUTE ON FUNCTION shop.rank_catalog TO shop_reader,shop_office;
    """)


def downgrade() -> None:
    op.execute(
        "DROP FUNCTION shop.rank_catalog; ALTER TABLE shop.imports DROP COLUMN encoder_request"
    )
