"""Private, portable PostgreSQL recovery set. Requires Python 3.10+ and local Docker."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys

SAVE = r"""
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
pg_basebackup -U "$admin" -D "$scratch" -X stream --checkpoint=fast -w --manifest-checksums=SHA256
pg_verifybackup "$scratch" >&2
tar -C "$scratch" -cf - .
"""

RESTORE = r"""
set -euo pipefail
umask 077
test "$PG_MAJOR" = "$1"
test -z "$(ls -A /restore)"
printf 'incomplete\n' > /restore/.dpm-recovery
export PGDATA="/restore/$1/docker"
install -d -o postgres -g postgres -m 0700 "$PGDATA"
gosu postgres tar -C "$PGDATA" --no-same-owner -xf -
test "$(cat "$PGDATA/PG_VERSION")" = "$1"
test ! -e "$PGDATA/standby.signal"
test ! -e "$PGDATA/recovery.signal"
gosu postgres pg_verifybackup "$PGDATA"
gosu postgres pg_ctl -D "$PGDATA" -o "-c listen_addresses='' -c archive_mode=off -c restore_command='' -c primary_conninfo=''" -l /tmp/start.log -w -t 180 start
trap 'gosu postgres pg_ctl -D "$PGDATA" -m fast -w stop' EXIT
test "$(gosu postgres psql -XAtqw -U "$2" -d postgres -c 'SELECT NOT pg_is_in_recovery()')" = t
gosu postgres psql -XAtqw -U "$2" -d postgres -c "SELECT count(*) AS databases FROM pg_database WHERE NOT datistemplate" | grep -Eq '^[1-9][0-9]*$'
gosu postgres pg_ctl -D "$PGDATA" -m fast -w stop
trap - EXIT
printf '%s %s %s %s\n' "$3" "$4" "$1" "$2" > /restore/.dpm-verified
mv /restore/.dpm-verified /restore/.dpm-recovery
"""


def docker(*args, **kwargs):
    return subprocess.run(["docker", *args], check=True, **kwargs)


def output(*args):
    return docker(*args, stdout=subprocess.PIPE, text=True).stdout.strip()


def require(ok, message):
    if not ok:
        raise SystemExit(message)


def digest(stream):
    h = hashlib.sha256()
    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
        h.update(chunk)
    stream.seek(0)
    return h.hexdigest()


def save_stream(path, *args):
    with path.open("x+b") as output_file:
        docker(*args, stdout=output_file)
        os.fsync(output_file.fileno())
        output_file.seek(0)
        return digest(output_file)


def save(folder, container, offline):
    require(not folder.is_relative_to(Path(__file__).resolve().parents[1]),
            "Choose protected storage outside this checkout.")
    require(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", container), "Invalid container.")
    info = output("inspect", "--type", "container", "-f", "{{.Id}} {{.Image}}", container).split()
    cid, image = info
    major, admin = output("exec", cid, "sh", "-ec",
                          'echo "$PG_MAJOR ${POSTGRES_USER:-postgres}"').split()
    require(major in ("16", "17", "18") and re.fullmatch("[a-z][a-z0-9_]{0,62}", admin),
            "Use a supported PostgreSQL image and administrator.")
    folder.mkdir(mode=0o700, exist_ok=False)
    checksum = save_stream(folder / "cluster.tar", "exec", "-u", "postgres", cid, "bash", "-ec", SAVE)
    meta = dict(major=major, admin=admin, image=image, cluster_sha256=checksum)
    if offline:
        meta["image_sha256"] = save_stream(folder / "postgres.tar", "image", "save", image)
    shutil.copyfile(__file__, folder / "recover.py")
    pending = folder / ".manifest.partial"
    with pending.open("x", encoding="utf-8") as f:
        json.dump(meta, f, indent=2)
        f.flush()
        os.fsync(f.fileno())
    pending.replace(folder / "manifest.json")
    print("Verified backup saved. Protect the entire directory and rehearse a restore.")


def restore(folder, load_image):
    manifest = folder / "manifest.json"
    require(manifest.is_file() and manifest.stat().st_size <= 16384, "Missing or invalid manifest.")
    meta = json.loads(manifest.read_text(encoding="utf-8"))
    require(isinstance(meta, dict) and all(isinstance(meta.get(key), str) for key in
            ("major", "image", "admin", "cluster_sha256")), "Invalid or incomplete manifest.")
    major, image, admin = meta["major"], meta["image"], meta["admin"]
    require(major in ("16", "17", "18") and re.fullmatch("sha256:[a-f0-9]{64}", image)
            and re.fullmatch("[a-z][a-z0-9_]{0,62}", admin)
            and re.fullmatch("[a-f0-9]{64}", meta["cluster_sha256"]), "Invalid manifest.")
    # Pass Docker the same open files we checked, even if a path is replaced.
    with (folder / "cluster.tar").open("rb") as f:
        require(digest(f) == meta["cluster_sha256"], "Damaged backup. No volume created.")
        if load_image:
            with (folder / "postgres.tar").open("rb") as cache:
                require(digest(cache) == meta.get("image_sha256"), "Damaged image. No volume created.")
                docker("image", "load", stdin=cache)
        require(output("image", "inspect", "-f", "{{.Id}}", image) == image,
                "Load the original image on this host first.")
        volume = "resolve-recovered-" + secrets.token_hex(10)
        docker("volume", "create", volume)
        docker("run", "--rm", "-i", "--network", "none", "--pull", "never",
               "--mount", "type=volume,src=" + volume + ",dst=/restore,volume-nocopy",
               "--entrypoint", "bash", image, "-ec", RESTORE, "bash", major, admin, volume, image, stdin=f)
    print("Offline start verified. Database stopped. No client ports published.")
    print("RECOVERED_VOLUME=" + volume)
    print("RECOVERED_IMAGE=" + image)
    print("POSTGRES_VERSION=" + major)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="action", required=True)
    backup = modes.add_parser("save")
    backup.add_argument("container")
    backup.add_argument("directory", type=Path)
    backup.add_argument("--offline", action="store_true")
    recovery = modes.add_parser("restore")
    recovery.add_argument("directory", type=Path)
    recovery.add_argument("--load-image", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    require(not os.getenv("DOCKER_HOST") and output("context", "inspect", "--format",
            "{{.Endpoints.docker.Host}}").startswith(("unix://", "npipe://")), "Use local Docker.")
    folder = args.directory.resolve()
    if args.action == "save":
        save(folder, args.container, args.offline)
    else:
        restore(folder, args.load_image)


if __name__ == "__main__":
    try:
        main()
    except (OSError, KeyError, ValueError, subprocess.CalledProcessError):
        sys.exit("Recovery step failed. Keep the original data. Do not use partial output.")
