#!/bin/bash
# Shared by the two PostgreSQL containers. Require one literal private IPv4 address.
check_peer() {
    local address=$1 octet
    [[ "$address" =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ ]] || return 1
    local a b c d
    IFS=. read -r a b c d <<< "$address"
    for octet in "$a" "$b" "$c" "$d"; do
        [[ "$octet" == 0 || "$octet" != 0* ]] && (( octet <= 255 )) || return 1
    done
    (( a == 10 || (a == 172 && b >= 16 && b <= 31) ||
       (a == 192 && b == 168) || (a == 100 && b >= 64 && b <= 127) ))
}

check_editor() {
    [[ "$EMERGENCY_LOGIN" =~ ^[a-z][a-z0-9_]{0,62}$ && "$RESOLVE_LIBRARY" =~ ^[a-zA-Z0-9_]{1,63}$ ]] || return 1
    case "$EMERGENCY_LOGIN" in
        "$POSTGRES_USER"|postgres|pg_*|dpm_*|resolve_panel_*|resolve_lib_*) return 1 ;;
    esac
    case "${RESOLVE_LIBRARY,,}" in postgres|template0|template1|replication|all) return 1 ;; esac
}

# Both the report and the final promotion use effective privileges in this library.
check_editor_access() {
    check_editor || return 1
    local ready
    ready=$("$@" psql -XAtqw -h /var/run/postgresql -U "$POSTGRES_USER" -d "$RESOLVE_LIBRARY" \
        -v ON_ERROR_STOP=1 -v editor="$EMERGENCY_LOGIN" <<'SQL'
BEGIN READ ONLY;
SET LOCAL search_path = pg_catalog;
SET LOCAL statement_timeout = '5s';
WITH objects AS (
    SELECT c.oid, c.relkind, c.relnamespace, c.relrowsecurity
    FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
    WHERE n.nspname !~ '^(pg_|information_schema$|dpm_backup$|resolve_library_access$)'
      AND c.relkind IN ('r','p','S') AND NOT c.relispartition
      AND NOT EXISTS (SELECT FROM pg_depend e WHERE e.classid='pg_class'::regclass
                      AND e.objid=c.oid AND e.deptype='e')
)
SELECT EXISTS (
    SELECT FROM pg_authid r, pg_database d
    WHERE r.rolname=:'editor' AND r.rolcanlogin AND NOT r.rolsuper
      AND r.rolpassword LIKE 'SCRAM-SHA-256$%' AND r.rolconnlimit <> 0
      AND (r.rolvaliduntil IS NULL OR r.rolvaliduntil > now())
      AND NOT r.rolreplication AND NOT r.rolcreaterole AND NOT r.rolcreatedb AND NOT r.rolbypassrls
      AND d.datname=current_database() AND d.datallowconn AND d.datconnlimit <> 0
      AND has_database_privilege(r.oid,d.oid,'CONNECT')
      AND EXISTS (SELECT FROM objects WHERE relkind IN ('r','p'))
      AND NOT EXISTS (
          SELECT FROM objects o WHERE NOT has_schema_privilege(r.oid,o.relnamespace,'USAGE')
          OR o.relrowsecurity OR NOT CASE WHEN o.relkind='S' THEN
              has_sequence_privilege(r.oid,o.oid,'USAGE,UPDATE')
          ELSE has_table_privilege(r.oid,o.oid,'SELECT')
           AND has_table_privilege(r.oid,o.oid,'INSERT')
           AND has_table_privilege(r.oid,o.oid,'UPDATE')
           AND has_table_privilege(r.oid,o.oid,'DELETE') END
      )
);
ROLLBACK;
SQL
    ) || return 1
    [[ "$ready" == t ]]
}

check_settings() {
    check_peer "$1" || { echo 'Set one private IPv4 address.' >&2; exit 2; }
    [[ "$PG_MAJOR" =~ ^(16|17|18)$ ]] || { echo 'Expected PostgreSQL 16, 17 or 18.' >&2; exit 2; }
    password=$(cat /run/secrets/replication_password)
    [[ "$password" =~ ^[0-9a-fA-F]{64}$ ]] || { echo 'Use a random 64-digit hex replication secret.' >&2; exit 2; }
}
