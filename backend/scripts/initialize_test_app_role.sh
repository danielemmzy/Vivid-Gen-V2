#!/bin/sh
set -eu

: "${VIVIDGEN_TEST_APP_PASSWORD:?dedicated non-admin test application password is required}"

psql --set=ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  --set=app_password="$VIVIDGEN_TEST_APP_PASSWORD" <<'SQL'
SELECT format(
    'CREATE ROLE vividgen_app LOGIN PASSWORD %L NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION',
    :'app_password'
)
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'vividgen_app')
\gexec

GRANT CONNECT, CREATE, TEMPORARY ON DATABASE vividgen_p0_test TO vividgen_app;
CREATE SCHEMA IF NOT EXISTS core AUTHORIZATION vividgen_app;
CREATE SCHEMA IF NOT EXISTS auth AUTHORIZATION vividgen_app;
ALTER DEFAULT PRIVILEGES FOR ROLE vividgen_test IN SCHEMA core
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO vividgen_app;
ALTER DEFAULT PRIVILEGES FOR ROLE vividgen_test IN SCHEMA core
    GRANT USAGE, SELECT, UPDATE ON SEQUENCES TO vividgen_app;
SQL
