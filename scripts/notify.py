"""Optional local notifier. Messages contain no project names, paths, hosts or credentials."""
from email.message import EmailMessage
from functools import partial
from http.client import HTTPSConnection, HTTPException
import json
import os
from pathlib import Path
import smtplib
import ssl
import time
from urllib.parse import urlsplit

from backup_status import settings, snapshot

DELIVERY_ERRORS = (OSError, ValueError, HTTPException, smtplib.SMTPException)


def channels_from(path):
    """Share the same configuration for backup and replication notifications."""
    try:
        config = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise SystemExit("Cannot read notification settings. Check the file and JSON format.") from None
    if not isinstance(config, dict):
        raise SystemExit("Set an HTTPS webhook or SMTP configuration.")
    channels = {}
    if config.get("webhook") not in (None, ""):
        try:
            target = webhook_target(config["webhook"])
        except ValueError:
            raise SystemExit("Check the HTTPS webhook address.") from None
        channels["webhook"] = partial(post_webhook, target)
    if config.get("smtp") not in (None, ""):
        smtp = config["smtp"]
        fields = ("host", "username", "password", "sender", "recipient")
        if not isinstance(smtp, dict) or not all(isinstance(smtp.get(k), str) and smtp[k].strip()
                and not any(c in smtp[k] for c in "\r\n\x00") for k in fields):
            raise SystemExit("Check SMTP host, credentials, sender and recipient.")
        port = smtp.get("port", 465)
        if isinstance(port, str) and port.isascii() and port.isdigit() and len(port) <= 5:
            port = smtp["port"] = int(port)
        if type(port) is not int or not 1 <= port <= 65535:
            raise SystemExit("Set the SMTP port to a number from 1 to 65535.")
        channels["smtp"] = partial(notify_email, smtp)
    if not channels:
        raise SystemExit("Set an HTTPS webhook or SMTP configuration.")
    return channels


def webhook_target(url):
    if not isinstance(url, str) or any(c.isspace() or ord(c) < 32 for c in url):
        raise ValueError("Invalid webhook address")
    target = urlsplit(url)
    if (target.scheme != "https" or not target.hostname or target.username is not None
            or target.fragment or target.port == 0):
        raise ValueError("An HTTPS webhook is required")
    return target


def post_webhook(target, message):
    # Same body works for Discord and generic webhooks. Never follow redirects.
    client = HTTPSConnection(target.hostname, target.port or 443, timeout=10)
    path = (target.path or "/") + ("?" + target.query if target.query else "")
    try:
        client.request("POST", path, json.dumps({"content": message}),
                       {"Content-Type": "application/json", "User-Agent": "DPM-Backup-Notifier/1"})
        if not 200 <= client.getresponse().status < 300:
            raise OSError("Notification rejected")
    finally:
        client.close()


def notify_email(config, message):
    mail = EmailMessage()
    mail["Subject"] = "Resolve library backup"
    mail["From"] = config["sender"]
    mail["To"] = config["recipient"]
    mail.set_content(message)
    with smtplib.SMTP_SSL(config["host"], config.get("port", 465), timeout=10,
                          context=ssl.create_default_context()) as server:
        server.login(config["username"], config["password"])
        server.send_message(mail)


def event(state, rows):
    if state == "source_conflict":
        return "Backup source unavailable or changed. Check backup-setup and storage."
    if state == "offline":
        return "Backup service is not responding. Check pgbackups."
    if any(r["state"] == "Restore failed" for r in rows):
        return "Backup restore test failed."
    if state in ("failed", "unknown") or any(r["state"] in ("Unknown", "Archive missing") for r in rows):
        return "Backup failed or status unavailable."
    if state == "outdated" or any(r["state"] == "Check backup folder" for r in rows):
        return "Backup settings changed. Update the full Compose project."
    if state == "unscheduled":
        return "Backup schedule or time zone invalid. Manual backups only."
    if any(r["state"] == "Overdue" for r in rows):
        return "Backup overdue."
    if state == "complete" and all(r["state"] in ("Checked", "Restored") for r in rows):
        return "Backup archives checked successfully."
    return None


def main():
    channels = channels_from(Path("/run/secrets/notifications"))
    try:
        names, hours = settings(os.environ["BACKUP_DATABASES"], os.environ["BACKUP_MAX_AGE_HOURS"])
        if not names:
            raise ValueError
    except (ValueError, KeyError):
        raise SystemExit("Check BACKUP_DATABASES and BACKUP_MAX_AGE_HOURS.") from None
    delivered = {}
    started = time.monotonic()
    while True:
        state, rows = snapshot(names, hours)
        message = event(state, rows)
        if message is None and any(r["state"] == "Pending" for r in rows) and time.monotonic() - started > hours * 3600:
            message = "Backup overdue."
        if message:
            for channel, send in channels.items():
                if delivered.get(channel) == message:
                    continue
                try:
                    send("Project Server for DaVinci Resolve — " + message)
                    delivered[channel] = message
                except DELIVERY_ERRORS:
                    print("Notification failed. Retrying in five minutes.", flush=True)
        time.sleep(300)


if __name__ == "__main__":
    main()
