# Same Debian, ICU and PGDATA layout as the upstream PostgreSQL images.
ARG POSTGRES_IMAGE=postgres:18-trixie@sha256:5bf055c7e002b432aea71501b03b09c53097f68e4456a87529efb48637fae579
FROM golang:1.27-trixie@sha256:9e90ede802d84ae4c908cea5ebd9751386bd5c925d94e51c45b38844341e4e50 AS tools
ENV CGO_ENABLED=0 GOTOOLCHAIN=local
RUN go install -trimpath -ldflags="-s -w" github.com/prodrigestivill/go-cron@v0.0.11 && \
    go install -trimpath -ldflags="-s -w" github.com/tianon/gosu@v0.0.0-20261025094355-29b939aa5bd4
RUN mkdir /licenses && cp /usr/local/go/LICENSE /licenses/Go && \
    cd /go/pkg/mod && for mod in github.com/prodrigestivill/go-cron github.com/robfig/cron/v3 \
        github.com/tianon/gosu github.com/moby/sys/user golang.org/x/sys; do \
      cp "$mod"@*/LICENSE "/licenses/${mod##*/}" || exit 1; \
    done

FROM debian:trixie-slim@sha256:faa19aad47c2bab02ff384beff2e98af8a452d6a089015a639b502e123d48979 AS xml
WORKDIR /build
RUN sed -i 's/^Types: deb$/Types: deb deb-src/' /etc/apt/sources.list.d/debian.sources && \
    apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates curl build-essential dpkg-dev debhelper pkg-config liblzma-dev zlib1g-dev rename
# Ubuntu backported upstream commit 463bbeeca1805b5c4828f50d0fefc4eebaf620df
# to the same 2.9.14 code base. Apply just that patch to Debian sources.
RUN curl -fsSL --retry 3 'https://mirrors.edge.kernel.org/ubuntu/pool/main/libx/libxml2/libxml2_2.9.14%2Bdfsg-1.3ubuntu3.10.debian.tar.xz' -o ubuntu.tar.xz && \
    echo 'd2d821830eb60edbcfcbe30e2827420e9e439e98c85c812352969cdda764d60b  ubuntu.tar.xz' | sha256sum -c - && \
    tar -xOf ubuntu.tar.xz debian/patches/CVE-2026-6653.patch > fix.patch
RUN apt-get source libxml2=2.12.7+dfsg+really2.9.14-2.1+deb13u3 && \
    cd libxml2-*/ && patch -p1 --batch --forward --fuzz=0 < ../fix.patch && \
    patch -p1 --batch --reverse --dry-run --fuzz=0 < ../fix.patch && \
    sed -i '1s/) /+dpm1) /' debian/changelog && \
    DEB_BUILD_OPTIONS=parallel=4 dpkg-buildpackage -B -Pnopython -us -uc && \
    make -C builddir/main testrecurse && builddir/main/testrecurse && \
    cp ../libxml2_*_*.deb /libxml2.deb

FROM ${POSTGRES_IMAGE}
RUN --mount=type=bind,from=xml,source=/libxml2.deb,target=/tmp/libxml2.deb \
    test "$(dpkg-query -W -f='${Version}' libxml2)" = '2.12.7+dfsg+really2.9.14-2.1+deb13u3' && \
    dpkg -i /tmp/libxml2.deb && \
    # The upstream package reuses the same date and length for the new checksum list.
    # Give both files a distinct mtime so Docker's layer export includes both changes.
    touch /var/lib/dpkg/info/libxml2:*.md5sums /usr/lib/*/libxml2.so.2.9.14
COPY --from=tools /licenses/ /usr/share/doc/project-server/licenses/
COPY --from=xml /build/fix.patch /usr/share/doc/project-server/CVE-2026-6653.patch
COPY --from=tools /go/bin/gosu /go/bin/go-cron /usr/local/bin/
RUN gosu postgres postgres --version
