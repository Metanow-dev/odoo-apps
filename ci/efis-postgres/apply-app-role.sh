#!/bin/sh
# Applies app-role.sql as the migrator and sets efis_app's password (DEV-1808).
# Runs in the one-shot db-roles service (compose.yml, DEV-2824), after migrate and before
# anything that connects as efis_app. PGHOST, PGUSER, PGPASSWORD and PGDATABASE name the
# migrator's connection; EFIS_POSTGRES_APP_PASSWORD is the application role's password.
set -eu

: "${EFIS_POSTGRES_APP_PASSWORD:?EFIS_POSTGRES_APP_PASSWORD is required: generated, at least 32 characters}"
if [ "${#EFIS_POSTGRES_APP_PASSWORD}" -lt 32 ]; then
	echo "EFIS_POSTGRES_APP_PASSWORD must be at least 32 characters (openssl rand -base64 32)." >&2
	exit 2
fi

psql -v ON_ERROR_STOP=1 --no-psqlrc -q -f "$(dirname "$0")/app-role.sql"

# The password is read from the environment inside psql (\getenv, psql 15 and later), never
# put on a command line that ps shows. :'app_password' quotes it as a literal. With the
# server default log_statement=none it is not logged; do not raise log_statement on this
# database while this runs.
psql -v ON_ERROR_STOP=1 --no-psqlrc -q <<'SQL'
\getenv app_password EFIS_POSTGRES_APP_PASSWORD
ALTER ROLE efis_app WITH PASSWORD :'app_password';
SQL

echo "efis_app is current: rows only, no ownership, no superuser."
