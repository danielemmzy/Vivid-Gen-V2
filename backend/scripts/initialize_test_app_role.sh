#!/bin/sh
set -eu

: "${VIVIDGEN_TEST_APP_PASSWORD:?dedicated non-admin test application password is required}"
: "${VIVIDGEN_TEST_MIGRATE_PASSWORD:?dedicated non-superuser migration authority password is required}"

psql --set=ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  --set=app_password="$VIVIDGEN_TEST_APP_PASSWORD" \
  --set=migrate_password="$VIVIDGEN_TEST_MIGRATE_PASSWORD" <<'SQL'
SELECT format(
    'CREATE ROLE vividgen_migrate LOGIN PASSWORD %L NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION',
    :'migrate_password'
)
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'vividgen_migrate')
\gexec

SELECT format(
    'CREATE ROLE vividgen_app LOGIN PASSWORD %L NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION',
    :'app_password'
)
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'vividgen_app')
\gexec

-- Deterministically reset credentials/attributes even on reused test volumes.
ALTER ROLE vividgen_migrate WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION
    PASSWORD :'migrate_password';
ALTER ROLE vividgen_app WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION
    PASSWORD :'app_password';

-- The non-superuser migration role owns the database and both schemas.
-- The runtime application role only receives scoped DML, never DDL.
ALTER DATABASE vividgen_p0_test OWNER TO vividgen_migrate;
REVOKE ALL ON DATABASE vividgen_p0_test FROM PUBLIC;
REVOKE CREATE ON DATABASE vividgen_p0_test FROM vividgen_app;
GRANT CONNECT, TEMPORARY ON DATABASE vividgen_p0_test TO vividgen_app;

CREATE SCHEMA IF NOT EXISTS core AUTHORIZATION vividgen_migrate;
CREATE SCHEMA IF NOT EXISTS auth AUTHORIZATION vividgen_migrate;
ALTER SCHEMA core OWNER TO vividgen_migrate;
ALTER SCHEMA auth OWNER TO vividgen_migrate;
REVOKE ALL ON SCHEMA core, auth FROM PUBLIC;
REVOKE CREATE ON SCHEMA core, auth FROM vividgen_app;
GRANT USAGE ON SCHEMA core, auth TO vividgen_app;

ALTER DEFAULT PRIVILEGES FOR ROLE vividgen_migrate IN SCHEMA core
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO vividgen_app;
ALTER DEFAULT PRIVILEGES FOR ROLE vividgen_migrate IN SCHEMA core
    GRANT USAGE, SELECT, UPDATE ON SEQUENCES TO vividgen_app;
ALTER DEFAULT PRIVILEGES FOR ROLE vividgen_migrate IN SCHEMA auth
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO vividgen_app;
ALTER DEFAULT PRIVILEGES FOR ROLE vividgen_migrate IN SCHEMA auth
    GRANT USAGE, SELECT, UPDATE ON SEQUENCES TO vividgen_app;

-- Grant existing objects too (idempotent on a fresh or reused test volume).
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA core, auth TO vividgen_app;
GRANT USAGE, SELECT, UPDATE ON ALL SEQUENCES IN SCHEMA core, auth TO vividgen_app;
SQL
