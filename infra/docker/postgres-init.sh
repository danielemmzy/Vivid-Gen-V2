#!/bin/sh
# Least-privilege PostgreSQL bootstrap for the production-shaped runtime.
#
# Runs only on FIRST initialisation of an empty pgdata volume. Creates:
#   * admin     — the image superuser; bootstrap, backup/restore, marker writes.
#   * migrate   — non-superuser owner of the database and both schemas.
#   * app       — DML only in `core`; plus the minimum it needs on the auth
#                 schema for credits/email verification (schema USAGE and
#                 column-level SELECT/UPDATE on auth."user", applied after the
#                 auth migration creates the table).
#   * auth      — DML only in `auth` (no DDL, no core tables).
#
# PUBLIC is revoked everywhere. Runtime services therefore cannot create
# objects, read the other schema, or bypass RLS by owning tables.
set -eu

: "${POSTGRES_MIGRATE_USER:?POSTGRES_MIGRATE_USER is required}"
: "${POSTGRES_MIGRATE_PASSWORD:?POSTGRES_MIGRATE_PASSWORD is required}"
: "${POSTGRES_APP_USER:?POSTGRES_APP_USER is required}"
: "${POSTGRES_APP_PASSWORD:?POSTGRES_APP_PASSWORD is required}"
: "${POSTGRES_AUTH_USER:?POSTGRES_AUTH_USER is required}"
: "${POSTGRES_AUTH_PASSWORD:?POSTGRES_AUTH_PASSWORD is required}"

psql --set=ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  --set=migrate_user="$POSTGRES_MIGRATE_USER" \
  --set=migrate_password="$POSTGRES_MIGRATE_PASSWORD" \
  --set=app_user="$POSTGRES_APP_USER" \
  --set=app_password="$POSTGRES_APP_PASSWORD" \
  --set=auth_user="$POSTGRES_AUTH_USER" \
  --set=auth_password="$POSTGRES_AUTH_PASSWORD" <<'SQL'
SELECT format(
    'CREATE ROLE %I LOGIN PASSWORD %L NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION',
    :'migrate_user', :'migrate_password'
)
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'migrate_user')
\gexec

SELECT format(
    'CREATE ROLE %I LOGIN PASSWORD %L NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION',
    :'app_user', :'app_password'
)
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'app_user')
\gexec

SELECT format(
    'CREATE ROLE %I LOGIN PASSWORD %L NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION',
    :'auth_user', :'auth_password'
)
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'auth_user')
\gexec

-- Deterministically reset credentials/attributes even on a reused volume.
SELECT format(
    'ALTER ROLE %I WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD %L',
    :'migrate_user', :'migrate_password'
)
\gexec
SELECT format(
    'ALTER ROLE %I WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD %L',
    :'app_user', :'app_password'
)
\gexec
SELECT format(
    'ALTER ROLE %I WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD %L',
    :'auth_user', :'auth_password'
)
\gexec

-- The migration authority owns the database and both schemas. Runtime roles
-- receive scoped DML only.
SELECT format('ALTER DATABASE %I OWNER TO %I', current_database(), :'migrate_user')
\gexec
SELECT format('REVOKE ALL ON DATABASE %I FROM PUBLIC', current_database())
\gexec
SELECT format('REVOKE CREATE ON DATABASE %I FROM PUBLIC', current_database())
\gexec
SELECT format('GRANT CONNECT, TEMPORARY ON DATABASE %I TO %I', current_database(), :'app_user')
\gexec
SELECT format('GRANT CONNECT, TEMPORARY ON DATABASE %I TO %I', current_database(), :'auth_user')
\gexec

CREATE SCHEMA IF NOT EXISTS core AUTHORIZATION :"migrate_user";
CREATE SCHEMA IF NOT EXISTS auth AUTHORIZATION :"migrate_user";
ALTER SCHEMA core OWNER TO :"migrate_user";
ALTER SCHEMA auth OWNER TO :"migrate_user";
REVOKE ALL ON SCHEMA core, auth, public FROM PUBLIC;
REVOKE CREATE ON SCHEMA core, auth FROM :"app_user", :"auth_user";

GRANT USAGE ON SCHEMA core TO :"app_user";
GRANT USAGE ON SCHEMA auth TO :"auth_user";
-- The API reads auth."user".credits / emailVerified and adjusts credits, so it
-- needs USAGE here; the table-level column grants are applied after Prisma
-- creates the table (infra/scripts/deployment/grant-runtime-auth-access.sh).
GRANT USAGE ON SCHEMA auth TO :"app_user";

-- The migration verifier reads public.migration_target_marker; no runtime
-- service can write it.
GRANT USAGE ON SCHEMA public TO :"migrate_user";

ALTER DEFAULT PRIVILEGES FOR ROLE :"migrate_user" IN SCHEMA core
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO :"app_user";
ALTER DEFAULT PRIVILEGES FOR ROLE :"migrate_user" IN SCHEMA core
    GRANT USAGE, SELECT, UPDATE ON SEQUENCES TO :"app_user";
ALTER DEFAULT PRIVILEGES FOR ROLE :"migrate_user" IN SCHEMA auth
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO :"auth_user";
ALTER DEFAULT PRIVILEGES FOR ROLE :"migrate_user" IN SCHEMA auth
    GRANT USAGE, SELECT, UPDATE ON SEQUENCES TO :"auth_user";

-- Grant existing objects too (idempotent on a fresh or reused volume).
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA core TO :"app_user";
GRANT USAGE, SELECT, UPDATE ON ALL SEQUENCES IN SCHEMA core TO :"app_user";
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA auth TO :"auth_user";
GRANT USAGE, SELECT, UPDATE ON ALL SEQUENCES IN SCHEMA auth TO :"auth_user";
SQL
