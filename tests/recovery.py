"""Disposable recovery drill, including role, object, checksum and offline image checks."""
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def drill(folder, major):
    if major not in ("16", "17", "18"):
        raise ValueError("Choose 16, 17 or 18")
    name = "drill" + secrets.token_hex(7)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("POSTGRES_", "PG", "COMPOSE_", "DOCKER_"))}
    env.update(POSTGRES_PASSWORD=secrets.token_hex(30), POSTGRES_VERSION=major)

    def call(*args, fail=False, rejection=None):
        result = subprocess.run(args, cwd=folder, env=env, stdout=subprocess.PIPE, text=True,
                                stderr=subprocess.PIPE if rejection else None, timeout=30 if rejection else 360)
        if rejection:
            if result.returncode == 0 or rejection not in result.stderr:
                raise RuntimeError("Missing recovery guard: " + rejection)
            return
        if bool(result.returncode) != fail:
            print(result.stdout)
            raise RuntimeError("Unexpected drill result")
        return result.stdout.strip()

    def docker(*args):
        return call("docker", *args)

    def dc(*args, **kwargs):
        return call("docker", "compose", "-p", name, "--env-file", str(folder / "test.env"),
                    "-f", str(ROOT / "davinci-resolve-project-server.yml"),
                    "-f", str(ROOT / "recovery/volume.yml"), "-f", str(folder / "test.yml"), *args, **kwargs)

    def query(cid, sql):
        return docker("exec", "-u", "postgres", cid, "psql", "-XAtqw", "-U", "postgres",
                      "-v", "ON_ERROR_STOP=1", "-c", sql)

    if not docker("context", "inspect", "--format", "{{.Endpoints.docker.Host}}").startswith(("unix://", "npipe://")):
        raise RuntimeError("Use local Docker")
    (folder / "test.yml").write_text("services:\n  postgres:\n    ports: !reset []\n    network_mode: none\n")
    (folder / "test.env").touch()
    volume = None
    source = docker("run", "-d", "--network", "none", "-e", "POSTGRES_PASSWORD",
                    "--name", name, "ghcr.io/lukaszon/davinci-project-manager-web:0.6.0-pg" + major)
    try:
        docker("exec", source, "bash", "-ec", "for i in {1..60}; do pg_isready -h 127.0.0.1 -U postgres && exit 0; sleep 1; done; exit 1")
        query(source, "CREATE ROLE test_editor; CREATE TABLE sample AS SELECT 42 AS value; "
                      "SELECT lo_from_bytea(0,decode('010203','hex'))")
        print("Saving cluster and image", major, flush=True)
        dest = folder / "safe"
        call(sys.executable, "-IB", str(ROOT / "recovery/recover.py"), "save", source, str(dest), "--offline")
        docker("stop", source)
        print("Source stopped. Restoring to empty volume", flush=True)
        command = [sys.executable, "-IB", str(dest / "recover.py"), "restore", str(dest)]
        report = call(*command, "--load-image")
        values = dict(line.split("=", 1) for line in report.splitlines() if line.startswith("RECOVERED_"))
        volume = values["RECOVERED_VOLUME"]
        env.update(values)
        model = json.loads(dc("config", "--format", "json"))
        if model["services"]["postgres"].get("ports") or model["volumes"]["pgdata"]["name"] != volume:
            raise RuntimeError("Unexpected volume or port")
        dc("run", "--rm", "-T", "--no-deps", "-e", "POSTGRES_USER=other_admin", "postgres",
           rejection="Unverified restore or mismatched settings")
        dc("run", "--rm", "-T", "--no-deps", "-e", "RECOVERED_VOLUME=other_volume", "postgres",
           rejection="Expected a recovered volume")
        dc("up", "--wait", "--wait-timeout", "65", "-d", "postgres")
        check = query(dc("ps", "-q", "postgres"), "SELECT value, "
                      "EXISTS(SELECT FROM pg_roles WHERE rolname='test_editor'), "
                      "(SELECT count(*) FROM pg_largeobject_metadata) FROM sample")
        if check != "42|t|1":
            raise RuntimeError("Missing recovery fixture")
        with (dest / "cluster.tar").open("ab") as f:
            f.write(b"damage")
        call(*command, fail=True)
        print("Role, table, large object and corruption rejection passed", major)
    finally:
        docker("rm", "-fv", source)
        if volume:
            dc("down", "--volumes")
            docker("volume", "rm", volume)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as work:
        drill(Path(work), sys.argv[1])
