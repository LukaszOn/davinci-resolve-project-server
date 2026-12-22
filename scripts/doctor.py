"""Read the resolved Compose model privately. Never echo values, paths or Docker output."""
import argparse
import calendar
from datetime import datetime, timedelta, timezone
from ipaddress import ip_address, ip_network
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def valid_library(name):
    return bool(re.fullmatch(r"[a-zA-Z0-9_]{1,63}", name)) and name.lower() not in (
        "postgres", "template0", "template1", "all", "replication")


def valid_schedule(value):
    """Five cron fields, standard descriptors or a positive Go duration."""
    if not re.fullmatch(r"[a-zA-Z0-9*?/@., \t-]{1,512}", value):
        return False
    if value in ("@yearly", "@annually", "@monthly", "@weekly", "@daily", "@midnight", "@hourly"):
        return True
    if value.startswith("@every "):
        duration = value[7:]
        if not re.fullmatch(r"(?:[0-9]+(?:\.[0-9]+)?(?:ms|s|m|h))+", duration):
            return False
        scale = {"ms": 0.001, "s": 1, "m": 60, "h": 3600}
        seconds = sum(float(n) * scale[unit] for n, unit in
                      re.findall(r"([0-9]+(?:\.[0-9]+)?)(ms|s|m|h)", duration))
        return 0 < seconds < 2**63 / 1e9
    fields = value.upper().split()
    if len(fields) != 5:
        return False
    months = "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split()
    weekdays = "SUN MON TUE WED THU FRI SAT".split()
    values, wildcards = [], []
    for field, (low, high, names) in zip(fields, ((0, 59, []), (0, 23, []), (1, 31, []),
                                                  (1, 12, months), (0, 6, weekdays))):
        allowed = set()
        wildcard = False
        for part in field.split(","):
            span, sep, step = part.partition("/")
            if sep and (not re.fullmatch(r"[0-9]{1,6}", step) or not int(step)):
                return False
            stride = int(step) if sep else 1
            if span in ("*", "?"):
                wildcard |= stride == 1
                allowed.update(range(low, high + 1, stride))
                continue
            bounds = span.split("-")
            if len(bounds) > 2:
                return False
            start = None
            last = low
            for item in bounds:
                if item in names:
                    number = names.index(item) + low
                elif re.fullmatch(r"[0-9]{1,3}", item):
                    number = int(item)
                else:
                    return False
                if not last <= number <= high:
                    return False
                if start is None:
                    start = number
                last = number
            end = high if sep and len(bounds) == 1 else last
            allowed.update(range(start, end + 1, stride))
        values.append(allowed)
        wildcards.append(wildcard)
    # Cron matches either day field when both are restricted. Include leap days.
    if not wildcards[2] and not wildcards[4]:
        return True
    return any(min(values[2]) <= calendar.monthrange(2000, month)[1] for month in values[3])


def valid_zone(name):
    if name == "UTC":
        return True
    if not re.fullmatch(r"[A-Za-z0-9_+-]+(?:/[A-Za-z0-9_+-]+)*", name):
        return False
    try:
        ZoneInfo(name)
        return True
    except (ValueError, ZoneInfoNotFoundError):
        return False


def next_daily(schedule, zone, now=None):
    """Preview fixed daily schedules. Custom intervals depend on the running worker."""
    schedule = schedule.strip()
    if schedule in ("@daily", "@midnight"):
        schedule = "0 0 * * *"
    parts = schedule.split()
    if parts[2:] != ["*", "*", "*"] or not all(v.isdigit() for v in parts[:2]):
        return None
    minute, hour = map(int, parts[:2])
    tz = timezone.utc if zone == "UTC" else ZoneInfo(zone)
    utc = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).replace(second=0, microsecond=0)
    # Step through actual minutes so skipped and repeated local times work across DST changes.
    for _ in range(3 * 24 * 60):
        utc += timedelta(minutes=1)
        local = utc.astimezone(tz)
        if (local.hour, local.minute) == (hour, minute):
            return local
    return None


def password_ok(value):
    return len(value.strip()) >= 8 and not any(c in value for c in "\r\n\x00")


VPN_RANGES = tuple(map(ip_network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10")))


def vpn_address(value):
    try:
        addr = ip_address(value)
    except ValueError:
        return False
    return any(addr in network for network in VPN_RANGES)


def check(services, settings):
    errors, warnings = [], []
    db = services["postgres"]
    backups = services["pgbackups"]
    manager = "panel-setup" in services
    version = db["image"].rsplit(":", 1)[-1]
    version = re.sub(r"^\d+\.\d+\.\d+-pg", "", version)
    if version not in ("16", "17", "18"):
        errors.append("POSTGRES_VERSION must be 16, 17 or 18.")
    user = db["environment"]["POSTGRES_USER"]
    if user in ("dpm_backup_reader", "dpm_replica", "resolve_panel_members") or user.startswith((
            "pg_", "dpm_dump_", "resolve_lib_")) or not re.fullmatch(r"[a-z][a-z0-9_]{0,62}", user):
        errors.append("Use a separate, lowercase PostgreSQL administrator login.")
    passwords = ["POSTGRES_PASSWORD"]
    if "STANDBY_VPN_IP" in db["environment"]:
        passwords.append("REPLICATION_PASSWORD")
        if not re.fullmatch(r"[a-fA-F0-9]{64}", settings.get("REPLICATION_PASSWORD", "")):
            errors.append("Use 64 random hex digits for REPLICATION_PASSWORD.")
        vpn = [db["environment"].get(key) for key in ("PRIMARY_VPN_IP", "STANDBY_VPN_IP")]
        if not all(map(vpn_address, vpn)) or vpn[0] == vpn[1]:
            errors.append("Set two different private LAN or VPN IPv4 addresses.")
    if "pgadmin" in services:
        passwords.append("PGADMIN_DEFAULT_PASSWORD")
        email = services["pgadmin"]["environment"]["PGADMIN_DEFAULT_EMAIL"]
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email or ""):
            errors.append("Check PGADMIN_DEFAULT_EMAIL.")
    if manager:
        passwords.append("PANEL_ADMIN_PASSWORD")
        panel = services["resolve-panel"]["environment"]
        login = panel.get("PANEL_DB_USER") or "resolve_panel_agent"
        if (login in (user, "postgres", "dpm_backup_reader", "dpm_replica", "public", "all", "replication", "sameuser",
                      "samerole", "samegroup", "none", "current_user", "current_role", "session_user")
                or login.startswith(("pg_", "resolve_lib_", "dpm_dump_")) or login == "resolve_panel_members"
                or not re.fullmatch(r"[a-z][a-z0-9_]{0,62}", login)):
            errors.append("Choose a separate, non-reserved PANEL_DB_USER.")
        if not re.fullmatch(r"[1-9][0-9]{0,3}", panel["BACKUP_MAX_AGE_HOURS"]):
            errors.append("BACKUP_MAX_AGE_HOURS must be 1 to 9999.")
    seen = set()
    for key in passwords:
        value = settings.get(key, "")
        if not password_ok(value):
            errors.append(f"Set {key} to at least 8 characters.")
        elif value in seen:
            errors.append(f"Choose a unique password for {key}.")
        elif len(value) < 16:
            warnings.append(f"Prefer a random password of at least 16 characters for {key}.")
        seen.add(value)

    library = settings.get("RESOLVE_LIBRARY") or "studio"
    names = backups["environment"]["POSTGRES_DB"].split(",")
    if not valid_library(library) or not all(map(valid_library, names)) or len(set(names)) != len(names):
        errors.append("Check RESOLVE_LIBRARY and BACKUP_DATABASES. Use distinct library names without spaces.")
    if library not in names:
        warnings.append("BACKUP_DATABASES excludes RESOLVE_LIBRARY.")
    for key in ("BACKUP_KEEP_DAYS", "BACKUP_KEEP_WEEKS", "BACKUP_KEEP_MONTHS"):
        if not re.fullmatch(r"[1-9][0-9]{0,3}", backups["environment"][key]):
            errors.append(f"Check {key}. Use a positive retention period.")
    if not valid_schedule(backups["environment"]["SCHEDULE"]):
        errors.append("Check BACKUP_SCHEDULE. Use a five-field cron with a matching date or a supported alias.")
    if not valid_zone(backups["environment"].get("TZ", "UTC")):
        errors.append("Cannot verify TZ. Use UTC or a valid IANA zone. Install Python tzdata if missing.")

    used = set()
    for service in services.values():
        for port in service.get("ports", []):
            host = ip_address(port.get("host_ip") or "0.0.0.0")
            if not (host.is_loopback or vpn_address(host) or host in ip_network("fc00::/7")):
                errors.append("Choose a specific loopback, LAN or private VPN address.")
            elif not host.is_loopback and service is not db:
                warnings.append("An admin interface is on the network. Restrict it to a VPN or HTTPS proxy.")
            binding = (host, int(port["published"]))
            if binding in used or not 1 <= binding[1] <= 65535:
                errors.append("Check published ports for conflicts or invalid numbers.")
            used.add(binding)

    def mount(service, target):
        return next(v for v in service["volumes"] if v["target"] == target)

    data, archive = mount(db, "/var/lib/postgresql"), mount(backups, "/backups")
    if len({name.lower() for name in names}) != len(names):
        message = "Library names differ only by case. Use a case-sensitive backup destination."
        if archive["type"] == "bind" and os.name == "nt":
            errors.append(message)
        else:
            warnings.append(message)
    dirs = []
    for v in (data, archive):
        if v["type"] != "bind":
            continue
        location = Path(v["source"]).resolve()
        if location in (Path.home(), Path.cwd(), Path(location.anchor)) or Path.cwd().is_relative_to(location):
            errors.append("Use dedicated directories for data and backups.")
        parent = next(p for p in (location, *location.parents) if p.exists())
        if not parent.is_dir() or not os.access(parent, os.W_OK):
            errors.append("A storage directory is unavailable or not writable.")
        dirs.append((location, parent.stat().st_dev))
    if len(dirs) == 2:
        a, b = dirs
        if a[0].is_relative_to(b[0]) or b[0].is_relative_to(a[0]):
            errors.append("POSTGRES_DATA_DIR and BACKUP_DIR must be separate, non-nested directories.")
        elif a[1] == b[1]:
            warnings.append("Data and backups share a filesystem. Keep an off-host copy.")
    elif data["type"] == archive["type"] and data["source"] == archive["source"]:
        errors.append("Data and backups must use separate volumes.")
    else:
        warnings.append("Check Docker volume placement and keep an off-host backup.")
    if data["type"] == "bind":
        location = Path(data["source"])
        marker = location / version / "docker/PG_VERSION"
        if (location / ".dpm-store").exists() or (location / ".dpm-system").exists():
            errors.append("POSTGRES_DATA_DIR points to a backup folder. Check both storage paths.")
        if (location / "PG_VERSION").exists() or (marker.is_file() and
                marker.read_text(encoding="ascii").strip() != version) or (
                not marker.is_file() and any(location.glob("*/docker/PG_VERSION"))):
            errors.append("Existing PostgreSQL layout or major version differs. Migrate before starting.")
        if (not marker.is_file() and location.name == "postgres-" + version and location.parent.name == "data"
                and any(location.parent.glob("postgres-*/[0-9]*/docker/PG_VERSION"))):
            errors.append("Another default data directory exists. Check POSTGRES_VERSION before starting a new cluster.")
    if archive["type"] == "bind":
        location = Path(archive["source"])
        if (location / "PG_VERSION").exists() or any(location.glob("*/docker/PG_VERSION")):
            errors.append("BACKUP_DIR points to PostgreSQL data. Check both storage paths.")
    return errors, warnings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compose", help="Path to a standalone Docker Compose executable")
    parser.add_argument("-f", "--file", action="append", default=[])
    args = parser.parse_args()
    command = [args.compose] if args.compose else ["docker", "compose"]
    for file in args.file:
        command.extend(["-f", file])

    def config(*options):
        return subprocess.check_output(command + ["config", *options], stderr=subprocess.PIPE,
                                       timeout=30, encoding="utf-8")

    try:
        model = json.loads(config("--format", "json"))
        wanted = {v["environment"] for v in model.get("secrets", {}).values() if "environment" in v}
        wanted.add("RESOLVE_LIBRARY")
        settings = {}
        for line in config("--environment").splitlines():
            key, _, value = line.partition("=")
            if key in wanted:
                settings[key] = value
        errors, warnings = check(model["services"], settings)
    except (OSError, ValueError, KeyError, TypeError, StopIteration, subprocess.SubprocessError):
        print("ERROR  Cannot verify this Compose configuration. Check Compose, .env, paths and ports.")
        return 2
    print("OK     Docker Compose configuration loaded")
    for item in warnings:
        print("WARN  ", item)
    for item in errors:
        print("ERROR ", item)
    if errors:
        return 1
    print("OK     Credentials, library names, mounts and network settings checked")
    backup = model["services"]["pgbackups"]["environment"]
    zone = backup.get("TZ", "UTC")
    when = next_daily(backup["SCHEDULE"], zone)
    if when:
        print(f"PLAN   Next scheduled backup {when:%Y-%m-%d %H:%M} {zone} ({when:%z})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
