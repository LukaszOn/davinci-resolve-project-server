#!/bin/sh
# Only this job needs the admin password.
set -eu
umask 077
export PGCONNECT_TIMEOUT=5 PGOPTIONS='-c search_path=pg_catalog,pg_temp -c lock_timeout=10s'
PGPASSWORD=$(cat /run/secrets/postgres_password)
export PGPASSWORD
admin() { psql -XAtqw -v ON_ERROR_STOP=1 "$@"; }

case "$BACKUP_DATABASES" in
    ''|,*|*,|*,,*|*[!a-zA-Z0-9_,]*) echo 'Invalid backup database list.' >&2; exit 2 ;;
esac
libraries=$(printf '%s' "$BACKUP_DATABASES" | tr ',' ' ')
for db in $libraries; do
    case "$(printf '%s' "$db" | tr '[:upper:]' '[:lower:]')" in postgres|template0|template1|replication|all) echo 'Choose a project library.' >&2; exit 2 ;; esac
    test "${#db}" -le 63
done
chown 10001:10001 /requests
chmod 0700 /requests
# A mistyped data path can point Compose at a fresh cluster. Never give it
# the existing backup login or let it rotate the previous cluster's archives.
system_id=$(admin -d postgres -c 'SELECT system_identifier FROM pg_control_system()')
case "$system_id" in ''|*[!0-9]*) echo 'Cannot identify the PostgreSQL cluster.' >&2; exit 1 ;; esac
if [ ! -e /auth/system-id ]; then
    tmp=$(mktemp /auth/.system.XXXXXX)
    printf '%s\n' "$system_id" > "$tmp"
    ln -T -- "$tmp" /auth/system-id
    rm -f -- "$tmp"
fi
if [ "$(cat /auth/system-id)" != "$system_id" ]; then
    touch /auth/.wrong-cluster
    echo 'Different PostgreSQL cluster. Check the project and data path. Keep the original backup-auth volume.' >&2
    exit 1
fi
rm -f /auth/.wrong-cluster
if [ ! -s /auth/password ]; then
    tmp=$(mktemp /auth/.new.XXXXXX)
    od -An -N32 -tx1 /dev/urandom | tr -d ' \n' > "$tmp"
    test "$(wc -c < "$tmp")" -eq 64
    mv "$tmp" /auth/password
fi
reader_password=$(cat /auth/password)
export reader_password
admin -d postgres <<'SQL' >/dev/null
BEGIN;
SELECT pg_advisory_xact_lock(912780042);
SET LOCAL password_encryption = 'scram-sha-256';
SELECT NOT EXISTS (SELECT FROM pg_roles WHERE rolname='dpm_backup_reader') AS fresh \gset
\if :fresh
\getenv pw reader_password
CREATE ROLE dpm_backup_reader LOGIN PASSWORD :'pw' NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
COMMENT ON ROLE dpm_backup_reader IS 'DPM backup reader v1';
\endif
DO $guard$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_authid WHERE rolname='dpm_backup_reader'
        AND shobj_description(oid, 'pg_authid')='DPM backup reader v1'
        AND rolcanlogin AND NOT (rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls)) THEN
        RAISE EXCEPTION 'Existing backup login is incompatible';
    END IF;
END $guard$;
COMMIT;
SQL
PGUSER=dpm_backup_reader PGPASSWORD="$reader_password" PGREQUIREAUTH=scram-sha-256 \
    psql -XAtqw -d postgres -c 'SELECT 1' >/dev/null
unset reader_password

# Revoke access to deselected libraries.
admin -d postgres -v names="$BACKUP_DATABASES" <<'SQL' >/dev/null
SELECT format('REVOKE %I FROM dpm_backup_reader', r.rolname)
FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.roleid
WHERE m.member='dpm_backup_reader'::regrole AND shobj_description(r.oid,'pg_authid')='DPM backup access v1'
  AND r.rolname NOT IN (SELECT 'dpm_dump_' || md5(db) FROM unnest(string_to_array(:'names', ',')) db)
\gexec
SQL

pending=$libraries
while [ -n "$pending" ]; do
    waiting=''
    for db in $pending; do
        exists=$(admin -d postgres -v lib="$db" <<'SQL'
SELECT EXISTS (SELECT FROM pg_database WHERE datname=:'lib' AND datallowconn AND NOT datistemplate);
SQL
)
        if [ "$exists" != t ]; then waiting="$waiting $db"; continue; fi
        admin -d "$db" <<'SQL' >/dev/null
BEGIN;
SELECT pg_advisory_xact_lock(912780041);
DO $setup$
DECLARE
    reader name := 'dpm_dump_' || md5(current_database());
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname=reader) THEN
        EXECUTE format('CREATE ROLE %I NOLOGIN', reader);
        EXECUTE format('COMMENT ON ROLE %I IS %L', reader, 'DPM backup access v1');
    END IF;
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname=reader AND NOT rolcanlogin
        AND shobj_description(oid,'pg_authid')='DPM backup access v1') THEN
        RAISE EXCEPTION 'Conflicting backup role';
    END IF;
    EXECUTE format('GRANT %I TO dpm_backup_reader', reader);
    EXECUTE format('GRANT CONNECT ON DATABASE %I TO %I', current_database(), reader);
    IF EXISTS (SELECT FROM pg_namespace WHERE nspname='dpm_backup' AND nspowner<>current_user::regrole) THEN
        RAISE EXCEPTION 'Unexpected backup schema owner';
    END IF;
END $setup$;
CREATE SCHEMA IF NOT EXISTS dpm_backup;
REVOKE ALL ON SCHEMA dpm_backup FROM PUBLIC;
SELECT format('REVOKE ALL ON SCHEMA dpm_backup FROM %I', rolname) FROM pg_roles
WHERE rolname ~ ('_lib_' || md5(current_database()) || '$') \gexec
CREATE OR REPLACE FUNCTION dpm_backup.prepare() RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $body$
DECLARE
    reader name := 'dpm_dump_' || md5(current_database());
    item record;
BEGIN
    FOR item IN SELECT nspname FROM pg_namespace
        WHERE nspname !~ '^(pg_|information_schema$|dpm_backup$)'
    LOOP
        EXECUTE format('GRANT USAGE ON SCHEMA %I TO %I', item.nspname, reader);
        EXECUTE format('GRANT SELECT ON ALL TABLES IN SCHEMA %I TO %I', item.nspname, reader);
        EXECUTE format('GRANT SELECT ON ALL SEQUENCES IN SCHEMA %I TO %I', item.nspname, reader);
    END LOOP;
    FOR item IN SELECT oid FROM pg_largeobject_metadata
        WHERE NOT EXISTS (SELECT FROM aclexplode(lomacl) a
            WHERE a.grantee=reader::regrole AND a.privilege_type='SELECT')
    LOOP
        EXECUTE format('GRANT SELECT ON LARGE OBJECT %s TO %I', item.oid, reader);
    END LOOP;
END $body$;
CREATE OR REPLACE FUNCTION dpm_backup.report_success() RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $body$
BEGIN
    EXECUTE format('ALTER DATABASE %I SET davinci_manager.last_backup_utc TO %L', current_database(),
        to_char(clock_timestamp() AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS"Z"'));
END $body$;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA dpm_backup FROM PUBLIC;
SELECT 'dpm_dump_' || md5(current_database()) AS grant_role \gset
GRANT USAGE ON SCHEMA dpm_backup TO :"grant_role";
GRANT EXECUTE ON FUNCTION dpm_backup.prepare(), dpm_backup.report_success() TO :"grant_role";
COMMIT;
SQL
        printf '%s\n' 'Backup access is ready.'
    done
    pending=$waiting
    if [ -n "$pending" ]; then sleep 5; fi
done
