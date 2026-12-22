#!/bin/sh
# This runs only on initialization of a fresh dedicated PostgreSQL volume.
set -eu
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" --set=runtime_password="$PRP_RUNTIME_PASSWORD" <<'SQL'
CREATE ROLE prp_runtime LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS PASSWORD :'runtime_password';
REVOKE ALL ON DATABASE prp_enterprise FROM PUBLIC;
GRANT CONNECT ON DATABASE prp_enterprise TO prp_runtime;
SQL
