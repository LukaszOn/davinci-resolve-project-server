#!/bin/bash
# New checkout in a temporary directory, using only randomly generated credentials.
set -euo pipefail
umask 077
root=$(cd "$(dirname "$0")/.." && pwd)
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
cd "$tmp"
mkdir replication
cp "$root"/replication/*.{sh,yml} replication/
cp "$root/davinci-resolve-project-server.yml" "$root/LICENSE" .
echo synthetic-private > replication/should-never-copy.txt
echo synthetic-private > .env
if bash replication/pair.sh en <<< $'127.0.0.1\n10.10.0.2' >/dev/null 2>&1; then exit 1; fi
if bash replication/pair.sh pl <<< $'10.10.0.1\n10.10.0.1' >/dev/null 2>&1; then exit 1; fi
if bash replication/pair.sh en <<< $'10.10.0.1\n10.10.0.2\n16\nstudio\npostgres' >/dev/null 2>&1; then exit 1; fi
inputs=$'10.10.0.1\n10.10.0.2\n16\nstudio\nfixture_editor'
bash replication/pair.sh pl <<< "$inputs" > prompts 2>&1
if bash replication/pair.sh en <<< "$inputs" > second 2>&1; then exit 1; fi
for role in primary standby; do
    (umask 022; tar -xzf "private/resolve-pair/$role.tar.gz")
    test -f "$role/server.sh"
    test ! -f "$role/.env"
    test ! -f "$role/replication/should-never-copy.txt"
    test -s "$role/$role.env"
    if [[ "$(uname -s)" == Linux ]]; then
        test "$(stat -c '%a' "private/resolve-pair/$role.tar.gz")" == 600
        test "$(stat -c '%a' "$role/$role.env")" == 600
        test "$(stat -c '%a' "$role")" == 700
        test "$(stat -c '%a' "$role/replication/check.sh")" == 644
    fi
done
cmp primary/pair.id standby/pair.id
value() { sed -n "s/^$2=//p" "$1/$1.env"; }
token=$(value primary REPLICATION_PASSWORD)
admin=$(value primary POSTGRES_PASSWORD)
[[ "$admin" =~ ^[0-9a-f]{64}$ && "$token" =~ ^[0-9a-f]{64}$ && "$admin" != "$token" ]]
[[ "$(value standby REPLICATION_PASSWORD)" == "$token" ]]
[[ -z "$(value standby POSTGRES_PASSWORD)" ]]
if grep -Eq '[a-f0-9]{64}' prompts second; then exit 1; fi
if grep -rqFf <(printf '%s\n' "$admin") standby; then exit 1; fi
if [[ "${1:-}" == --compose ]]; then
    bash primary/server.sh check
    bash standby/server.sh check
fi
echo 'Generated archives verified.'
