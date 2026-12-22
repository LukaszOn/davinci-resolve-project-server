"""Only read status records. Never mount archives or the Docker socket in the panel."""
from datetime import datetime, timezone
from pathlib import Path
import re
import time

STATUS = Path("/status")
REQUEST = Path("/requests/run")


def libraries(value):
    names = value.split(",") if value else []
    if len(set(names)) != len(names) or not all(
        re.fullmatch(r"[a-zA-Z0-9_]{1,63}", name)
        and name.lower() not in ("postgres", "template0", "template1", "replication", "all")
        for name in names
    ):
        raise ValueError("Invalid BACKUP_DATABASES.")
    return names


def settings(value, age):
    if not value:
        return [], None
    if not re.fullmatch(r"[1-9][0-9]{0,3}", age):
        raise ValueError("Invalid BACKUP_MAX_AGE_HOURS.")
    return libraries(value), int(age)


def schedule():
    """Read the actual worker setting, including the time zone, after a partial update."""
    try:
        spec, zone = (STATUS / ".schedule").read_text(encoding="ascii").splitlines()
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return {"error": True}
    if not re.fullmatch(r"[A-Za-z0-9_+-]+(?:/[A-Za-z0-9_+-]+)*", zone) or not re.fullmatch(
            r"[a-zA-Z0-9*?/@., \t-]{1,512}", spec):
        return {"error": True}
    if spec in ("@daily", "@midnight"):
        spec = "0 0 * * *"
    parts = spec.split()
    if len(parts) == 5 and parts[2:] == ["*", "*", "*"] and all(s.isdigit() for s in parts[:2]):
        minute, hour = map(int, parts[:2])
        if hour > 23 or minute > 59:
            return {"error": True}
        return {"daily": f"{hour:02}:{minute:02}", "zone": zone}
    return {"custom": spec, "zone": zone}


def archive(name, max_age, now):
    row = dict(name=name, state="Pending", timestamp="—", size="—", error=None)
    try:
        if (STATUS / f"{name}.missing").is_file():
            row["state"] = "Archive missing"
            return row
        text = (STATUS / f"{name}.checked").read_text(encoding="ascii")
        timestamp, size, store, run, digest = text.split()
        if not (re.fullmatch(r"[a-f0-9]{32}", store) and re.fullmatch(r"[a-f0-9]{32}", run)
                and re.fullmatch(r"[a-f0-9]{64}", digest)):
            raise ValueError
        timestamp, size = int(timestamp), int(size)
        if not 0 < size < 2**63 or timestamp > now + 60 or timestamp < 1:
            raise ValueError
        stamp = datetime.fromtimestamp(timestamp, timezone.utc)
    except FileNotFoundError:
        return row
    except (ValueError, OverflowError, OSError):
        row["state"] = "Unknown"
        return row
    state = "Overdue" if now - timestamp > max_age * 3600 else "Checked"
    try:
        trial = (STATUS / f"{name}.restore").read_text(encoding="ascii").strip()
        previous, outcome = trial.rsplit(maxsplit=1)
        if not re.fullmatch(r"[0-9]+ [0-9]+ [a-f0-9]{32} [a-f0-9]{32} [a-f0-9]{64}", previous):
            raise ValueError
        if previous == text.strip():
            if outcome == "location":
                state = "Check backup folder"
            elif outcome == "failed":
                state = "Restore failed"
            elif outcome != "restored":
                state = "Unknown"
            elif state == "Checked":
                state = "Restored"
    except FileNotFoundError:
        pass  # The restore profile is optional.
    except (OSError, ValueError):
        state = "Unknown"
    return dict(name=name, state=state, error=None,
                timestamp=stamp.strftime("%Y-%m-%d %H:%M UTC"),
                size=f"{size / 1048576:.1f} MiB" if size >= 1048576 else f"{(size+1023)//1024} KiB")


def snapshot(names, max_age):
    now = time.time()
    if (STATUS / ".source-conflict").is_file():
        return "source_conflict", []
    try:
        state = (STATUS / "state").read_text(encoding="ascii").strip()
    except FileNotFoundError:
        state = "pending"
    except (OSError, ValueError):
        state = "unknown"
    if state not in {"pending", "running", "complete", "failed"}:
        state = "unknown"
    try:
        active = libraries((STATUS / ".libraries").read_text(encoding="ascii").strip())
        if set(active) != set(names):
            return "outdated", []
    except FileNotFoundError:
        pass
    except (OSError, ValueError):
        return "unknown", []
    rows = [archive(name, max_age, now) for name in names]
    try:
        if abs(now - (STATUS / ".heartbeat").stat().st_mtime) > 90:
            return "offline", rows
    except FileNotFoundError:
        pass  # Workers before this release have no heartbeat.
    except OSError:
        return "unknown", rows
    if state == "failed":
        # A previous archive can still be valid after a failed attempt.
        labels = {"ok": "", "access": "Library unavailable", "busy": "Library busy",
                  "dump": "Backup failed", "check": "Archive check failed", "conflict": "Backup name conflict",
                  "replaced": "Different library. Keep the old archives."}
        try:
            lines = (STATUS / "results").read_text(encoding="ascii").splitlines()
            results = dict(line.split() for line in lines)
            if len(lines) == len(names) and set(results) == set(names) and all(v in labels for v in results.values()):
                for row in rows:
                    row["error"] = labels[results[row["name"]]]
        except (OSError, ValueError):
            pass
    if state in {"pending", "complete"} and (STATUS / ".no-schedule").is_file():
        state = "unscheduled"
    return state, rows


def enqueue():
    # One fixed marker, with no arguments or user-supplied path.
    try:
        REQUEST.touch(mode=0o600, exist_ok=False)
    except FileExistsError:
        return False
    return True
