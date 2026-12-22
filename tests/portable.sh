#!/bin/bash
# Test only the envelope. Docker is a shell stub that emits random bytes.
set -euo pipefail
umask 077
script=$(cd "$(dirname "$0")/.." && pwd)/recovery/portable.sh
sandbox=$(mktemp -d)
trap 'rm -rf -- "$sandbox"' EXIT
cd "$sandbox"
unset DOCKER_HOST
openssl rand -hex 32 > phrase
openssl rand -out random-1 1784031
openssl rand -out random-2 500012
openssl() {
    case "$1 $2" in
      'req -x509') command openssl "$@" -passout file:phrase ;;
      'cms -decrypt') command openssl "$@" -passin file:phrase ;;
      *) command openssl "$@" ;;
    esac
}
docker() {
    case "$1 $2" in
      'context inspect') echo unix:///fixture ;;
      'inspect --type') printf 'fixture sha256:%064d\n' 0 ;;
      'exec fixture') echo '16 postgres' ;;
      'exec -i') cat random-1 ;;
      'image save') cat random-2 ;;
      *) exit 88 ;;
    esac
}
portable() ( source "$script" "$@" )
portable keys keys 2>/dev/null
cert=keys/recovery.crt
hash=$(sha256sum < "$cert" | cut -d' ' -f1)
! portable save fixture "$cert" wrong "$PWD/no" 2>/dev/null
test ! -d no
portable save fixture "$cert" "$hash" "$PWD/set"
portable open set keys output
cmp output/cluster.tar random-1
cmp output/postgres.tar random-2
test -s output/manifest.json
printf 'damage' >> set/cluster.cms
if portable open set keys invalid 2>/dev/null; then exit 1; fi
test ! -e invalid/manifest.json
echo 'Round trip passed. Damaged archive and wrong certificate rejected.'
