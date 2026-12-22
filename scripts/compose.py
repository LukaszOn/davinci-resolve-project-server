"""Build development stacks or package immutable, scanned release inputs."""
import argparse
from hashlib import sha256
from pathlib import Path
import re
import subprocess
from textwrap import indent

ROOT = Path(__file__).resolve().parents[1]
NAME = "davinci-resolve-project-server"
IMAGE = "ghcr.io/lukaszon/davinci-project-manager-web"


def git(*args):
    return subprocess.check_output(
        ["git", "--no-replace-objects", *args], cwd=ROOT, stderr=subprocess.DEVNULL
    ).decode("utf-8")


def source(name, ref=None):
    if ref:
        return git("cat-file", "blob", f"{ref}:{name}").replace("\r\n", "\n").rstrip()
    return (ROOT / name).read_text(encoding="utf-8").rstrip()


def notice(ref=None):
    return indent(source("LICENSE", ref).removeprefix("# "), "# ")


def render(local=False, manager=False, ref=None, digest=None):
    def load(name):
        return source(name, ref)

    configs = {}

    def script(name, shell="/bin/bash", *, scheduler=False):
        if local:
            configs[name] = f"./deployment/{name}"
            key = "command" if scheduler else "entrypoint"
            return f'    {key}: ["{shell}", "/{name}"]\n    configs: [{name}]'
        # A standalone stack must work when pasted into a Compose editor.
        start = ("    command:\n      - /bin/bash\n      - -ec" if scheduler else
                 f'    entrypoint: ["{shell}", "-ec"]\n    command:')
        return start + "\n      - |\n" + indent(load("deployment/" + name).replace("$", "$$"), "        ")

    preset = """    build: ./pgadmin-config-creator
    environment:
      POSTGRES_USER: ${POSTGRES_USER:-postgres}
    volumes:
      - pgadmin-config:/config"""
    if not local:
        preset = preset.replace("build: ./pgadmin-config-creator", "image: python:3.13-slim")
        preset += """
    entrypoint: ["python3", "-c"]
    command:
      - |
""" + indent(load("pgadmin-config-creator/app.py").replace("$", "$$"), "        ")
    values = {
        "DATABASE": "${POSTGRES_DB:-database}" if local else "postgres",
        "DATA": "./data/postgres-${POSTGRES_VERSION:-18}" if local else "pgdata",
        "BACKUPS": "./backups" if local else "backups",
        "PRESET": preset + "\n",
        "PROVISION": script("provision.sh", "/bin/sh"),
        "SCHEDULER": script("scheduler.sh", scheduler=True),
        "TRIAL": script("verify.sh"),
    }
    header = f"# Source commit {ref}\n" if ref else "# Generated from deployment/ by scripts/compose.py\n"
    body = load("deployment/base.yml.in")
    volumes = ["pgadmin-config", "pgadmin", "backup-auth", "backup-status", "backup-requests"]
    secrets = ["POSTGRES_PASSWORD", "PGADMIN_DEFAULT_PASSWORD"]
    if not local:
        volumes += ["pgdata", "backups"]
    if manager:
        if ref:
            values.update(IMAGE=IMAGE + "@" + digest, BUILD="", PULL="missing")
        else:
            header += "# Requires panel/.\n"
            values.update(IMAGE="${PANEL_IMAGE:-davinci-project-manager-deployment:local}",
                          BUILD="""    build:
      context: ${PANEL_BUILD_CONTEXT:-./panel}
      dockerfile: Dockerfile.deployment
    pull_policy: build
""", PULL="never")
        body += "\n\n" + load("deployment/manager.yml.in")
        volumes.extend(["panel-secrets", "panel-auth"])
        secrets.append("PANEL_ADMIN_PASSWORD")
    body = re.sub(r"@([A-Z]+)@", lambda m: values[m[1]], body)
    body += "\n\nvolumes:\n" + "".join(f"  {v}:\n" for v in volumes)
    body += "\nsecrets:\n" + "".join(
        f"  {name.lower()}:\n    environment: {name}\n" for name in secrets
    )
    if local:
        body += "\nconfigs:\n" + "".join(f"  {name}:\n    file: {path}\n" for name, path in configs.items())
    else:
        body += "\n" + notice(ref) + "\n"
    return header + body


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--release", metavar="COMMIT")
    parser.add_argument("--image-digest", help="Published deployment image digest (sha256:...)")
    args = parser.parse_args()
    ref = args.release
    if ref is not None:
        if not re.fullmatch("[0-9a-f]{40}", ref):
            parser.error("Provide the complete Git commit ID.")
        if not re.fullmatch("sha256:[0-9a-f]{64}", args.image_digest or ""):
            parser.error("Release requires --image-digest sha256:...")
        try:
            if git("cat-file", "-t", ref).strip() != "commit":
                parser.error("Expected a commit.")
            if source("scripts/compose.py", ref) != source("scripts/compose.py"):
                parser.error("Use the generator from the release commit.")
        except subprocess.CalledProcessError:
            parser.error("Release commit or source unavailable.")
    elif args.image_digest:
        parser.error("--image-digest requires --release.")
    files = {NAME + ".yml": render(ref=ref),
             NAME + "-with-manager.yml": render(manager=True, ref=ref, digest=args.image_digest)}
    target = ROOT
    if ref:
        target = ROOT / "dist"
        files["SHA256SUMS"] = "".join(
            f"{sha256(text.encode()).hexdigest()}  {name}\n" for name, text in files.items())
        if target.is_symlink() or (target.exists() and any(target.iterdir())):
            parser.error("Use a fresh, empty dist directory for each release.")
        target.mkdir(exist_ok=True)
    else:
        files["docker-compose.yml"] = render(local=True)
    for name, result in files.items():
        path = target / name
        if args.check:
            if path.read_text(encoding="utf-8") != result:
                raise SystemExit(f"{name} is outdated. Run python scripts/compose.py")
        else:
            with path.open("x" if ref else "w", encoding="utf-8", newline="\n") as out:
                out.write(result)


if __name__ == "__main__":
    main()
