#!/bin/bash
# Wizard recovery only. Run in an isolated matching postgres image, never on a live server.
set -euo pipefail
umask 077
fail() { echo "$1" >&2; exit 2; }
[[ $# == 2 && $1 == --both-fenced && $2 == --verified-copy ]] ||
    fail 'Stop writes, isolate both servers and verify the offline writer copy first.'
[[ $EUID == 0 && ${PG_MAJOR:-} =~ ^(16|17|18)$ ]] || fail 'Use the matching PostgreSQL image.'
# Require separate input and output mounts, read-only media and no external network.
awk '$5=="/source" && $6 ~ /(^|,)ro(,|$)/ {a=1} $5=="/target" {b=1} END{exit !(a&&b)}' /proc/self/mountinfo ||
    fail 'Mount the writer snapshot read-only and a separate empty destination.'
[[ -z $(ls -A /target) && $(ls /sys/class/net) == lo ]] || fail 'Use an empty target and --network none.'
src=/source/db
[[ -d "$src" && ! -L "$src" && -f /source/verified && -f /source/promoted &&
   ! -L /source/promoted && ! -L /source/verified &&
   ! -e "$src/postmaster.pid" && ! -e "$src/standby.signal" && ! -e "$src/recovery.signal" &&
   ! -e "$src/.dpm-primary" ]] || fail 'Expected a stopped, promoted wizard volume.'
# Reject links, external tablespaces and special files. No user-supplied archive is unpacked.
special=$(find "$src" ! -type d ! -type f -print -quit)
[[ -z "$special" && $(cat "$src/PG_VERSION") == "$PG_MAJOR" && -z $(ls -A "$src/pg_tblspc") ]] ||
    fail 'Check versions, tablespaces and file types.'
read -r editor library extra < /source/promoted
if [[ -n "${DPM_RETURN_ID:-}" ]]; then
    [[ "$DPM_RETURN_ID" =~ ^return-[a-f0-9]{16}-primary$ && "$library" == "$DPM_LIBRARY" &&
       "$editor" == "$DPM_EDITOR" && -s /auth/password ]] || fail 'Wrong return package or missing backup credentials.'
fi
[[ "$editor" =~ ^[a-z][a-z0-9_]{0,62}$ && "$library" =~ ^[a-zA-Z0-9_]{1,63}$ && -z "$extra" ]] ||
    fail 'Unexpected promotion marker.'
clean() { LC_ALL=C pg_controldata "$1" | grep -Eq '^Database cluster state:[[:space:]]+shut down$'; }
clean "$src" || fail 'Source was not shut down cleanly.'
# A failed or partial copy cannot be opened by the regular primary entrypoint.
dst=/target/$PG_MAJOR/docker
install -d -m 0700 -o postgres -g postgres "$dst"
cp -a "$src/." "$dst/"
digest() { (cd "$1" && find . -type f -print0 | LC_ALL=C sort -z | xargs -0 -r sha256sum -- | sha256sum); }
original=$(digest "$src")
copied=$(digest "$dst")
[[ "$original" == "$copied" ]] || fail 'Copy mismatch.'
chown -R postgres:postgres "$dst"
chmod 0700 "$dst"
# Validate the copy offline and re-create the physical slot absent on the promoted standby.
sql() { gosu postgres psql -XAtqw -h /var/run/postgresql -U postgres -d postgres -v ON_ERROR_STOP=1 "$@"; }
stop() { gosu postgres pg_ctl -D "$dst" -m fast -w stop >/dev/null; }
options="-h '' -k /var/run/postgresql -c archive_mode=off -c primary_conninfo= -c restore_command="
gosu postgres pg_ctl -D "$dst" -o "$options" -w start >/dev/null
trap stop EXIT
ready=$(sql -v library="$library" -v editor="$editor" <<'SQL'
SET search_path = pg_catalog;
SELECT NOT pg_is_in_recovery()
    AND NOT EXISTS (SELECT FROM pg_replication_slots)
    AND NOT EXISTS (SELECT FROM pg_hba_file_rules WHERE error IS NOT NULL)
    AND EXISTS (SELECT FROM pg_roles WHERE rolname='dpm_replica' AND rolreplication AND rolcanlogin AND NOT rolsuper)
    AND EXISTS (SELECT FROM pg_roles WHERE rolname=:'editor' AND rolcanlogin AND NOT rolsuper)
    AND EXISTS (SELECT FROM pg_database WHERE datname=:'library' AND datallowconn);
SQL
)
[[ "$ready" == t ]] || fail 'Unexpected cluster, roles or slots.'
sql -c "SELECT pg_create_physical_replication_slot('dpm_standby',false)" >/dev/null
stop
trap - EXIT
if [[ -n "${DPM_RETURN_ID:-}" ]]; then
    # Verify the original service logins against this copy, without changing its HBA.
    hba=$(mktemp /tmp/return-hba.XXXXXX)
    printf 'local postgres all scram-sha-256\n' > "$hba"
    chown postgres:postgres "$hba"
    gosu postgres pg_ctl -D "$dst" -o "$options -c hba_file=$hba" -w start >/dev/null
    trap stop EXIT
    login() {
        [[ -s "$2" && ! -L "$2" ]] || fail 'Missing service credentials.'
        PGPASSWORD=$(cat "$2") PGREQUIREAUTH=scram-sha-256 \
            psql -XAtqw -h /var/run/postgresql -U "$1" -d postgres -c 'SELECT 1' >/dev/null ||
            fail 'Service credentials do not match this copy. Keep both servers isolated.'
    }
    login dpm_backup_reader /auth/password
    if [[ -d /panel-auth ]]; then
        agent=$(cat /panel-auth/agent-user)
        [[ "$agent" =~ ^[a-z][a-z0-9_]{0,62}$ && -s /panel-auth/session-key ]] || fail 'Incomplete panel credentials.'
        login "$agent" /panel-auth/agent-password
    fi
    stop
    trap - EXIT
fi
clean "$dst" || fail 'Destination did not stop cleanly.'
if [[ -n "${DPM_RETURN_ID:-}" ]]; then
    printf '%s\n' "$DPM_RETURN_ID" > "$dst/.dpm-return"
    chown postgres:postgres "$dst/.dpm-return"
fi
gosu postgres touch "$dst/.dpm-primary"
echo 'Verified copy. Both servers must remain isolated until administrator approval.'
