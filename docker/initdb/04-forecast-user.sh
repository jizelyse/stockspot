#!/bin/sh
# Creates a READ-ONLY database user for the forecast service (least privilege: SELECT only).
# Runs automatically on a brand-new database volume. On an existing volume, run it once by hand:
#   docker compose -f docker-compose.prod.yml exec db sh /docker-entrypoint-initdb.d/04-forecast-user.sh
set -eu
: "${FORECAST_DB_PASS:?FORECAST_DB_PASS must be set on the db container}"
DB="${MARIADB_DATABASE:-stockspot}"
mariadb -uroot -p"${MARIADB_ROOT_PASSWORD}" <<SQL
CREATE USER IF NOT EXISTS 'forecast_ro'@'%' IDENTIFIED BY '${FORECAST_DB_PASS}';
ALTER USER 'forecast_ro'@'%' IDENTIFIED BY '${FORECAST_DB_PASS}';
REVOKE ALL PRIVILEGES, GRANT OPTION FROM 'forecast_ro'@'%';
GRANT SELECT ON \`${DB}\`.* TO 'forecast_ro'@'%';
FLUSH PRIVILEGES;
SQL
echo "forecast_ro: SELECT-only user ready"
