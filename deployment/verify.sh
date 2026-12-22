#!/bin/bash
# Isolated restore test.
set -euo pipefail
umask 077
trial() (
    set -euo pipefail
    local dir
    dir=$(mktemp -d /tmp/dpm-test.XXXXXXXX)
    chown postgres "$dir"
    cleanup() {
        gosu postgres pg_ctl -D "$dir/db" -m immediate -w stop >/dev/null 2>&1 || true
        case "$dir" in /tmp/dpm-test.????????) rm -rf -- "$dir" ;; esac
    }
    trap cleanup EXIT
    gosu postgres initdb -D "$dir/db" -U postgres --no-sync --auth-local=trust --auth-host=reject >/dev/null
    gosu postgres pg_ctl -D "$dir/db" -l "$dir/log" -o "-h '' -k $dir -F" -w start >/dev/null
    gosu postgres pg_restore -h "$dir" -U postgres -d postgres --single-transaction \
        --exit-on-error --no-owner --no-acl < "$1"
    gosu postgres psql -XAtqw -h "$dir" -U postgres -d postgres -c 'SELECT 1' >/dev/null
)
finished() {
    local state
    state=$(cat /status/state 2>/dev/null) || return 1
    [[ "$state" == complete || "$state" == failed ]]
}
declare -A failed_here
while sleep 10; do
    [[ ! -e /status/.source-conflict ]] || continue
    # The worker may have been recreated before the verifier.
    names=$(cat /status/.libraries 2>/dev/null) || names=$BACKUP_DATABASES
    [[ "$names" =~ ^[A-Za-z0-9_]{1,63}(,[A-Za-z0-9_]{1,63})*$ ]] || continue
    IFS=, read -ra databases <<< "$names"
    for db in "${databases[@]}"; do
        [[ "$db" =~ ^[A-Za-z0-9_]{1,63}$ ]] || exit 2
        record="/status/$db.checked"
        [[ -s "$record" ]] && finished || continue
        stamp=$(cat "$record" 2>/dev/null) || continue
        read -r when size store id hash extra <<< "$stamp"
        [[ "$store" =~ ^[a-f0-9]{32}$ && "$id" =~ ^[a-f0-9]{32}$ &&
           "$hash" =~ ^[a-f0-9]{64}$ && -z "$extra" ]] || continue
        result="/status/$db.restore"
        previous=$(cat "$result" 2>/dev/null || true)
        # A restart after increasing tmpfs or memory should retry a failed
        # archive once. Avoid a tight restore loop on a genuinely damaged file.
        [[ "$previous" != "$stamp restored" ]] || continue
        if [[ "$previous" == "$stamp failed" && "${failed_here[$db]:-}" == "$id" ]]; then continue; fi
        outcome=failed
        # Keep the same file open across checksum and restore, even during rotation.
        file="/backups/last/$db-checked.backup"
        export -f trial
        # A stale mount is retryable. Never cache it as a damaged archive.
        if [[ "$(cat /backups/.dpm-store 2>/dev/null)" != "$store" ]]; then
            [[ "$previous" != "$stamp location" ]] || continue
            outcome=location
        elif [[ -f "$file" && ! -L "$file" ]] &&
            bash -ec 'exec 8< "$1"
                sum=$(sha256sum < /proc/self/fd/8)
                [[ "${sum%% *}" == "$2" ]]
                trial /proc/self/fd/8' _ "$file" "$hash" >/dev/null 2>&1; then
            outcome=restored
        fi
        if [[ "$(cat "$record" 2>/dev/null)" == "$stamp" ]] && finished; then
            tmp=$(mktemp /status/.trial.XXXXXX)
            printf '%s %s\n' "$stamp" "$outcome" > "$tmp"
            chmod 644 "$tmp"
            mv "$tmp" "$result"
            if [[ "$outcome" == failed ]]; then failed_here[$db]=$id; fi
            echo "Archive restore test: $outcome"
        fi
    done
done
