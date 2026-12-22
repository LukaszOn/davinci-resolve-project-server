#!/bin/bash
set -euo pipefail
source /opt/replication/check.sh
for arg in "$@"; do
    if [[ "$arg" == max_slot_wal_keep_size=* && ! "$arg" =~ ^max_slot_wal_keep_size=[1-9][0-9]*(MB|GB)$ ]]; then
        echo 'Choose a finite slot limit in MB or GB.' >&2
        exit 2
    fi
done
check_settings "$STANDBY_VPN_IP"
[[ "$password" != "$(cat "$POSTGRES_PASSWORD_FILE")" ]] || { echo 'Use a distinct replication password.' >&2; exit 2; }
unset password
if [[ -n "${DPM_RETURN_ID:-}" ]]; then
    [[ -s "$PGDATA/PG_VERSION" && -f "$PGDATA/.dpm-primary" &&
        -f "$PGDATA/.dpm-return" && $(cat "$PGDATA/.dpm-return") == "$DPM_RETURN_ID" ]] ||
        { echo 'Missing or mismatched return volume. Initialization refused.' >&2; exit 2; }
fi
check_peer "$PRIMARY_VPN_IP" || { echo 'Bind to the private IPv4 address of the primary server.' >&2; exit 2; }
[[ "$PRIMARY_VPN_IP" != "$STANDBY_VPN_IP" && "$POSTGRES_USER" != dpm_replica ]] ||
    { echo 'Use distinct private IPv4 addresses and a separate administrator.' >&2; exit 2; }
if [[ -f "$PGDATA/PG_VERSION" && ! -f "$PGDATA/.dpm-primary" ]]; then
    echo 'Existing or incomplete cluster. This example requires a fresh primary.' >&2
    exit 2
fi
if [[ "${ENABLE_WAL_ARCHIVE:-0}" == 1 ]]; then
    gosu postgres test -w /wal-archive || { echo 'Archive storage is not writable.' >&2; exit 2; }
    set -- "$@" -c archive_mode=on -c 'archive_command=bash /opt/replication/archive.sh "%p" "%f"'
fi
exec docker-entrypoint.sh "$@"
