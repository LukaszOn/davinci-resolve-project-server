#!/bin/bash
# Run only in the trusted standby package on its Docker host. Never expose a control service.
set -euo pipefail
umask 077
script=$(realpath -- "$0")
cd -- "$(dirname -- "$script")"
die() { echo "$1" >&2; exit 2; }
for file in compose.yml writer.yml .env; do
    [[ -f "$file" && ! -L "$file" ]] || die 'Missing original standby package.'
done
[[ -z "${DOCKER_CONTEXT:-}" && -z "${DOCKER_HOST:-}" ]] || die 'Use a local Docker host.'
engine() {
    if [[ "$OSTYPE" == msys* ]]; then
        env -i PATH="$PATH" HOME="$HOME" USERPROFILE="$USERPROFILE" SystemRoot="$SYSTEMROOT" \
            APPDATA="$APPDATA" LOCALAPPDATA="$LOCALAPPDATA" MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL='*' docker "$@"
    else
        env -i PATH="$PATH" HOME="$HOME" docker "$@"
    fi
}
case "$(engine context inspect --format '{{.Endpoints.docker.Host}}')" in
    unix://*|npipe:////./pipe/dockerDesktopLinuxEngine) ;;
    *) die 'Select a local Docker socket.' ;;
esac
IFS= read -r line < compose.yml
[[ "$line" =~ ^name:\ ([a-z0-9][a-z0-9_-]{0,47}-standby)$ ]] || die 'Expected a Manager standby project.'
project=${BASH_REMATCH[1]}
[[ "$(head -n 1 writer.yml)" == "$line" ]] || die 'Writer belongs to another deployment.'
dc() { engine compose --env-file .env -p "$project" -f compose.yml "$@"; }
writer() {
    # Keep the original standby image available if the final check fails after building.
    printf 'services:\n  standby:\n    image: %s-emergency:local\n    pull_policy: never\n' "$project" |
        engine compose --env-file .env -p "$project" -f writer.yml -f - "$@"
}
# Bind approval to the local container, its data volume, files and replay position.
inspect_target() {
    local id volume state
    id=$(dc ps -q standby) || return 1
    [[ "$id" =~ ^[0-9a-f]{12,64}$ ]] || return 1
    volume=$(engine inspect --format '{{range .Mounts}}{{if eq .Destination "/var/lib/postgresql/replica"}}{{.Name}}{{end}}{{end}}' "$id") || return 1
    [[ "$volume" == "${project}_replica-store" ]] || return 1
    state=$(engine exec -i -u postgres "$id" bash -ec '
        test "$PGDATA" = /var/lib/postgresql/replica/db
        test -f "$PGDATA/standby.signal" && test -f "$PGDATA/../verified" || exit 1
        source /opt/replication/check.sh
        declare -F check_editor_access >/dev/null || { echo "Update the standby package and image first." >&2; exit 1; }
        check_editor_access || { echo "Check editor login and library write permissions." >&2; exit 1; }
        exec psql -XAtqw -h /var/run/postgresql -U "$POSTGRES_USER" -d postgres -v ON_ERROR_STOP=1
    ' <<'SQL'
BEGIN READ ONLY;
SET LOCAL search_path = pg_catalog;
SET LOCAL statement_timeout = '5s';
SELECT pg_last_wal_replay_lsn()
WHERE pg_is_in_recovery() AND NOT pg_is_wal_replay_paused()
  AND current_setting('primary_slot_name') = 'dpm_standby'
  AND NOT EXISTS (SELECT FROM pg_stat_wal_receiver)
  AND pg_last_wal_replay_lsn() >= pg_last_wal_receive_lsn();
ROLLBACK;
SQL
    ) || return 1
    [[ "$state" =~ ^[0-9A-F]+/[0-9A-F]+$ ]] || return 1
    target=$id
    signature=$( { printf '%s\n' "$project" "$id" "$volume" "$state" "$stamp"; sha256sum compose.yml writer.yml .env; } | sha256sum) || return 1
    signature=${signature:0:24}
}

blocked='Blocked. Check the project, editor login and write access, receiver and WAL replay. Never infer primary isolation from a network outage.'
if [[ "$#" == 1 && "$1" == check ]]; then
    stamp=$(date +%s)
    inspect_target || die "$blocked"
    printf 'DPM1|READY|%s|%s|%s\n' "$project" "$stamp" "$signature"
    exit 0
fi
[[ "$#" == 6 && "$1" == activate && "$2" == --primary-fenced && "$3" == --accept-possible-data-loss &&
   "$4" == "$project" && "$5" =~ ^[1-9][0-9]{9}$ && "$6" =~ ^[0-9a-f]{24}$ ]] ||
    die 'Start with check. Only the administrator may approve activation after isolating the primary.'
stamp=$5
verify() {
    local age
    age=$(( $(date +%s) - stamp ))
    (( age >= 0 && age <= 600 )) || die 'Expired check. Run check again.'
    inspect_target && [[ "$signature" == "$1" ]] || die "$blocked"
}
# Serialize switch attempts on this host. Build before the irreversible change.
mkdir .standby-operation || die 'Switch already in progress or interrupted. Inspect both hosts.'
trap 'rmdir .standby-operation' EXIT
verify "$6"
writer build standby >&2
verify "$6"
trap 'echo "Uncertain result. Keep the old primary isolated. Inspect the standby before further action." >&2' ERR
engine exec "$target" bash /opt/replication/promote.sh --primary-fenced --accept-possible-data-loss >&2
dc stop standby >&2
writer up -d --no-build --wait --wait-timeout 90 standby >&2
writer exec -T standby bash -ec '
    source /opt/replication/check.sh
    check_editor
    gosu postgres psql -XAtqw -h /var/run/postgresql -U "$POSTGRES_USER" -d postgres \
        -c "SELECT NOT pg_is_in_recovery()" | grep -qx t
    printf "DPM1|ACTIVE|%s|%s|%s|%s\n" "$1" "$2" "$EMERGENCY_LOGIN" "$RESOLVE_LIBRARY"
' _ "$project" "$signature"
