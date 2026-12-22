#!/bin/bash
# Copied into each generated host directory. Explicit commands only.
set -euo pipefail
umask 077
cd -- "$(dirname -- "$0")"
fail() { echo "$1" >&2; exit 2; }
[[ -f pair.id && ! -L pair.id ]] || fail 'Run this script from a generated deployment.'
id=$(cat pair.id)
[[ "$id" =~ ^[0-9a-f]{16}$ ]] || fail 'Invalid pair identifier.'
if [[ -f primary.env && ! -e standby.env ]]; then
    role=primary
    service=postgres
    files=(-f davinci-resolve-project-server.yml -f replication/primary.yml)
elif [[ -f standby.env && ! -e primary.env ]]; then
    role=standby
    service=standby
    files=(-f replication/standby.yml)
else
    fail 'Expected a separate directory for each host.'
fi
[[ ! -L "$role.env" ]] || fail 'Expected a local settings file.'
project="resolve-$id-$role"
[[ -z "${DOCKER_HOST:-}" && -z "${DOCKER_CONTEXT:-}" ]] || fail 'Use a local Docker host.'
local_docker() { env -i PATH="$PATH" HOME="$HOME" docker "$@"; }
[[ "$(local_docker context inspect --format '{{.Endpoints.docker.Host}}')" == unix://* ]] ||
    fail 'A local Docker socket is required.'
dc() { local_docker compose -p "$project" --env-file "$role.env" "${files[@]}" "$@"; }
dc config --quiet
cmd=${1:-help}
case "$role/$cmd" in
    primary/start)
        # Hosts with a restrictive extraction umask may remove container read access.
        for script in check.sh init-primary.sh status.sh; do
            [[ -f "replication/$script" && ! -L "replication/$script" ]] || fail 'Missing public script.'
            chmod 0644 "replication/$script"
        done
        dc up -d --wait --wait-timeout 120 postgres
        dc up -d pgbackups
        ;;
    standby/seed)
        [[ -f replication/status.sh && ! -L replication/status.sh ]] || fail 'Missing public script.'
        chmod 0644 replication/status.sh
        [[ -z "$(dc ps -q standby)" ]] || fail 'Standby service already running.'
        dc run --rm --no-deps -T standby seed
        dc up -d --wait --wait-timeout 120 standby
        ;;
    standby/start)
        dc run --rm --no-deps -T --entrypoint /bin/bash standby -ec '
            test -f "$PGDATA/standby.signal" && test -f "$PGDATA/../verified" && test ! -f "$PGDATA/../promoted"
        ' || fail 'Expected an initialized standby. Do not restart a promoted volume as a standby.'
        dc up -d --wait --wait-timeout 120 standby
        ;;
    */status)
        dc exec -T -u postgres "$service" sh /opt/replication/status.sh
        ;;
    standby/promote)
        shift
        dc exec -T standby bash /opt/replication/promote.sh "$@"
        ;;
    standby/writer)
        files=(-f replication/writer.yml)
        dc run --rm --no-deps -T --entrypoint /bin/bash standby -ec '
            test -f "$PGDATA/../promoted" && test ! -f "$PGDATA/standby.signal" &&
            test "$(cat "$PGDATA/../promoted")" = "$EMERGENCY_LOGIN $RESOLVE_LIBRARY"
        ' || fail 'Expected manual promotion and the approved login and library.'

        dc up -d --wait --wait-timeout 120 standby
        ;;
    */check)
        echo "OK $role"
        ;;
    *) fail 'Use check, start or status. On a new standby use seed once. See the administrator guide for failover.' ;;
esac
