#!/bin/bash
# Linux hosts, including Unraid. Use trusted storage and an offline private key.
set -euo pipefail
umask 077
die() { echo "$1" >&2; exit 1; }
fingerprint() { sha256sum < "$1" | cut -d' ' -f1; }
encrypt() {
    openssl cms -encrypt -binary -stream -outform DER -aes-256-gcm -recip "$cert" \
        -keyopt rsa_padding_mode:oaep -keyopt rsa_oaep_md:sha256 -out "$1"
    test -s "$1"
}
decrypt() {
    openssl cms -decrypt -binary -inform DER -recip "$cert" -inkey "$key" -in "$1" -out "$2"
    test -s "$2"
}
valid_source() {
    [[ "$major" =~ ^(16|17|18)$ && "$admin" =~ ^[a-z][a-z0-9_]{0,62}$ && "$image" =~ ^sha256:[a-f0-9]{64}$ ]]
}
case "${1:-}" in
keys)
    [[ $# == 2 ]] || die 'keys NEW_PRIVATE_DIRECTORY'
    mkdir -m 700 -- "$2"
    MSYS2_ARG_CONV_EXCL=/CN= openssl req -x509 -newkey rsa:3072 -days 3650 -sha256 -subj '/CN=Resolve Recovery' \
        -keyout "$2/recovery.key" -out "$2/recovery.crt"
    echo 'Copy only recovery.crt to the source. Save this certificate SHA-256 separately:'
    fingerprint "$2/recovery.crt"
    ;;
save)
    [[ $# == 5 ]] || die 'save CONTAINER CERT CERT_SHA256 NEW_DIRECTORY'
    container=$2
    cert=$3
    dest=$5
    [[ "$container" =~ ^[a-zA-Z0-9][a-zA-Z0-9_.-]*$ && -z "${DOCKER_HOST:-}" ]] || die 'Use a local container.'
    [[ "$(docker context inspect --format '{{.Endpoints.docker.Host}}')" == unix://* ]] || die 'Use local Docker.'
    [[ "$4" =~ ^[a-f0-9]{64}$ && "$(fingerprint "$cert")" == "$4" ]] || die 'Wrong certificate.'
    [[ "$dest" == /* && ! -e "$dest" && ! -L "$dest" ]] || die 'Use a new absolute destination.'
    openssl x509 -in "$cert" -checkend 0 -noout >/dev/null
    read -r cid image < <(docker inspect --type container -f '{{.Id}} {{.Image}}' "$container")
    read -r major admin < <(docker exec "$cid" sh -ec 'echo "$PG_MAJOR ${POSTGRES_USER:-postgres}"')
    valid_source || die 'Unsupported PostgreSQL source.'
    mkdir -m 700 -- "$dest"
    docker exec -i -u postgres "$cid" bash -se <<'SAVE' | encrypt "$dest/cluster.cms"
set -euo pipefail
umask 077
cd /tmp
admin=${POSTGRES_USER:-postgres}
test "$(psql -XAtqw -U "$admin" -d postgres -c "SELECT NOT pg_is_in_recovery() AND
  NOT EXISTS (SELECT FROM pg_tablespace WHERE pg_tablespace_location(oid) <> '')
  AND current_setting('hba_file') = current_setting('data_directory') || '/pg_hba.conf'")" = t ||
  { echo 'Expected a primary with built-in storage and internal HBA.' >&2; exit 1; }
scratch=$(mktemp -d /tmp/resolve-save.XXXXXXXX)
trap 'rm -rf -- "$scratch"' EXIT
pg_basebackup -U "$admin" -D "$scratch" -X stream -w --manifest-checksums=SHA256
pg_verifybackup "$scratch" >&2
tar -C "$scratch" -cf - .
SAVE
    docker image save "$image" | encrypt "$dest/postgres.cms"
    cluster=$(fingerprint "$dest/cluster.cms")
    base=$(fingerprint "$dest/postgres.cms")
    printf 'v1 %s %s %s %s %s\n' "$major" "$admin" "$image" "$cluster" "$base" | encrypt "$dest/metadata.cms"
    sync -f "$dest"
    echo 'Encrypted set created. Rehearse recovery on an isolated host.'
    ;;
open)
    [[ $# == 4 ]] || die 'open ENCRYPTED_DIRECTORY KEYS_DIRECTORY NEW_PRIVATE_DIRECTORY'
    src=$2
    cert=$3/recovery.crt
    key=$3/recovery.key
    out=$4
    [[ -s "$src/metadata.cms" && -r "$key" && -r "$cert" ]] || die 'Missing archive or keys.'
    mkdir -m 700 -- "$out"
    decrypt "$src/metadata.cms" "$out/metadata.txt"
    read -r version major admin image cluster base < "$out/metadata.txt"
    [[ "$version" == v1 ]] && valid_source || die 'Invalid metadata.'
    [[ "$(fingerprint "$src/cluster.cms")" == "$cluster" && "$(fingerprint "$src/postgres.cms")" == "$base" ]] ||
        die 'Encrypted file damaged or mixed up.'
    decrypt "$src/cluster.cms" "$out/cluster.tar"
    decrypt "$src/postgres.cms" "$out/postgres.tar"
    cluster=$(fingerprint "$out/cluster.tar")
    base=$(fingerprint "$out/postgres.tar")
    printf '{"major":"%s","admin":"%s","image":"%s","cluster_sha256":"%s","image_sha256":"%s"}\n' \
        "$major" "$admin" "$image" "$cluster" "$base" > "$out/manifest.json"
    echo 'Decryption complete. Use the trusted recovery kit to restore offline.'
    ;;
*) die 'Use keys, save or open. Read the recovery guide first.' ;;
esac
