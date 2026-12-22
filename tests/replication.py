"""Run a disposable Docker replication test. No host ports, project files or existing data mounted."""
from ipaddress import ip_network
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "replication"))
from monitor import evaluate
STACK = "davinci-resolve-project-server.yml"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def eventually(check, timeout=50):
    deadline = time.monotonic() + timeout
    while not check():
        require(time.monotonic() < deadline, "Timeout waiting for " + check.__name__)
        time.sleep(1)


def run(folder, major):
    env = {k: v for k, v in os.environ.items() if k not in ("SLOT_WAL_LIMIT", "PRIMARY_PORT")
           and not k.startswith(("COMPOSE_", "POSTGRES_", "PG", "BACKUP_", "REPLICATION_", "WAL_", "DOCKER_"))}
    credentials = [secrets.token_hex(32) for _ in range(3)]
    env.update(POSTGRES_VERSION=major, POSTGRES_PASSWORD=credentials[0], REPLICATION_PASSWORD=credentials[1],
               EMERGENCY_LOGIN="trial_editor", RESOLVE_LIBRARY="studio", PGPASSWORD=credentials[2])
    project = "dpmrepl" + secrets.token_hex(6)
    network = project + "net"
    shutil.copyfile(ROOT / STACK, folder / STACK)
    shutil.copyfile(ROOT / "LICENSE", folder / "LICENSE")
    (folder / "replication").mkdir()
    for path in (ROOT / "replication").iterdir():
        if path.suffix in (".yml", ".sh"):
            shutil.copyfile(path, folder / "replication" / path.name)

    def docker(*cmd, expect_error=None):
        proc = subprocess.run(["docker", *cmd], cwd=folder, env=env, stdin=subprocess.DEVNULL,
                              capture_output=True, timeout=150, text=True, encoding="utf-8", errors="replace")
        output = proc.stdout + proc.stderr
        for secret in credentials:
            output = output.replace(secret, "[redacted]")
        if expect_error:
            require(proc.returncode and expect_error in output, "Unexpected rejection result " + output[-1000:])
        else:
            require(proc.returncode == 0, "Docker command failed " + output[-1700:])
        return proc.stdout.strip()

    failover = False
    paired = False

    def compose(side, *cmd, **kwargs):
        role = "primary" if side == "a" else "standby"
        root = folder / "private" / "resolve-pair" / role if paired else folder
        files = [STACK, "replication/primary.yml"] if side == "a" else ["replication/standby.yml"]
        if side == "b" and failover:
            files = ["replication/writer.yml"]
        files.append(folder / (side + ".yml"))
        args = ["--env-file", str(root / (role + ".env"))] if paired else []
        args += [arg for path in files for arg in ("-f", str(root / path))]
        return docker("compose", "-p", project + side, *args, *cmd, **kwargs)

    def execute(side, *args, **kwargs):
        return compose(side, "exec", "-T", "-u", "postgres", services[side], *args, **kwargs)

    def sql(side, query, **kwargs):
        return execute(side, "psql", "-XAtqw", "-U", "postgres", "-d", "postgres",
                       "-v", "ON_ERROR_STOP=1", "-c", query, **kwargs)

    def status(side):
        return json.loads(execute(side, "sh", "/opt/replication/status.sh"))

    def connected():
        primary = status("a")
        return (status("b")["state"] == "standby_streaming"
                and primary["streaming_clients"] == 1 and primary["reply_recent"])

    def disconnected():
        return status("b")["state"] == "standby_disconnected"

    def caught_up():
        return sql("b", "SELECT sum(value) FROM sample") == "43"

    def start(side):
        compose(side, "up", "-d", "--wait", "--wait-timeout", "65", services[side])

    def seed(**kwargs):
        compose("b", "run", "--rm", "--no-deps", "-T", "standby", "seed", **kwargs)

    host = docker("context", "inspect", "--format", "{{.Endpoints.docker.Host}}")
    require(host.startswith(("unix://", "npipe://")), "Select a local Docker context.")
    services = {"a": "postgres", "b": "standby"}
    print("PostgreSQL", major, "isolated replication test", project)
    docker("network", "create", "--internal", network)
    try:
        subnet = ip_network(json.loads(docker("network", "inspect", network))[0]["IPAM"]["Config"][0]["Subnet"])
        env.update(PRIMARY_VPN_IP=str(subnet[10]), POSTGRES_BIND_IP=str(subnet[10]), STANDBY_VPN_IP=str(subnet[11]))
        shell = shutil.which("bash") if os.name != "nt" else None
        if os.name == "nt" and shutil.which("git"):
            candidate = Path(shutil.which("git")).parents[1] / "bin/bash.exe"
            if candidate.is_file():
                shell = str(candidate)
        if shell:
            inputs = [env["PRIMARY_VPN_IP"], env["STANDBY_VPN_IP"], major, "studio", "trial_editor"]
            subprocess.run([shell, "replication/pair.sh", "en"], input=("\n".join(inputs) + "\n").encode(),
                           cwd=folder, env=env, capture_output=True, check=True, timeout=30)
            root = folder / "private" / "resolve-pair"
            config = dict(line.split("=", 1) for line in (root / "primary/primary.env").read_text().splitlines())
            credentials[:2] = [config["POSTGRES_PASSWORD"], config["REPLICATION_PASSWORD"]]
            for key in ("POSTGRES_PASSWORD", "REPLICATION_PASSWORD", "POSTGRES_VERSION", "POSTGRES_BIND_IP",
                        "EMERGENCY_LOGIN", "RESOLVE_LIBRARY", "PRIMARY_VPN_IP", "STANDBY_VPN_IP"):
                env.pop(key)
            shutil.copyfile(folder / "replication/archive.sh", root / "primary/replication/archive.sh")
            paired = True
            print("Using private settings from the two generated packages")
        # Exercise a non-default source port without publishing it on the host.
        if major == "18":
            env["PRIMARY_PORT"] = "15432"
        for side, service in services.items():
            address = str(subnet[10 if side == "a" else 11])
            (folder / (side + ".yml")).write_text(
                f"services:\n  {service}:\n    ports: !reset []\n    networks:\n"
                f"      default:\n        ipv4_address: {address}\n"
                f"networks:\n  default:\n    external: true\n    name: {network}\n", encoding="utf-8")
            if side == "a":
                path = folder / "a.yml"
                path.write_text(path.read_text().replace("    ports:", f"""    environment:
      PGPORT: "{env.get('PRIMARY_PORT', '5432')}"
      ENABLE_WAL_ARCHIVE: "1"
    tmpfs: ["/wal-archive:mode=1777"]
    volumes:
      - ./replication/archive.sh:/opt/replication/archive.sh:ro
    ports:"""))
            model = json.loads(compose(side, "config", "--format", "json"))
            require(not model["services"][service].get("ports"), "Test must not expose host ports")
        print("Checking startup guards")
        compose("b", "run", "--rm", "--no-deps", "-T", "-e", "PRIMARY_PORT=65536",
                "standby", "seed", expect_error="Invalid primary port")
        compose("b", "run", "--rm", "--no-deps", "-T", "standby", "serve", expect_error="Startup refused")
        compose("b", "run", "--rm", "--no-deps", "-T", "-e", "PRIMARY_VPN_IP=0.0.0.0",
                "standby", "seed", expect_error="private IPv4")
        start("a")
        require(status("a")["state"] == "out_of_recovery", "Primary status")
        require(sql("a", "SELECT rolreplication AND NOT rolsuper AND NOT rolcreatedb AND NOT rolcreaterole "
                         "FROM pg_roles WHERE rolname='dpm_replica'") == "t", "Replication privilege")
        execute("a", "psql", "-Xw", "-h", "127.0.0.1", "-U", "dpm_replica", "-d", "postgres",
                "-c", "SELECT 1", expect_error="pg_hba.conf rejects")
        sql("a", "CREATE TABLE sample(value int); INSERT INTO sample VALUES (1)")
        sql("a", "CREATE DATABASE studio")
        sql("a", "CREATE ROLE trial_editor LOGIN")
        compose("a", "exec", "-T", "-e", "PGPASSWORD", "-u", "postgres", "postgres", "bash", "-ec",
                r"""printf '%s\n%s\n' "$PGPASSWORD" "$PGPASSWORD" | psql -Xqw -U postgres -c '\password trial_editor'""")
        execute("a", "psql", "-XAtqw", "-U", "postgres", "-d", "studio", "-c",
                "CREATE TABLE edits(value int); GRANT SELECT, INSERT, UPDATE, DELETE ON edits TO trial_editor")
        print("Seeding and verifying a new replica")
        seed()
        seed(expect_error="Refusing to overwrite")
        start("b")
        eventually(connected)
        require(status("a")["slot_state"] in ("reserved", "extended"), "WAL not protected")
        require(sql("a", "SELECT active FROM pg_replication_slots WHERE slot_name='dpm_standby'") == "t",
                "Inactive replication slot")
        require(status("a")["slot_bytes_left"] is not None, "Unbounded replication slot")
        require(sql("b", "TABLE sample") == "1", "Base backup missing")
        sql("b", "INSERT INTO sample VALUES (3)", expect_error="read-only")
        sql("a", "SELECT pg_switch_wal()")
        eventually(lambda: sql("a", "SELECT archived_count > 0 FROM pg_stat_archiver") == "t")
        print("WAL archived, slot active and standby read-only")
        promote = ["exec", "-T", "standby", "bash", "/opt/replication/promote.sh"]
        approval = ["--primary-fenced", "--accept-possible-data-loss"]
        compose("b", *promote, expect_error="Isolate the old primary")
        compose("b", *promote, *approval, expect_error="Promotion not confirmed")
        require(connected(), "Promotion should be blocked while streaming")
        compose("b", "stop", "standby")
        require(sql("a", "SELECT NOT active AND restart_lsn IS NOT NULL FROM pg_replication_slots "
                         "WHERE slot_name='dpm_standby'") == "t", "No retention during outage")
        sql("a", "INSERT INTO sample VALUES (42)")
        start("b")
        eventually(connected)
        eventually(caught_up)
        eventually(lambda: status("a")["sender_gap_bytes"] == 0)
        eventually(lambda: evaluate(status("a"), "primary") == "OK" and evaluate(status("b"), "standby") == "OK")
        print("Caught up after restart")
        compose("a", "stop", "postgres")
        eventually(disconnected)
        require(sql("b", "SELECT pg_is_in_recovery()") == "t", "Unexpected promotion")
        print("Source offline, standby remains in recovery")
        start("a")
        eventually(connected)
        print("Reconnected. Rehearsing a separate administrator-approved switch")
        sql("a", "INSERT INTO sample VALUES (10)")
        eventually(lambda: sql("b", "SELECT sum(value) FROM sample") == "53")
        compose("a", "stop", "postgres")
        eventually(disconnected)
        compose("b", *promote, *approval)
        require(status("b")["state"] == "out_of_recovery", "Manual promotion failed")
        compose("b", "stop", "standby")
        compose("b", "run", "--rm", "--no-deps", "-T", "standby", "serve", expect_error="Startup refused")
        failover = True
        model = json.loads(compose("b", "config", "--format", "json"))
        require(not model["services"]["standby"].get("ports"), "Test must not expose host ports")
        start("b")
        require(sql("b", "SELECT sum(value) FROM sample") == "53", "Data missing after switch")
        editor = ["exec", "-T", "-e", "PGPASSWORD", "-u", "postgres", "standby",
                  "psql", "-XAtqw", "-h", "127.0.0.1", "-U", "trial_editor", "-d"]
        compose("b", *editor, "studio", "-c", "INSERT INTO edits VALUES (9)")
        compose("b", *editor, "postgres", "-c", "SELECT 1", expect_error="pg_hba.conf")
        require(compose("b", *editor, "studio", "-c", "TABLE edits") == "9", "Editor cannot save")
        require(not compose("a", "ps", "-q", "--status", "running", "postgres"), "Old writer restarted")
        print("One writer, restricted login and saved changes verified")
    except Exception:
        for side in services:
            try:
                logs = compose(side, "logs", "--tail", "20")
                for secret in credentials:
                    logs = logs.replace(secret, "[redacted]")
                print(logs[-1800:])
            except RuntimeError:
                pass
        raise
    finally:
        try:
            for side in services:
                if (folder / (side + ".yml")).exists():
                    compose(side, "down", "-v", "--timeout", "8")
        finally:
            docker("network", "rm", network)
        print("Removed disposable projects and network")


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in ("16", "17", "18"):
        raise SystemExit("Usage: python tests/replication.py 16|17|18")
    with tempfile.TemporaryDirectory() as work:
        run(Path(work), sys.argv[1])
