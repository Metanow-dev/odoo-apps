-- The application role (DEV-1808). Deployment SQL, not a migration: see builder-log §96.
--
-- efis_app is what the api, the worker and the signer connect as. It reads and writes rows
-- and nothing else. It owns no table, so it cannot ALTER TABLE ... DISABLE TRIGGER, DROP,
-- TRUNCATE or replace a function. It is not a superuser, so it cannot set
-- session_replication_role and skip the write-once triggers that way either. The migrator
-- (the bootstrap role, `efis` in compose.yml) keeps ownership of every object and stays the
-- only role that changes the schema.
--
-- Run it as the migrator, after Efis.Migrate, on every deploy (compose.yml's db-roles service does).
-- It is idempotent, and re-running it grants on tables a new migration added. It sets no
-- password: apply-app-role.sh does that from EFIS_POSTGRES_APP_PASSWORD, so no secret is in
-- this file. Plain SQL with no psql meta-commands, so the store tests can run it unchanged
-- (AppRoleTests).

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = 'efis_app') THEN
        CREATE ROLE efis_app LOGIN;
    END IF;
END
$$;

-- Asserted every run, so a role someone widened by hand is narrowed again.
ALTER ROLE efis_app WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS INHERIT;

DO $$
BEGIN
    EXECUTE format('GRANT CONNECT ON DATABASE %I TO efis_app', current_database());
END
$$;

-- Nobody but the owner creates objects in the schema. PostgreSQL 15 and later already
-- default to this; stating it keeps an older or hand-built database from differing.
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO efis_app;

-- Rows, not structure. No TRUNCATE (it skips row triggers), no REFERENCES, no TRIGGER.
-- UPDATE and DELETE are granted because sessions, queues and the like need them; the
-- fiscal tables refuse both in their own triggers (001, 002 and on), which a non-owner
-- cannot disable.
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO efis_app;
GRANT USAGE, SELECT, UPDATE ON ALL SEQUENCES IN SCHEMA public TO efis_app;
GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA public TO efis_app;

-- The migration journal is read (the api and the worker refuse to start on a schema they do
-- not expect) and never written by the application.
REVOKE INSERT, UPDATE, DELETE ON schema_migration FROM efis_app;

-- Tables a later migration creates, as the migrator, carry the same grants without waiting
-- for the next run of this file.
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO efis_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT, UPDATE ON SEQUENCES TO efis_app;
