-- Точный перебор по отфильтрованному набору. Версия кодировщика обязательна.
BEGIN;
CREATE FUNCTION shop.search(q text,vec vector,model text,cap bigint,ram int,grams int)
RETURNS TABLE(sku text,title text,price_minor bigint,weight_g int,ram_gb int,
 version_id bigint,confirmed_at timestamptz,path text,score double precision)
LANGUAGE sql STABLE SET search_path=pg_catalog,shop,public,pg_temp AS $$
 WITH allowed AS MATERIALIZED (
 SELECT i.*,o.price_minor,o.confirmed_at,plainto_tsquery('russian',q) AS query
 FROM stores s JOIN versions v ON (s.store_id,s.live_version)=(v.store_id,v.version_id)
 JOIN items i ON (i.store_id,i.version_id)=(v.store_id,v.version_id)
 JOIN offers o ON (i.store_id,i.sku)=(o.store_id,o.sku)
 WHERE s.store_id=nullif(current_setting('app.store',true),'')::uuid
 AND v.approved AND v.encoder=model AND i.category='Ноутбуки'
 AND o.stock>0 AND o.confirmed_at BETWEEN statement_timestamp()-interval '15 minutes' AND statement_timestamp()
 AND (cap IS NULL OR o.price_minor<=cap)
 AND (ram IS NULL OR i.ram_gb>=ram) AND (grams IS NULL OR i.weight_g<=grams)
 ), ranked AS (
 SELECT a.*,row_number() OVER(ORDER BY embedding <=> vec,a.sku) AS vr,
 row_number() OVER(ORDER BY ts_rank_cd(words,query) DESC,a.sku) AS tr
 FROM allowed a
 )
 SELECT r.sku,r.title,r.price_minor,r.weight_g,r.ram_gb,r.version_id,r.confirmed_at,r.path,
 1.0::float8/(60+vr)+CASE WHEN words @@ query THEN 1.0::float8/(60+tr) ELSE 0 END AS score
 FROM ranked r ORDER BY score DESC,r.price_minor,r.sku LIMIT 10
$$;
REVOKE ALL ON FUNCTION shop.search(text,vector,text,bigint,int,int) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION shop.search(text,vector,text,bigint,int,int) TO shop_reader;
COMMIT;
