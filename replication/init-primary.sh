#!/bin/bash
# The official entrypoint may run or source this file. Keep changes in a subshell.
(
    set -euo pipefail
    source /opt/replication/check.sh
    check_settings "$STANDBY_VPN_IP"
    admin() { psql -Xqw -U "$POSTGRES_USER" -d postgres -v ON_ERROR_STOP=1 "$@"; }
    admin -c 'CREATE ROLE dpm_replica NOLOGIN REPLICATION NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS CONNECTION LIMIT 3'
    # psql derives the SCRAM verifier locally. No password in SQL, argv or WAL settings.
    printf '%s\n%s\n' "$password" "$password" | PGOPTIONS='-c password_encryption=scram-sha-256' admin -c '\password dpm_replica'
    unset password
    umask 077
    hba="$PGDATA/pg_hba.conf"
    {
        printf 'host replication dpm_replica %s/32 scram-sha-256\n' "$STANDBY_VPN_IP"
        printf '%s\n' 'host replication all all reject' 'host all dpm_replica all reject' \
            'local all dpm_replica reject' 'local replication dpm_replica reject'
        cat "$hba"
    } > "$hba.dpm"
    mv "$hba.dpm" "$hba"
    test "$(admin -Atc 'SELECT count(*) FROM pg_hba_file_rules WHERE error IS NOT NULL')" = 0
    admin -c 'ALTER ROLE dpm_replica LOGIN'
    admin -c "SELECT pg_create_physical_replication_slot('dpm_standby', false)"
    touch "$PGDATA/.dpm-primary"
)
