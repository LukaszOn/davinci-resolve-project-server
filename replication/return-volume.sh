#!/bin/bash
# New primary only. This command never starts a service or modifies the old volumes.
set -euo pipefail
umask 077
fail() { echo "$1" >&2; exit 2; }
[[ $# == 3 && $1 == --both-fenced && $2 == --verified-copy ]] ||
    fail 'Stop writes, isolate both servers and verify the writer copy first.'
[[ $3 == /* && $3 != *,* && -d "$3/db" && -f "$3/promoted" ]] ||
    fail 'Pass the absolute path of the offline writer copy.'
source_dir=$(realpath -- "$3")
[[ $source_dir != *,* && $source_dir != / ]] || fail 'Use a dedicated source folder.'
cd -- "$(dirname -- "$(realpath -- "$0")")"
[[ -z "${DOCKER_CONTEXT:-}" && -z "${DOCKER_HOST:-}" &&
   -z "${POSTGRES_DATA_DIR:-}" && -z "${COMPOSE_PROJECT_NAME:-}" ]] || fail 'Remove Docker and data path overrides.'
case "$(docker context inspect --format '{{.Endpoints.docker.Host}}')" in
    unix://*|npipe:////./pipe/dockerDesktopLinuxEngine) ;;
    *) fail 'Use the local Docker host.' ;;
esac
project=@project@
auth=@backup@
panel=@panel@
major=@major@
[[ "$project" =~ ^return-[a-f0-9]{16}-primary$ && "$major" =~ ^(16|17|18)$ ]] ||
    fail 'Use restore.sh from the generated return package.'
volume="${project}_return"
for file in compose.yml .env prepare-return.sh; do
    [[ -f "$file" && ! -L "$file" ]] || fail 'Use an intact return package.'
done
[[ "$(head -n 1 compose.yml)" == "name: $project" ]] || fail 'Wrong return project.'
docker volume inspect "$auth" >/dev/null || fail 'Restore the original backup-auth volume first.'
extras=()
if [[ -n "$panel" ]]; then
    extras+=(--mount "type=volume,source=$panel,target=/panel-auth,readonly")
    docker volume inspect "$panel" >/dev/null || fail 'Restore the original panel-secrets volume first.'
fi
existing=$(docker volume ls -q --filter "name=^$volume$")
[[ -z "$existing" ]] || fail 'Return volume already exists. Never reuse a previous destination.'
prepare="$PWD/prepare-return.sh"
if [[ "$OSTYPE" == msys* ]]; then
    source_dir=$(cygpath -m "$source_dir")
    prepare=$(cygpath -m "$prepare")
    export MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL='*'
fi
docker volume create "$volume" >/dev/null
docker run --rm --network none "${extras[@]}" \
    --mount "type=bind,source=$source_dir,target=/source,readonly" \
    --mount "type=volume,source=$volume,target=/target" \
    --mount "type=volume,source=$auth,target=/auth,readonly" \
    --mount "type=bind,source=$prepare,target=/prepare.sh,readonly" \
    -e DPM_RETURN_ID="$project" -e DPM_LIBRARY=@library@ -e DPM_EDITOR=@editor@ \
    --entrypoint bash "ghcr.io/lukaszon/davinci-project-manager-web:0.6.0-pg$major" /prepare.sh --both-fenced --verified-copy
