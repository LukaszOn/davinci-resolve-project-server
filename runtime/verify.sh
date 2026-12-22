#!/bin/bash
# Called for each native build before pushing it and again for the release.
set -euo pipefail
image=${1:?Pass the image reference}
major=${2:?Pass the PostgreSQL major version}
test "$(docker run --rm --network none --entrypoint bash "$image" -ec '
    test "$PG_MAJOR" = "$1"
    test -s /usr/share/doc/project-server/CVE-2026-6653.patch
    test "$(dpkg-query -W -f="\${Version}" libxml2)" = "2.12.7+dfsg+really2.9.14-2.1+deb13u3+dpm1"
    grep "/libxml2.so" /var/lib/dpkg/info/libxml2:*.md5sums | (cd / && md5sum --check --status)
    test -x /usr/local/bin/go-cron
    gosu postgres postgres --version
' bash "$major" | cut -d ' ' -f3 | cut -d . -f1)" = "$major"
# Keep the raw assessment visible. Only the exact backported package has a VEX statement.
trivy image --scanners vuln --severity CRITICAL --no-progress "$image"
trivy image --scanners vuln --severity CRITICAL --no-progress --exit-code 1 \
    --vex runtime/libxml2.openvex.json "$image"

id=$(docker run -d --network none -e POSTGRES_HOST_AUTH_METHOD=trust "$image")
trap 'docker rm -fv "$id" >/dev/null' EXIT
for n in {1..45}; do
    if docker exec "$id" pg_isready -qh 127.0.0.1; then break; fi
    sleep 1
done
test "$(docker exec "$id" psql -h 127.0.0.1 -U postgres -XAt -c \
    "SELECT xml_is_well_formed_document('<library/>') AND NOT xml_is_well_formed_document('<broken>')")" = t
docker exec "$id" pg_dump -U postgres -Fc postgres | docker exec -i "$id" pg_restore --file=/dev/null
