#!/bin/bash
set -euo pipefail
umask 077
export PGHOST="${PGHOST:-db}" PGUSER=postgres PGDATABASE=shopping PGCONNECT_TIMEOUT=8
export RESTIC_CACHE_DIR=/tmp/cache RESTIC_PASSWORD_FILE=/run/secrets/restic
export GOMAXPROCS=2
: "${RESTIC_REPOSITORY:?Не задан репозиторий}"
if [[ $RESTIC_REPOSITORY == s3:https://* ]]; then
  AWS_ACCESS_KEY_ID=$(cat /run/secrets/access)
  AWS_SECRET_ACCESS_KEY=$(cat /run/secrets/private)
  export AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY
elif [[ $RESTIC_REPOSITORY != /tmp/drill ]]; then
  echo "Требуется хранилище S3 с HTTPS" >&2
  exit 2
fi
sql() { psql -X -qAt -v ON_ERROR_STOP=1 "$@"; }
backup() {
  restic backup --tag shopping --host shop-db --stdin-filename shopping.dump \
    --stdin-from-command -- pg_dump --format=custom --compress=0 --lock-wait-timeout=30s shopping
}
restore() {
  [[ ${CONFIRM_RESTORE:-} == "$PGHOST/shopping" && $PGHOST != db && $1 =~ ^[0-9a-f]{8,64}$ ]] ||
    { echo "Проверьте адрес новой базы и идентификатор снимка" >&2; exit 2; }
  [[ $(sql -c "SELECT to_regnamespace('shop') IS NULL AND NOT EXISTS (SELECT FROM pg_roles WHERE rolname LIKE 'shop_%') AND NOT EXISTS (SELECT FROM pg_tables WHERE schemaname='public')") == t ]] ||
    { echo "Нужен пустой отдельный экземпляр PostgreSQL" >&2; exit 3; }
  # Сначала проверяем весь архив. Не передаём частичный поток серверу.
  file=$(mktemp /tmp/restore.XXXXXXXX)
  trap 'rm -f -- "$file"' EXIT
  restic dump "$1" shopping.dump > "$file"
  pg_restore -l "$file" >/dev/null
  sql -1 <<'SQL'
CREATE ROLE shop_reader NOLOGIN;
CREATE ROLE shop_loader NOLOGIN;
CREATE ROLE shop_dispatch NOLOGIN;
CREATE ROLE shop_writer NOLOGIN;
CREATE ROLE shop_office NOLOGIN;
SQL
  pg_restore --exit-on-error --single-transaction --dbname=shopping "$file"
  sql -1 <<'SQL'
DELETE FROM shop.sessions;
UPDATE shop.deliveries SET state='failed',message='Требуется сверка после восстановления'
 WHERE state IN ('sending','queued');
SELECT version_num FROM alembic_version;
SELECT count(*) FROM shop.items;
SQL
}
fingerprint() {
  sql -c "SELECT md5(string_agg(row_to_json(i)::text,'|' ORDER BY store_id,version_id,sku)) FROM shop.items i"
}
case "${1:-}" in
  init) restic init ;;
  check) restic check --read-data ;;
  list) restic snapshots --tag shopping ;;
  retain) restic forget --host shop-db --tag shopping --keep-hourly 48 --keep-daily 14 --keep-weekly 8 --keep-monthly 6 --prune ;;
  backup|restore|drill)
    PGPASSWORD=$(cat /run/secrets/admin)
    export PGPASSWORD
    case "$1" in
      backup) backup ;;
      restore) restore "${2:-}" ;;
      drill)
        [[ $RESTIC_REPOSITORY == /tmp/drill && $PGHOST == db ]]
        restic init
        before=$(fingerprint)
        [[ -n $before ]]
        backup
        restic check --read-data
        id=$(restic snapshots --json | sed -n 's/.*"short_id":"\([0-9a-f]*\)".*/\1/p')
        export PGHOST=recovery-db CONFIRM_RESTORE=recovery-db/shopping
        restore "$id"
        [[ $(fingerprint) == "$before" ]]
        [[ $(sql -c "SELECT count(*) FROM shop.offers") == 6 ]]
        [[ $(sql -c "SELECT count(*) FROM pg_policies WHERE schemaname='shop'") -gt 0 ]]
        if (restore "$id"); then exit 4; fi
        echo "Состав каталога совпал. Политики доступа восстановлены. Перезапись отклонена."
        ;;
    esac ;;
  *) exit 2 ;;
esac
