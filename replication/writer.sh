#!/bin/bash
# Only a manually promoted volume can be opened. No initdb or direct network exposure.
set -euo pipefail
umask 077
store=/var/lib/postgresql/replica
if [[ "$PGDATA" != "$store/db" || ! -f "$store/verified" || ! -f "$store/promoted" ||
      -e "$PGDATA/standby.signal" || -e "$PGDATA/recovery.signal" ||
      "$(cat "$PGDATA/PG_VERSION")" != "$PG_MAJOR" ]]; then
    echo 'No compatible, manually promoted volume. Startup refused.' >&2
    exit 2
fi
source /opt/replication/check.sh
check_editor && [[ "$(cat "$store/promoted")" == "$EMERGENCY_LOGIN $RESOLVE_LIBRARY" ]] ||
    { echo 'The approved editor or library differs.' >&2; exit 2; }
hba=/run/replication/pg_hba.conf
{
    printf 'local all all trust\n'
    printf 'host "%s" "%s" all scram-sha-256\n' "$RESOLVE_LIBRARY" "$EMERGENCY_LOGIN"
} > "$hba"
chown postgres:postgres /run/replication "$hba"
exec gosu postgres postgres -D "$PGDATA" -c "hba_file=$hba" -c "listen_addresses=*" \
    -c cluster_name=dpm_emergency -c archive_mode=off -c restore_command= -c primary_slot_name= -c primary_conninfo=
