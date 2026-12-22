"""Local Git guards. Never print the contents of a suspected secret."""
import argparse
from functools import cache
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys


def git(*args):
    return subprocess.check_output(["git", *args])


@cache
def local_terms():
    path = Path(git("rev-parse", "--git-path", "dpm-private-terms").decode().strip())
    if path.is_symlink():
        raise SystemExit("Local privacy list must be a regular file.")
    if not path.exists():
        return ()
    return tuple(line.strip().casefold() for line in path.read_text(encoding="utf-8-sig").splitlines()
                 if line.strip())


def check_private_terms(data, terms=None):
    if terms is None:
        terms = local_terms()
    if not terms:
        return
    text = data.decode("utf-8", "ignore").casefold()
    if any(term in text for term in terms):
        raise SystemExit("A private name or address matched the local list. Review changes locally.")


def check_paths(paths, ref):
    check_private_terms(paths)
    allowed = set(git("show", ref + ":scripts/public-files.txt").decode().splitlines())
    unexpected = set(paths.decode().split("\0")) - allowed - {""}
    if unexpected:
        raise SystemExit(
            f"Blocked {len(unexpected)} unlisted path(s). Review git status and outgoing commits. "
            "List only intentional public files in scripts/public-files.txt."
        )


def check_content(data):
    # Local paths and application settings may not be recognized by token scanners.
    rules = (
        rb"(?i)(?:[a-z]:[\\/]+users[\\/]+|/(?:home|Users)/)[^/\\\s]+[/\\]",
        rb"(?im)^[ \t]*(?:export[ \t]+)?(?:POSTGRES_PASSWORD|PGADMIN_DEFAULT_PASSWORD|REPLICATION_PASSWORD|(?:[A-Z0-9_]+_)?MCP_KEY|"
        rb"PANEL_(?:DB_PASSWORD|ADMIN_PASSWORD|SESSION_KEY))[ \t]*=[ \t]*['\"]?[a-z0-9_!@#%+-]{8,}",
    )
    if any(re.search(rule, data) for rule in rules):
        raise SystemExit("Possible private path or credential. Inspect changes locally.")


def scan(scanner, *args):
    subprocess.run([scanner, "git", "--redact=100", "--no-banner", *args, "."], check=True)


def check_index(scanner):
    files = git("ls-files", "-z")
    if "scripts/public-files.txt" not in files.decode().split("\0"):
        raise SystemExit("Stage scripts/public-files.txt together with the privacy checks.")
    check_paths(files, "")
    if local_terms():
        changed = git("diff", "--cached", "--diff-filter=ACMRT", "--name-only", "-z")
        for path in changed.decode().split("\0"):
            if path:
                check_private_terms(git("show", ":" + path))
    if scanner:
        delta = git("diff", "--cached", "--no-ext-diff", "--no-textconv", "-U0")
        check_content(delta.replace(b"\n+", b"\n"))
        scan(scanner, "--staged")
    else:
        for path in files.decode().split("\0"):
            if path and not path.endswith(".png"):
                check_content(git("show", ":" + path))


def check_push(scanner):
    for line in sys.stdin:
        _, new, _, old = line.split()
        if not all(re.fullmatch(r"[a-f0-9]{40}", oid) for oid in (new, old)):
            raise SystemExit("Invalid push reference.")
        if new == "0" * 40:
            continue
        revisions = [old + ".." + new] if old != "0" * 40 else [new, "--not", "--remotes=origin"]
        # Also inspect files added and removed between unpublished commits.
        names = git("log", "-m", "--no-renames", "--diff-filter=A", "--name-only", "--format=", "-z", *revisions)
        check_paths(names, new)
        patch = git("log", "-m", "--no-ext-diff", "--no-textconv", "--format=%B", "-p", "-U0", *revisions)
        # Include commit messages. Ignore removed lines when cleaning up an old reference.
        if local_terms():
            check_private_terms(git("log", "--format=%B", *revisions))
            check_private_terms(b"\n".join(line[1:] for line in patch.splitlines() if line.startswith(b"+")))
        check_content(patch.replace(b"\n+", b"\n"))
        scan(scanner, "--log-opts=-m " + " ".join(revisions))


def install(scanner):
    if subprocess.run(["git", "config", "--get", "core.hooksPath"], stdout=subprocess.DEVNULL).returncode == 0:
        raise SystemExit("Custom hooks directory detected. Integrate the checks manually.")
    hooks = Path(git("rev-parse", "--git-path", "hooks").decode().strip())
    if hooks.is_symlink():
        raise SystemExit("Refusing to install into a symlinked hooks directory.")
    hooks = hooks.resolve()
    hooks.mkdir(parents=True, exist_ok=True)
    names = {"pre-commit": "--staged", "pre-push": "--push"}
    if any((hooks / name).exists() or (hooks / name).is_symlink() for name in names):
        raise SystemExit("Existing hooks found. Keep them and integrate the checks manually.")
    dest = hooks / "dpm-privacy"
    dest.mkdir()
    # Local snapshots keep a checkout from silently changing the hook program.
    shutil.copyfile(__file__, dest / "privacy.py")
    executable = "gitleaks.exe" if os.name == "nt" else "gitleaks"
    shutil.copy(scanner, dest / executable)
    interpreter = shlex.quote(Path(sys.executable).as_posix())
    for name, mode in names.items():
        hook = hooks / name
        with hook.open("x", encoding="utf-8", newline="\n") as f:
            f.write('#!/bin/sh\nbase="$(dirname "$0")/dpm-privacy"\n')
            f.write(f'exec {interpreter} -I "$base/privacy.py" {mode} --scanner "$base/{executable}"\n')
        hook.chmod(0o755)
    print("Local Git checks enabled for this clone.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--install", action="store_true")
    mode.add_argument("--staged", action="store_true")
    mode.add_argument("--push", action="store_true")
    mode.add_argument("--ci", action="store_true")
    parser.add_argument("--scanner", default=shutil.which("gitleaks"))
    args = parser.parse_args()
    if not args.ci and not args.scanner:
        parser.error("Provide a trusted Gitleaks 8 binary with --scanner.")
    if args.install:
        install(args.scanner)
    elif args.push:
        check_push(args.scanner)
    else:
        check_index(None if args.ci else args.scanner)
