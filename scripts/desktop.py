"""Generate the desktop application's public, offline Compose resources.

The only build inputs are project sources. Secrets are created in the app at
runtime. No Dockerfile emitted here reads files from the user's directory.
"""
import argparse
import json
from pathlib import Path
from textwrap import indent

from compose import ROOT, notice, render, source


def replace_once(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f"Unexpected template layout near {old[:36]!r}")
    return text.replace(old, new)


def copy(path, target):
    if path not in source("scripts/public-files.txt").splitlines() or (ROOT / path).is_symlink():
        raise ValueError("Non-public build input")
    content = source(path).replace("$", "$$")
    if "DPM_END" in content:
        raise ValueError("Reserved delimiter in source")
    return f"COPY --chmod=0644 <<'DPM_END' {target}\n{content}\nDPM_END"


def build(dockerfile):
    # No COPY from the host. Even the panel SQL and CSS are inline.
    inline = False
    for line in dockerfile.splitlines():
        if inline:
            inline = line != "DPM_END"
        elif line.lstrip().upper().startswith(("ADD ", "COPY ")):
            if not line.startswith("COPY --chmod=0644 <<'DPM_END' "):
                raise ValueError("Unexpected local build input")
            inline = True
    if inline:
        raise ValueError("Unclosed source block")
    return "    build:\n      dockerfile_inline: |\n" + indent(dockerfile, "        ")


def database_image():
    return source("deployment/base.yml.in").split("    image: ", 1)[1].splitlines()[0]


def database(scripts):
    image = replace_once(database_image(), "${POSTGRES_VERSION:-18}", "${POSTGRES_VERSION:?Select a PostgreSQL version}")
    lines = ["FROM " + image,
             copy("LICENSE", "/usr/share/doc/project-server/LICENSE")]
    for script in ("check.sh", "status.sh", *scripts):
        target = ("/docker-entrypoint-initdb.d/10-replication.sh" if script == "init-primary.sh"
                  else "/opt/replication/" + script)
        lines.append(copy("replication/" + script, target))
    lines.append("RUN chmod 0755 /opt/replication /usr/share/doc/project-server")
    return build("\n".join(lines))


def panel():
    dockerfile = source("panel/Dockerfile.deployment")
    dockerfile = replace_once(dockerfile, "COPY LICENSE THIRD-PARTY-NOTICES.md /usr/share/doc/project-manager/",
                              "\n".join(copy("panel/" + f, "/usr/share/doc/project-manager/" + f)
                                        for f in ("LICENSE", "THIRD-PARTY-NOTICES.md")))
    dockerfile = replace_once(dockerfile, "COPY requirements.txt .", copy("panel/requirements.txt", "requirements.txt"))
    sources = [line[1:] for line in source("panel/.dockerignore").splitlines() if line.startswith("!")]
    files = [copy("panel/" + f, f.removeprefix("app/")) for f in sources
             if f.startswith(("app/", "sql/")) or f in ("bootstrap.sh", "install-db.sh")]
    dockerfile = replace_once(dockerfile, "COPY app/ .\nCOPY bootstrap.sh install-db.sh ./\nCOPY sql/ ./sql/",
                              "\n".join(files))
    dockerfile = replace_once(dockerfile, "USER 10001:10001",
                              "RUN chmod 0755 /panel/sql /panel/static /panel/templates /usr/share/doc/project-manager\nUSER 10001:10001")
    return (source("deployment/manager.yml.in")
            .replace("@IMAGE@", "${COMPOSE_PROJECT_NAME}-panel:local")
            .replace("@BUILD@", build(dockerfile) + "\n")
            .replace("@PULL@", "never"))


def receiver(kind):
    template = source("replication/" + kind + ".yml")
    lines = template.splitlines()
    names = ("standby.sh", "promote.sh") if kind == "standby" else ("writer.sh",)
    result = []
    for line in lines:
        if line.startswith("    image: "):
            result.append(database(names))
        elif not line.startswith("      - ./"):
            result.append(line)
    text = "\n".join(result)
    if kind == "standby":
        text = replace_once(text, '    command: ["serve"]', '    command: ["bootstrap"]')
    return text + "\n\n" + notice() + "\n"


def primary(base):
    extra = source("replication/primary.yml").split("  postgres:\n", 1)[1]
    command, env = extra.split("    environment:\n", 1)
    env = env.split("    secrets:", 1)[0]
    base = replace_once(base, "  postgres:\n    image: " + database_image(),
                        "  postgres:\n" + database(("primary.sh", "init-primary.sh")) + "\n" + command.rstrip())
    base = replace_once(base, "      POSTGRES_DB: postgres\n", env + "      POSTGRES_DB: postgres\n")
    return replace_once(base, "    secrets: [postgres_password]\n    ports:",
                        "    secrets: [postgres_password, replication_password]\n    ports:")


def notifier():
    template = source("compose.notify.yml").split("services:\n", 1)[1].split("\nsecrets:", 1)[0]
    dockerfile = "\n".join(("FROM python:3.13-slim", copy("scripts/notify.py", "/notify/notify.py"),
                            copy("panel/app/backup_status.py", "/notify/backup_status.py"),
                            copy("LICENSE", "/usr/share/doc/project-server/LICENSE"),
                            "RUN chmod 0755 /notify /usr/share/doc/project-server"))
    template = replace_once(template, "    image: python:3.13-slim", build(dockerfile))
    # Compose copies environment-backed secrets at container creation.
    template = replace_once(template, "    read_only: true\n", "")
    return "\n".join(line for line in template.splitlines() if not line.startswith("      - ./"))


def templates():
    base = replace_once(render(), 'published: "5432"', 'published: "${POSTGRES_PORT:-5432}"')
    base = base[base.index("services:\n"):]
    services, volumes = base.split("\nvolumes:\n", 1)
    core, options = services.split("  backup-verify:\n", 1)
    verify, admin = options.split("  pgadmin-config:\n", 1)
    volumes = volumes.split("\nsecrets:\n", 1)[0].replace("  pgadmin-config:\n  pgadmin:\n", "")
    paired = primary(core).rstrip()
    lan = source("replication/lan.yml").split("    ports:\n", 1)[1].rstrip()
    vpn = '      - target: 5432\n        published: "${POSTGRES_PORT:-5432}"\n        host_ip: ${POSTGRES_BIND_IP:-127.0.0.1}'
    return {
        "single": core.rstrip(), "primary": paired,
        "primary_lan": replace_once(paired, vpn, vpn + "\n" + lan),
        "lan_only": replace_once(paired, vpn, lan),
        "verify": "  backup-verify:\n" + verify.replace("    profiles: [verify]\n", "").rstrip(),
        "pgadmin": "  pgadmin-config:\n" + admin.replace("    profiles: [pgadmin]\n", "").rstrip(),
        "panel": panel(), "notify": notifier(), "volumes": "volumes:\n" + volumes.rstrip(),
        "notice": notice(), "standby": receiver("standby"), "writer": receiver("writer"),
        "return": source("replication/prepare-return.sh") + "\n",
        "restore": source("replication/return-volume.sh") + "\n",
        "control": source("replication/standby-control.sh") + "\n"
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", type=Path, help="Verify a previously exported catalog")
    args = parser.parse_args()
    data = json.dumps(templates(), ensure_ascii=False, indent=2) + "\n"
    if args.check:
        if args.check.read_text(encoding="utf-8") != data:
            raise SystemExit("Regenerate the desktop templates.")
    else:
        target = ROOT / "dist" / "ServerTemplates.json"
        if target.is_symlink() or target.parent.is_symlink():
            raise SystemExit("Refusing to follow a link.")
        target.parent.mkdir(exist_ok=True)
        target.write_text(data, encoding="utf-8", newline="\n")
