#!/bin/bash
# Manual operator action on the verified standby only. Network fencing is external.
set -euo pipefail
umask 077
store=/var/lib/postgresql/replica
if [[ "$#" != 2 || "$1" != "--primary-fenced" || "$2" != "--accept-possible-data-loss" ]]; then
    echo 'Stop. Isolate the old primary and review data loss with the administrator first.' >&2
    exit 2
fi
[[ "$PGDATA" == "$store/db" && -f "$store/verified" && -f "$PGDATA/standby.signal" ]] ||
    { echo 'No verified standby.' >&2; exit 2; }
admin() { gosu postgres psql -XAtqw -h /var/run/postgresql -U "$POSTGRES_USER" -d postgres -v ON_ERROR_STOP=1 "$@"; }
source /opt/replication/check.sh
check_editor_access gosu postgres || { echo 'Check editor login and library write permissions.' >&2; exit 2; }
result=$(admin <<'SQL'
SET search_path = pg_catalog;
SELECT CASE WHEN pg_is_in_recovery() AND NOT pg_is_wal_replay_paused()
        AND NOT EXISTS (SELECT FROM pg_stat_wal_receiver)
        AND pg_last_wal_replay_lsn() >= pg_last_wal_receive_lsn()
    THEN pg_promote(true, 60) ELSE false END;
SQL
)
if [[ "$result" != t || "$(admin -c 'SELECT pg_is_in_recovery()')" != f ]]; then
    echo 'Promotion not confirmed. Inspect both servers before any further action.' >&2
    exit 1
fi
printf '%s %s\n' "$EMERGENCY_LOGIN" "$RESOLVE_LIBRARY" > "$store/promoted"
echo 'Local promotion confirmed. The client port is still closed.'
