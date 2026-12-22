#!/bin/bash
# Prepare two private deployments for new hosts. Never launch Docker here.
set -euo pipefail
set +x
umask 077
cd -- "$(dirname -- "$0")/.."
source replication/check.sh
lang=${1:-en}
say() { if [[ "$lang" == pl ]]; then printf '%s\n' "$2"; else printf '%s\n' "$1"; fi; }
fail() { say "$@" >&2; exit 2; }
ask() {
    say "$1" "$2" >&2
    IFS= read -r answer || exit 2
    printf -v "$3" '%s' "${answer:-${4:-}}"
}
random_hex() { od -An -N"$1" -tx1 /dev/urandom | tr -d ' \n'; }
[[ "$lang" == en || "$lang" == pl ]] || fail 'Use en or pl.' 'Wybierz en lub pl.'
out=private/resolve-pair
[[ ! -L private && ! -e "$out" && ! -L "$out" ]] ||
    fail 'Private output already exists or is a link. Use a fresh checkout.' 'Katalog prywatny już istnieje lub jest linkiem. Użyj nowej kopii projektu.'
say 'Two NEW hosts on an encrypted VPN. No running server will be changed.' 'Dwa NOWE serwery w szyfrowanym VPN. Kreator nie zmieni działających serwerów.'
ask 'Primary VPN IPv4' 'Adres IPv4 serwera głównego w VPN' primary
ask 'Standby VPN IPv4 as seen by PostgreSQL' 'Adres IPv4 repliki w VPN widoczny przez PostgreSQL' standby
check_peer "$primary" && check_peer "$standby" && [[ "$primary" != "$standby" ]] ||
    fail 'Use two different private VPN IPv4 addresses.' 'Podaj dwa różne prywatne adresy IPv4 w VPN.'
ask 'PostgreSQL major version 16, 17 or 18 [18]' 'Wersja PostgreSQL 16, 17 lub 18 [18]' version 18
[[ "$version" =~ ^(16|17|18)$ ]] || fail 'Unsupported version.' 'Nieobsługiwana wersja.'
ask 'Project library [studio]' 'Biblioteka projektów [studio]' RESOLVE_LIBRARY studio
ask 'Editor login for emergency use [studio_editor]' 'Login montażysty na wypadek awarii [studio_editor]' EMERGENCY_LOGIN studio_editor
POSTGRES_USER=postgres
check_editor || fail 'Invalid or reserved library or editor name.' 'Nieprawidłowa lub zastrzeżona nazwa biblioteki lub konta.'
instance=$(random_hex 8)
password=$(random_hex 32)
replication=$(random_hex 32)
[[ ${#instance} == 16 && ${#password} == 64 && ${#replication} == 64 && "$password" != "$replication" ]] || exit 1

mkdir -p private
mkdir "$out"
a=$out/primary
b=$out/standby
mkdir "$a" "$b" "$a/replication" "$b/replication"
install_file() {
    [[ -f "$1" && ! -L "$1" ]] || exit 1
    cp -- "$1" "$2/"
    # These are public sources. The database container reads them as postgres.
    chmod 0644 "$2/${1##*/}"
}
install_file davinci-resolve-project-server.yml "$a"
install_file LICENSE "$a"
install_file LICENSE "$b"
for f in primary.yml primary.sh init-primary.sh; do install_file "replication/$f" "$a/replication"; done
for f in standby.yml standby.sh promote.sh writer.yml writer.sh; do install_file "replication/$f" "$b/replication"; done
for host in "$a" "$b"; do
    install_file replication/server.sh "$host"
    for f in check.sh status.sh; do install_file "replication/$f" "$host/replication"; done
    printf '%s\n' "$instance" > "$host/pair.id"
done
shared() {
    printf 'POSTGRES_VERSION=%s\nPOSTGRES_USER=postgres\nRESOLVE_LIBRARY=%s\nREPLICATION_PASSWORD=%s\n' \
        "$version" "$RESOLVE_LIBRARY" "$replication"
}
{
    shared
    printf 'POSTGRES_PASSWORD=%s\nPOSTGRES_BIND_IP=%s\nSTANDBY_VPN_IP=%s\nSLOT_WAL_LIMIT=1GB\n' "$password" "$primary" "$standby"
} > "$a/primary.env"
{
    shared
    printf 'PRIMARY_VPN_IP=%s\nEMERGENCY_LOGIN=%s\n' "$primary" "$EMERGENCY_LOGIN"
} > "$b/standby.env"
for role in primary standby; do
    tar --numeric-owner --owner=0 --group=0 -czf "$out/$role.tar.gz" -C "$out" "$role"
done
say 'Created private/resolve-pair. Send only the matching archive to each host over a secure channel.' \
    'Gotowe w private/resolve-pair. Przenieś na każdy serwer wyłącznie jego archiwum bezpiecznym kanałem.'
say 'Both archives contain secrets. Never publish them.' 'Oba archiwa zawierają hasła. Nie publikuj ich.'
