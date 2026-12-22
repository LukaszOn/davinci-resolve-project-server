#!/bin/bash
# This container never calls initdb, deletes a cluster or elects a writer.
set -euo pipefail
umask 077
source /opt/replication/check.sh
check_settings "$PRIMARY_VPN_IP"
port=${PRIMARY_PORT:-5432}
if [[ ! "$port" =~ ^[1-9][0-9]{0,4}$ ]] || ((port > 65535)); then
    echo 'Invalid primary port.' >&2
    exit 2
fi
store=/var/lib/postgresql/replica
[[ "$PGDATA" == "$store/db" ]] || exit 2
passfile=/run/replication/pgpass
printf '%s:%s:replication:dpm_replica:%s\n' "$PRIMARY_VPN_IP" "$port" "$password" > "$passfile"
unset password
chown postgres:postgres /run/replication "$passfile"
chmod 0600 "$passfile"
conn="host=$PRIMARY_VPN_IP port=$port user=dpm_replica passfile=$passfile require_auth=scram-sha-256 connect_timeout=8 application_name=dpm_standby"

# Only the explicitly selected new-pair workflow can seed an empty volume at startup.
if [[ "${1:-}" == bootstrap ]]; then
    if [[ -z "$(ls -A "$store")" ]]; then
        bash /opt/replication/standby.sh seed
    fi
    set -- serve
fi

case "${1:-}" in
    seed)
        if [[ -n "$(ls -A "$store")" ]]; then
            echo 'Refusing to overwrite an existing or partial replica. Use a new empty volume.' >&2
            exit 2
        fi
        install -d -o postgres -g postgres -m 0700 "$PGDATA"
        gosu postgres pg_basebackup --dbname="$conn" --pgdata="$PGDATA" --checkpoint=fast --wal-method=stream --slot=dpm_standby --no-password
        [[ "$(cat "$PGDATA/PG_VERSION")" == "$PG_MAJOR" ]] || { echo 'Version mismatch.' >&2; exit 2; }
        gosu postgres pg_verifybackup "$PGDATA"
        gosu postgres touch "$PGDATA/standby.signal"
        rm -f "$PGDATA/.dpm-primary" "$PGDATA/.dpm-return"
        touch "$store/verified"
        ;;
    serve)
        if [[ ! -f "$store/verified" || ! -f "$PGDATA/standby.signal" ||
              ! -f "$PGDATA/PG_VERSION" || "$(cat "$PGDATA/PG_VERSION")" != "$PG_MAJOR" ]]; then
            echo 'Missing verified standby, promoted cluster or incompatible version. Startup refused.' >&2
            exit 2
        fi
        exec gosu postgres postgres -D "$PGDATA" -c listen_addresses= -c hot_standby=on \
            -c archive_mode=off -c "restore_command=${RESTORE_WAL_COMMAND:-}" -c primary_slot_name=dpm_standby -c "primary_conninfo=$conn"
        ;;
    *) echo 'Use seed or serve.' >&2; exit 2 ;;
esac
