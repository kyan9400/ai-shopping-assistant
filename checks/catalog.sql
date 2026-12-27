-- Синтетические векторы проверяют механику ранжирования, не качество модели.
BEGIN;
SET LOCAL search_path=shop,public;
INSERT INTO stores(store_id,host,region) VALUES
 ('00000000-0000-4000-8000-000000000001','one.example','Москва'),
 ('00000000-0000-4000-8000-000000000002','two.example','Москва');
INSERT INTO versions(store_id,version_id,digest,received,rejected,approved,encoder)
 SELECT store_id,100,repeat('a',64),6,0,true,'demo' FROM stores;
UPDATE stores SET live_version=100;
CREATE TEMP TABLE sample(sku text,title text,ram integer,g integer,price int,stock int);
INSERT INTO sample VALUES
 ('А01','Север',32,1450,11490000,1),('А02','Вектор',32,1600,12000000,1),
 ('А03','Спектр',64,1500,12000100,1),('А04','Маяк',16,1280,9990000,1),
 ('А05','Орбита',32,1350,10990000,0),('А06','Искра',32,NULL,10490000,1);
INSERT INTO variants SELECT store_id,sku FROM stores CROSS JOIN sample;
INSERT INTO items(store_id,version_id,sku,title,category,ram_gb,weight_g,path,embedding)
 SELECT store_id,100,sku,title,'Ноутбуки',ram,g,'/p/'||right(sku,2),
 (ARRAY[1::real,CASE WHEN sku='А02' THEN 0::real ELSE 1::real END]||array_fill(0::real,ARRAY[382]))::vector
 FROM stores CROSS JOIN sample;
INSERT INTO offers SELECT store_id,sku,price+CASE WHEN host='one.example' THEN 0 ELSE 5000000 END,
 stock,now()-interval '1 minute' FROM stores CROSS JOIN sample;
DO $$
BEGIN
 BEGIN
 INSERT INTO versions(store_id,digest,received,rejected,approved,encoder)
 VALUES('00000000-0000-4000-8000-000000000001',repeat('b',64),100,3,true,'demo');
 RAISE EXCEPTION 'Не отклонены 3 процента';
 EXCEPTION WHEN check_violation THEN NULL; END;
END $$;
CREATE FUNCTION pg_temp.matching(q text,cap bigint DEFAULT 12000000) RETURNS text[] LANGUAGE sql AS $$
 SELECT array_agg(sku ORDER BY score DESC,sku) FROM shop.search(q,
 (ARRAY[1::real]||array_fill(0::real,ARRAY[383]))::vector,'demo',cap,32,1600)
$$;
SET LOCAL ROLE shop_reader;
DO $$ BEGIN
 ASSERT (SELECT count(*) FROM items)=0;
 PERFORM set_config('app.store','00000000-0000-4000-8000-000000000001',true);
 ASSERT (SELECT count(*) FROM items)=6;
 ASSERT pg_temp.matching('Север')=ARRAY['А01','А02'];
 ASSERT pg_temp.matching('')=ARRAY['А02','А01'];
 ASSERT pg_temp.matching('Север',11000000) IS NULL;
 BEGIN
 DELETE FROM items;
 RAISE EXCEPTION 'Разрешено удаление';
 EXCEPTION WHEN insufficient_privilege THEN NULL; END;
 BEGIN
 INSERT INTO events VALUES('00000000-0000-4000-8000-000000000002',gen_random_uuid(),gen_random_uuid(),'cart','A',now());
 RAISE EXCEPTION 'Чужой магазин';
 EXCEPTION WHEN insufficient_privilege THEN NULL; END;
END $$;
INSERT INTO events VALUES(current_setting('app.store')::uuid,'11111111-0000-4000-8000-000000000001',
 '22222222-0000-4000-8000-000000000001','cart','A',now()) ON CONFLICT DO NOTHING;
INSERT INTO events VALUES(current_setting('app.store')::uuid,'11111111-0000-4000-8000-000000000001',
 '22222222-0000-4000-8000-000000000001','cart','A',now()) ON CONFLICT DO NOTHING;
SET LOCAL ROLE shop_dispatch;
DO $$ BEGIN ASSERT (SELECT count(*) FROM outbox)=1; END $$;
SET LOCAL ROLE shop_loader;
DO $$ BEGIN
 ASSERT apply_offer('А01',11490000,0,now());
 ASSERT NOT apply_offer('А01',11490000,10,now()-interval '2 minutes');
 ASSERT apply_offer('А02',12100000,1,now());
END $$;
SET LOCAL ROLE shop_reader;
DO $$ BEGIN
 ASSERT pg_temp.matching('') IS NULL;
 PERFORM set_config('app.store','00000000-0000-4000-8000-000000000002',true);
 ASSERT (SELECT price_minor FROM offers WHERE sku='А01')=16490000;
END $$;
RESET ROLE;
UPDATE offers SET confirmed_at=now()-interval '16 minutes';
SET LOCAL ROLE shop_reader;
DO $$ BEGIN ASSERT pg_temp.matching('',20000000) IS NULL; END $$;
ROLLBACK;
SELECT current_setting('server_version'),extversion FROM pg_extension WHERE extname='vector';
