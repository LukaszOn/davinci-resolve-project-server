"""Exercise Manager's administrator handoff on a private disposable network, without host ports."""
from ipaddress import ip_network
from pathlib import Path
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from desktop import templates


def run(root):
    env = {k: v for k, v in os.environ.items() if not k.startswith(
        ("POSTGRES_", "BACKUP_", "DOCKER_", "COMPOSE_", "PG", "PRIMARY_", "WAL_", "REPLICATION_", "BASH_"))}
    shell = "C:/Program Files/Git/bin/bash.exe" if os.name == "nt" else "bash"
    name = "trial" + secrets.token_hex(7)
    net = name + "net"
    host = [root / (name + suffix) for suffix in ("-primary", "-standby")]
    admin, secret = (secrets.token_hex(32) for _ in range(2))

    def cmd(*args, folder=root, blocked=False):
        result = subprocess.run(args, cwd=folder, env=env, stdin=subprocess.DEVNULL, capture_output=True,
                                encoding="utf-8", errors="replace", timeout=180)
        if bool(result.returncode) != blocked:
            error = result.stderr.replace(admin, "[private]").replace(secret, "[private]")
            raise RuntimeError(f"Unexpected result {result.returncode} " + error[-900:])
        return result.stdout.strip()

    def dc(side, *args):
        return cmd("docker", "compose", *args, folder=host[side])

    def control(*args, blocked=False):
        return cmd(shell, "standby-control.sh", *args, folder=host[1], blocked=blocked)

    def sql(side, statement, database="postgres"):
        return dc(side, "exec", "-T", "-u", "postgres", "standby" if side else "postgres",
                  "psql", "-XAtqw", "-U", "postgres", "-d", database, "-v", "ON_ERROR_STOP=1", "-c", statement)

    def backup():
        dc(0, "up", "-d", "pgbackups")
        setup = dc(0, "ps", "-aq", "backup-setup")
        if not setup or cmd("docker", "wait", setup) != "0":
            raise RuntimeError("Backup provisioning failed")
        dc(0, "exec", "-T", "pgbackups", "/backup.sh")

    def wait(side, query):
        for _ in range(50):
            if sql(side, query) == "t":
                return
            time.sleep(1)
        raise TimeoutError("Test cluster was not ready")

    if not cmd("docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}").startswith(("unix://", "npipe://")):
        raise RuntimeError("Only local Docker contexts are supported.")
    for path in host:
        if cmd("docker", "volume", "ls", "-q", "--filter", "name="+path.name) or cmd(
                "docker", "ps", "-aq", "--filter", "label=com.docker.compose.project="+path.name):
            raise RuntimeError("Test project already exists.")
    catalog = templates()
    cmd("docker", "network", "create", "--internal", net)
    try:
        subnet = ip_network(json.loads(cmd("docker", "network", "inspect", net))[0]["IPAM"]["Config"][0]["Subnet"])
        for i, folder in enumerate(host):
            folder.mkdir(mode=0o700)
            hdr = "name: " + folder.name + "\n"
            network = f"\nnetworks:\n  default:\n    external: true\n    name: {net}\n"

            def isolate(text):
                return re.sub(r"(?m)^    ports:\n(?:^      .*\n)+", "", text, count=1).replace(
                    "\n    environment:\n", f"\n    networks:\n      default:\n        ipv4_address: {subnet[10+i]}\n    environment:\n", 1)
            common = f"POSTGRES_VERSION=16\nRESOLVE_LIBRARY=studio\nREPLICATION_PASSWORD={secret}\n"
            if i:
                body = catalog["standby"]
                settings = common + f"PRIMARY_VPN_IP={subnet[10]}\nEMERGENCY_LOGIN=trial_editor\n"
                (folder / "writer.yml").write_text(hdr+isolate(catalog["writer"])+network, encoding="utf-8", newline="\n")
                (folder / "standby-control.sh").write_text(catalog["control"], encoding="utf-8", newline="\n")
            else:
                body = catalog["primary_lan"] + "\n" + catalog["volumes"] + (
                    "\nsecrets:\n  postgres_password:\n    environment: POSTGRES_PASSWORD\n"
                    "  replication_password:\n    environment: REPLICATION_PASSWORD\n")
                settings = common + f"POSTGRES_PASSWORD={admin}\nPOSTGRES_BIND_IP={subnet[10]}\nSTANDBY_VPN_IP={subnet[11]}\n"
            (folder / "compose.yml").write_text(hdr+isolate(body)+network, encoding="utf-8", newline="\n")
            (folder / ".env").write_text(settings, encoding="utf-8", newline="\n")
            (folder / ".dockerignore").write_text("**\n", encoding="utf-8")
            for file in ("compose.yml", "writer.yml") if i else ("compose.yml",):
                model = json.loads(dc(i, "-f", file, "config", "--format", "json"))
                if model["name"] != folder.name or any(s.get("ports") for s in model["services"].values()):
                    raise RuntimeError("Unsafe test configuration")
        print("Starting isolated primary and standby")
        dc(0, "up", "-d", "--build", "--wait", "postgres")
        sql(0, "CREATE DATABASE studio")
        sql(0, "CREATE ROLE trial_editor LOGIN")
        sql(0, "CREATE TABLE proof AS SELECT 92 AS id")
        sql(0, "CREATE TABLE edits(id int); INSERT INTO edits VALUES(90)", "studio")
        backup()
        # Short timeouts are local to the test pair. The standby inherits them at bootstrap.
        sql(0, "ALTER SYSTEM SET wal_sender_timeout='15s'")
        sql(0, "ALTER SYSTEM SET wal_receiver_timeout='15s'")
        sql(0, "SELECT pg_reload_conf()")
        dc(1, "up", "-d", "--build", "--wait", "--wait-timeout", "85", "standby")
        control("check", blocked=True)
        if sql(1, "SELECT id FROM proof") != "92":
            raise RuntimeError("Missing test data")
        receiver = dc(1, "ps", "-q", "standby")
        cmd("docker", "network", "disconnect", net, receiver)
        wait(0, "SELECT NOT active FROM pg_replication_slots WHERE slot_name='dpm_standby'")
        sql(0, "UPDATE proof SET id=93")
        if sql(1, "SELECT id=92 AND pg_is_in_recovery() FROM proof") != "t":
            raise RuntimeError("Standby unexpectedly changed during disconnection")
        cmd("docker", "network", "connect", "--ip", str(subnet[11]), net, receiver)
        wait(1, "SELECT id=93 AND pg_is_in_recovery() FROM proof")
        wait(0, "SELECT active FROM pg_replication_slots WHERE slot_name='dpm_standby'")
        print("Network restored, local changes replayed without promotion or restart")
        dc(0, "stop", "postgres")
        wait(1, "SELECT NOT EXISTS(SELECT FROM pg_stat_wal_receiver)")
        control("check", blocked=True)  # A login without a usable SCRAM credential is not ready.
        dc(0, "up", "-d", "--wait", "postgres")
        sql(0, "DO $$ BEGIN EXECUTE format('ALTER ROLE trial_editor PASSWORD %L',gen_random_uuid()::text); END $$")
        wait(1, "SELECT rolpassword IS NOT NULL FROM pg_authid WHERE rolname='trial_editor'")
        dc(0, "stop", "postgres")
        wait(1, "SELECT NOT EXISTS(SELECT FROM pg_stat_wal_receiver)")
        # CONNECT alone must never pass the report or the manual path.
        control("check", blocked=True)
        cmd("docker", "compose", "exec", "-T", "standby", "bash", "/opt/replication/promote.sh",
            "--primary-fenced", "--accept-possible-data-loss", blocked=True, folder=host[1])
        if sql(1, "SELECT pg_is_in_recovery()") != "t":
            raise RuntimeError("Editor without permissions promoted the standby")
        dc(0, "up", "-d", "--wait", "postgres")
        sql(0, "CREATE ROLE editors; GRANT SELECT, INSERT, UPDATE, DELETE ON edits TO editors; "
               "GRANT editors TO trial_editor", "studio")
        sql(0, "UPDATE proof SET id=93")
        wait(0, "SELECT active FROM pg_replication_slots WHERE slot_name='dpm_standby'")
        for _ in range(60):
            if sql(1, "SELECT has_table_privilege('trial_editor','edits','UPDATE')", "studio") == "t":
                break
            time.sleep(1)
        else:
            raise TimeoutError("Group permissions not replicated")
        dc(0, "stop", "postgres")
        wait(1, "SELECT NOT EXISTS(SELECT FROM pg_stat_wal_receiver)")
        receipt = control("check")
        print("CONNECT alone refused on both paths, inherited rights verified")
        if not re.fullmatch(r"DPM1\|READY\|"+host[1].name+r"\|\d{10}\|[a-f0-9]{24}", receipt):
            raise RuntimeError("Unexpected handoff format")
        _, _, project, stamp, token = receipt.split("|")
        approve = ["activate", "--primary-fenced", "--accept-possible-data-loss"]
        control("activate", blocked=True)
        control(*approve, project, "1000000000", token, blocked=True)
        control(*approve, project, stamp, "0"*24, blocked=True)
        sql(1, "SELECT pg_wal_replay_pause()")
        control(*approve, project, stamp, token, blocked=True)
        sql(1, "SELECT pg_wal_replay_resume()")
        print("Live receiver, missing login secret or consent, stale report, mismatched token and paused replay blocked")
        result = control(*approve, project, stamp, token)
        if result != f"DPM1|ACTIVE|{project}|{token}|trial_editor|studio":
            raise RuntimeError("No matching writer receipt")
        if sql(1, "SELECT NOT pg_is_in_recovery() AND id=93 FROM proof") != "t":
            raise RuntimeError("Writer verification failed")
        control(*approve, project, stamp, token, blocked=True)
        print("Confirmed isolated promotion, preserved data and rejected repeat")
        # Rehearse a maintenance-window return on separate volumes. Both originals remain intact.
        if sql(1, "SHOW cluster_name") != "dpm_emergency":
            raise RuntimeError("Missing emergency marker")
        sql(1, "UPDATE proof SET id=94")
        sql(1, "SET ROLE trial_editor; UPDATE edits SET id=94", "studio")
        dc(1, "stop", "standby")
        old_writer = host[1].name + "_replica-store"
        previous = host
        pair = "return-" + secrets.token_hex(8)
        next_hosts = [root / (pair + suffix) for suffix in ("-primary", "-standby")]
        fresh = next_hosts[0].name + "_return"
        auth = previous[0].name + "_backup-auth"
        for folder in next_hosts:
            if cmd("docker", "volume", "ls", "-q", "--filter", "name="+folder.name) or cmd(
                    "docker", "ps", "-aq", "--filter", "label=com.docker.compose.project="+folder.name):
                raise RuntimeError("Unexpected return project")
        if cmd("docker", "volume", "inspect", "-f", "{{.Name}}", auth) != auth:
            raise RuntimeError("Missing original authentication volume")
        script = root / "prepare-return.sh"
        script.write_text(catalog["return"], encoding="utf-8", newline="\n")
        cmd("docker", "volume", "create", fresh)
        try:
            def prepare(*flags, blocked=False, editor="trial_editor"):
                cmd("docker", "run", "--rm", "--network", "none",
                    "--mount", "type=volume,source="+old_writer+",target=/source,readonly",
                    "--mount", "type=volume,source="+fresh+",target=/target",
                    "--mount", "type=volume,source="+auth+",target=/auth,readonly",
                    "--mount", "type=bind,source="+str(script)+",target=/prepare.sh,readonly",
                    "-e", "DPM_RETURN_ID="+next_hosts[0].name, "-e", "DPM_LIBRARY=studio", "-e", "DPM_EDITOR="+editor,
                    "--entrypoint", "bash", "ghcr.io/lukaszon/davinci-project-manager-web:0.6.0-pg16", "/prepare.sh", *flags, blocked=blocked)

            consent = ["--both-fenced", "--verified-copy"]
            prepare(blocked=True)
            prepare(*consent, blocked=True, editor="other")
            prepare(*consent)
            prepare(*consent, blocked=True)
            host = next_hosts
            for i, folder in enumerate(host):
                folder.mkdir(mode=0o700)
                for file in previous[i].iterdir():
                    data = file.read_text(encoding="utf-8")
                    if file.name in ("compose.yml", "writer.yml"):
                        data = data.replace("name: "+previous[i].name+"\n", "name: "+folder.name+"\n", 1)
                        if not i:
                            for key, volume in (("pgdata", fresh), ("backup-auth", auth)):
                                data = data.replace(f"  {key}:\n", f"  {key}:\n    external: true\n    name: {volume}\n")
                            data = data.replace("      PRIMARY_VPN_IP:", f"      DPM_RETURN_ID: {folder.name}\n      PRIMARY_VPN_IP:")
                            data = data.replace("${POSTGRES_DATA_DIR:-pgdata}:", "pgdata:")
                    (folder / file.name).write_text(data, encoding="utf-8", newline="\n")
                dc(i, "up", "-d", "--build", "--wait", "--wait-timeout", "85", "standby" if i else "postgres")
                if sql(i, "SELECT id FROM proof") != "94" or sql(i, "TABLE edits", "studio") != "94":
                    raise RuntimeError("Missing writer edits after return")
            sql(0, "UPDATE proof SET id=95")
            wait(1, "SELECT id=95 AND pg_is_in_recovery() FROM proof")
            backup()
            dc(0, "cp", "pgbackups:/backups/last/studio-checked.backup", "trial.backup")
            dc(0, "cp", "trial.backup", "postgres:/tmp/trial.backup")
            sql(0, "CREATE DATABASE trial_restore")
            dc(0, "exec", "-T", "postgres", "pg_restore", "-U", "postgres", "--no-owner", "--no-acl",
               "--exit-on-error", "-d", "trial_restore", "/tmp/trial.backup")
            if sql(0, "TABLE edits", "trial_restore") != "94":
                raise RuntimeError("Fresh backup lost emergency edits")
            print("Fresh backup restored after return, original credentials and data verified")
            dc(0, "stop", "postgres")
            wait(1, "SELECT NOT EXISTS(SELECT FROM pg_stat_wal_receiver)")
            _, ready, target, tick, fingerprint = control("check").split("|")
            if ready != "READY" or target != host[1].name:
                raise RuntimeError("Second check addressed the wrong standby")
            if not control(*approve, target, tick, fingerprint).startswith("DPM1|ACTIVE|"+target+"|"):
                raise RuntimeError("Second promotion failed")
            sql(1, "SET ROLE trial_editor; UPDATE edits SET id=96", "studio")
            if sql(1, "TABLE edits", "studio") != "96":
                raise RuntimeError("Second writer cannot save")
            print("Second manual switch and write verified")
        finally:
            host = previous
            for folder in reversed(next_hosts):
                if (folder / "compose.yml").is_file():
                    cmd("docker", "compose", "down", "-v", "--timeout", "8", folder=folder)
                    for suffix in ("-standby:latest", "-emergency:local", "-postgres:latest"):
                        tag = folder.name + suffix
                        if cmd("docker", "image", "ls", "-q", tag):
                            cmd("docker", "image", "rm", tag)
            cmd("docker", "volume", "rm", fresh)
    finally:
        for i, folder in enumerate(host):
            if (folder / "compose.yml").is_file():
                dc(i, "down", "-v", "--timeout", "8")
                for tag in ("standby:latest", "emergency:local") if i else ("postgres:latest",):
                    image = folder.name + "-" + tag
                    if cmd("docker", "image", "ls", "-q", image):
                        cmd("docker", "image", "rm", image)
        cmd("docker", "network", "rm", net)
        print("Removed disposable test projects and network")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as work:
        run(Path(work))
