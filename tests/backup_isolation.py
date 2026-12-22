"""Test partial backup, restore and recovery without host ports or real library data."""
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import tempfile
import time


def run(folder):
    project = "trialcopies" + secrets.token_hex(7)
    secret = secrets.token_hex(32)
    env = {k: v for k, v in os.environ.items() if not k.startswith(
        ("POSTGRES_", "BACKUP_", "DOCKER_", "COMPOSE_", "PG", "RESTORE_", "RESOLVE_", "PANEL_"))}
    env.update(POSTGRES_PASSWORD=secret, POSTGRES_VERSION="18", COMPOSE_PROFILES="verify",
               BACKUP_DATABASES="sound,studio", BACKUP_SCHEDULE="30 2 * * *", TZ="UTC")

    def docker(*args, fail=False):
        result = subprocess.run(["docker", *args], env=env, cwd=folder, stdin=subprocess.DEVNULL,
                                timeout=150, capture_output=True, encoding="utf-8", errors="replace")
        if bool(result.returncode) != fail:
            raise RuntimeError("Unexpected Docker result: " + result.stderr[-400:].replace(secret, "[redacted]"))
        return result.stdout.strip()

    def dc(*args, **kwargs):
        return docker("compose", "-p", project, *args, **kwargs)

    def sql(query, db="postgres"):
        return dc("exec", "-T", "postgres", "psql", "-XAtqw", "-U", "postgres", "-d", db,
                  "-v", "ON_ERROR_STOP=1", "-c", query)

    def worker(*args, **kwargs):
        return dc("exec", "-T", "pgbackups", *args, **kwargs)

    def wait(check):
        for _ in range(60):
            if check():
                return
            time.sleep(2)
        raise TimeoutError("Timed out waiting for backup access or an isolated restore")

    def rotated():
        return worker("sh", "-ec", "sha256sum /backups/*/studio-latest.backup")

    def copy(partial):
        worker("/backup.sh", fail=partial)
        expected = "sound access\nstudio ok" if partial else "sound ok\nstudio ok"
        if worker("cat", "/status/results") != expected:
            raise RuntimeError("Incorrect per-library report")
        if worker("cat", "/status/state") != ("failed" if partial else "complete"):
            raise RuntimeError("Incorrect aggregate state")
        record = worker("cat", "/status/studio.checked")
        wait(lambda: worker("sh", "-c", "cat /status/studio.restore 2>/dev/null || true") == record + " restored")
        digest = worker("sha256sum", "/backups/last/studio-checked.backup").split()[0]
        fields = record.split()
        if len(fields) != 5 or fields[4] != digest:
            raise RuntimeError("Archive identity mismatch")
        links = rotated().splitlines()
        if len(links) != 4 or any(line.split()[0] != digest for line in links):
            raise RuntimeError("Backup rotation does not match the checked archive")
        return digest

    if not docker("context", "inspect", "--format", "{{.Endpoints.docker.Host}}").startswith(("unix://", "npipe://")):
        raise RuntimeError("Use a local Docker host")
    for kind in ("container", "network", "volume"):
        if docker(kind, "ls", "-q", "--filter", "name=" + project):
            raise RuntimeError("Test project already exists")
    shutil.copyfile(Path(__file__).resolve().parents[1] / "davinci-resolve-project-server.yml", folder / "compose.yml")
    (folder / "compose.override.yml").write_text(
        "services:\n  postgres:\n    ports: !reset []\nnetworks:\n  default:\n    internal: true\n"
        "volumes:\n  replacement: {}\n  alternate: {}\n  backups:\n    driver: local\n    driver_opts:\n"
        "      type: tmpfs\n      device: tmpfs\n      o: size=16m\n", encoding="ascii")
    model = json.loads(dc("config", "--format", "json"))
    if (model["name"] != project or not model["networks"]["default"]["internal"] or
            any(s.get("ports") for s in model["services"].values()) or
            any(v["type"] != "volume" for s in model["services"].values() for v in s.get("volumes", []))):
        raise RuntimeError("Expected disposable volumes and an isolated network")
    try:
        dc("up", "-d", "--wait", "postgres")
        sql("CREATE DATABASE studio")
        sql("CREATE TABLE edits(n int); INSERT INTO edits VALUES (1)", "studio")
        dc("up", "-d", "pgbackups", "backup-verify")
        wait(lambda: sql("SELECT to_regprocedure('dpm_backup.prepare()') IS NOT NULL", "studio") == "t")
        worker("bash", "-ec", """
            for dir in last daily weekly monthly; do
                mkdir -p "/backups/$dir"
                touch -d 2000-01-01 "/backups/$dir/studio-2000-personal.backup"
            done
        """)
        first = copy(True)
        worker("bash", "-ec", """
            ledger=/status/.owned/$(cat /backups/.dpm-store)/studio/last
            touch -d 2000-01-01 "$ledger"/[0-9]*
        """)
        older_id = worker("cat", "/status/studio.checked").split()[3]
        sql("CREATE DATABASE sound")
        sql("CREATE TABLE edits(n int)", "sound")
        wait(lambda: sql("SELECT to_regprocedure('dpm_backup.prepare()') IS NOT NULL", "sound") == "t")
        sql("INSERT INTO edits VALUES (2)", "studio")
        second = copy(False)
        worker("bash", "-ec", """
            for dir in last daily weekly monthly; do
                test -f "/backups/$dir/studio-2000-personal.backup"
            done
            test -z "$(find /backups/last -name "studio-*-$1.backup")"
        """, "check", older_id)
        last_sound = worker("sha256sum", "/backups/last/sound-checked.backup")
        # A schema change on the first library must not block a healthy second one.
        dc("exec", "-d", "-T", "postgres", "psql", "-XAtqw", "-U", "postgres", "-d", "sound", "-c",
           "BEGIN; LOCK TABLE edits IN ACCESS EXCLUSIVE MODE; SELECT pg_sleep(90); ROLLBACK")
        wait(lambda: sql("SELECT EXISTS(SELECT FROM pg_locks WHERE relation='edits'::regclass "
                         "AND mode='AccessExclusiveLock' AND granted)", "sound") == "t")
        worker("/backup.sh", fail=True)
        if worker("cat", "/status/results") != "sound busy\nstudio ok":
            raise RuntimeError("The second library did not complete during a lock")
        # End only the parent script while its child waits. An overlapping job must
        # stay out, then the scheduler must recover without a container restart.
        worker("bash", "-ec", """
            /backup.sh >/tmp/test-run 2>&1 & job=$!
            sleep 0.6
            kill -9 "$job"
            wait "$job" 2>/dev/null || true
            /backup.sh >/tmp/test-overlap 2>&1 && exit 1 || test "$?" -eq 75
        """)
        wait(lambda: worker("cat", "/status/state") == "failed")
        sql("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname='sound' "
            "AND query LIKE 'BEGIN; LOCK TABLE edits IN ACCESS EXCLUSIVE MODE; SELECT pg_sleep(90)%'")
        sql("DROP DATABASE sound")
        sql("INSERT INTO edits VALUES (3)", "studio")
        third = copy(True)
        if len({first, second, third}) != 3 or last_sound != worker("sha256sum", "/backups/last/sound-checked.backup"):
            raise RuntimeError("Archive was not retained or did not advance")
        # A tiny RAM disk makes a full backup destination safe to exercise in CI.
        worker("sh", "-ec", '[ "$(stat -f -c %T /backups)" = tmpfs ]')
        sql("INSERT INTO edits VALUES (4)", "studio")
        checked = worker("cat", "/status/studio.checked")
        before = rotated()
        worker("dd", "if=/dev/zero", "of=/backups/.trial-full", "bs=65536", "count=300", fail=True)
        worker("/backup.sh", fail=True)
        status = worker("cat", "/status/state")
        report = worker("cat", "/status/results")
        if worker("sha256sum", "/backups/last/studio-checked.backup").split()[0] != third:
            raise RuntimeError("Full destination damaged the last good archive")
        if rotated() != before:
            raise RuntimeError("Failed write replaced a rotated copy")
        if worker("cat", "/status/studio.checked") != checked:
            raise RuntimeError("Full destination changed the last success marker")
        if status != "failed" or report != "sound access\nstudio dump":
            raise RuntimeError(f"Incorrect full destination report: {status!r} {report!r}")
        worker("rm", "/backups/.trial-full")
        if copy(True) == third:
            raise RuntimeError("Backup did not recover after making space")
        worker("rm", "/backups/last/studio-checked.backup")
        wait(lambda: worker("sh", "-c", "test -f /status/studio.missing && echo yes || true") == "yes")
        worker("test", "!", "-e", "/status/studio.checked")
        copy(True)
        worker("test", "!", "-e", "/status/studio.missing")
        # A fresh database with the same name must not take over a previous
        # library's archives, even after the access installer has run again.
        sql("CREATE DATABASE sound")
        dc("start", "backup-setup")
        if docker("wait", dc("ps", "-aq", "backup-setup")) != "0":
            raise RuntimeError("Backup access installer failed")
        before = worker("cat", "/status/studio.checked")
        worker("/backup.sh", fail=True)
        if (worker("cat", "/status/results") != "sound replaced\nstudio ok"
                or last_sound != worker("sha256sum", "/backups/last/sound-checked.backup")
                or worker("cat", "/status/studio.checked") == before):
            raise RuntimeError("Wrong result after reusing a library name")
        print("Recreated library refused without blocking another backup", flush=True)
        # A partial Compose update can leave the verifier on the previous volume.
        env.update(BACKUP_DATABASES="studio", BACKUP_DIR="alternate")
        dc("up", "-d", "pgbackups")
        wait(lambda: worker("cat", "/status/.libraries") == "studio")
        worker("/backup.sh")
        moved = worker("cat", "/status/studio.checked")

        def trial():
            return worker("sh", "-c", "cat /status/studio.restore 2>/dev/null || true")

        wait(lambda: trial() == moved + " location")
        dc("up", "-d")
        wait(lambda: trial() == moved + " restored")
        if worker("cat", "/status/studio.checked") != moved:
            raise RuntimeError("The original archive was not retried")
        # A second cluster with the same library name must not take over a
        # former cluster's credentials or rotate its archives.
        original_files = rotated()
        env["POSTGRES_DATA_DIR"] = "replacement"
        dc("up", "-d", "--wait", "--wait-timeout", "65", "postgres")
        sql("CREATE DATABASE studio")
        dc("up", "-d", "--no-deps", "--force-recreate", "backup-setup")
        wait(lambda: worker("sh", "-c", "test -e /status/.source-conflict && echo yes || true") == "yes")
        worker("/backup.sh", fail=True)
        if sql("SELECT count(*) FROM pg_roles WHERE rolname='dpm_backup_reader'") != "0":
            raise RuntimeError("Reused the backup login on a replacement cluster")
        dc("stop", "backup-setup")
        del env["POSTGRES_DATA_DIR"]
        dc("up", "-d", "--wait", "--wait-timeout", "65", "postgres")
        dc("up", "-d", "--no-deps", "--force-recreate", "backup-setup")
        if docker("wait", dc("ps", "-aq", "backup-setup")) != "0":
            raise RuntimeError("Original cluster did not recover")
        worker("sh", "-ec", "mv /backups/.dpm-system /backups/.original-id; echo 0 > /backups/.dpm-system")
        worker("/backup.sh", fail=True)
        worker("test", "-f", "/status/.source-conflict")
        if rotated() != original_files or worker("cat", "/status/studio.checked") != moved:
            raise RuntimeError("Different source displaced original archives")
        worker("mv", "/backups/.original-id", "/backups/.dpm-system")
        wait(lambda: worker("sh", "-c", "test -e /status/.source-conflict || echo ok") == "ok")
        print("Different cluster and conflicting destination both refused", flush=True)
        # A failed restore due to insufficient scratch storage is retryable
        # after fixing the configuration, even without making another dump.
        env["RESTORE_TMP_SIZE"] = "1m"
        dc("up", "-d", "backup-verify")
        worker("/backup.sh")
        retry = worker("cat", "/status/studio.checked")
        wait(lambda: trial() == retry + " failed")
        del env["RESTORE_TMP_SIZE"]
        dc("up", "-d", "backup-verify")
        wait(lambda: trial() == retry + " restored")
        print("Restore retried successfully after increasing scratch space", flush=True)
        # go-cron has a live HTTP endpoint even for an impossible minute.
        env["BACKUP_SCHEDULE"] = "77 2 * * *"
        dc("up", "-d", "pgbackups")
        wait(lambda: worker("sh", "-c", "test -f /status/.no-schedule && echo yes || true") == "yes")
        worker("test", "-f", "/status/.heartbeat")
        worker("test", "!", "-e", "/status/.schedule")
        worker("touch", "/requests/run")
        wait(lambda: worker("cat", "/status/studio.checked") != retry)
        wait(lambda: worker("cat", "/status/state") == "complete")
        worker("test", "-f", "/status/.no-schedule")
        manual = worker("cat", "/status/studio.checked")
        env["BACKUP_SCHEDULE"] = "@every 8s"
        env["TZ"] = "Nowhere/Example"
        worker("rm", "/status/.no-schedule")
        dc("up", "-d", "--no-deps", "pgbackups")
        wait(lambda: worker("sh", "-c", "test -f /status/.no-schedule && echo yes || true") == "yes")
        worker("test", "!", "-e", "/status/.schedule")
        env["TZ"] = "Europe/Warsaw"
        dc("up", "-d", "pgbackups")
        wait(lambda: worker("cat", "/status/studio.checked") != manual)
        worker("test", "!", "-e", "/status/.no-schedule")
        if worker("cat", "/status/.schedule") != "@every 8s\nEurope/Warsaw":
            raise RuntimeError("Published schedule does not match the worker")
        wait(lambda: worker("cat", "/status/state") == "complete")
        if secret in dc("logs", "--no-color"):
            raise RuntimeError("Test password present in logs")
        print("Rotation, lock recovery, partial copies, full disk, missing file, destination and schedule changes verified")
    finally:
        dc("down", "--volumes", "--timeout", "8")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as work:
        run(Path(work))
