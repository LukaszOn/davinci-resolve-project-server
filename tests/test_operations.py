from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "panel/app"), str(ROOT / "scripts")]
import backup_status
import doctor
import notify


class OperationsTests(unittest.TestCase):
    def setUp(self):
        self.services = {
            "postgres": {"image": "postgres:18", "environment": {"POSTGRES_USER": "postgres"},
                         "volumes": [{"target": "/var/lib/postgresql", "source": "pgdata", "type": "volume"}]},
            "pgbackups": {"environment": {"POSTGRES_DB": "studio", "SCHEDULE": "30 2 * * *",
                                          "BACKUP_KEEP_DAYS": "7", "BACKUP_KEEP_WEEKS": "4", "BACKUP_KEEP_MONTHS": "6"},
                          "volumes": [{"target": "/backups", "source": "backups", "type": "volume"}]},
            "panel-setup": {},
            "resolve-panel": {"environment": {"BACKUP_MAX_AGE_HOURS": "36"}},
        }
        self.settings = {"POSTGRES_PASSWORD": "x" * 24, "PANEL_ADMIN_PASSWORD": "y" * 24}

    def test_doctor_checks_credentials_without_printing_them(self):
        self.assertFalse(doctor.check(self.services, self.settings)[0])
        self.settings["PANEL_ADMIN_PASSWORD"] = "x" * 24
        errors, _ = doctor.check(self.services, self.settings)
        self.assertTrue(errors)
        self.assertNotIn("x" * 24, str(errors))
        self.settings["PANEL_ADMIN_PASSWORD"] = "x"
        self.assertTrue(doctor.check(self.services, self.settings)[0])

    def test_runtime_tag_identifies_the_cluster_directory(self):
        db = self.services["postgres"]
        with tempfile.TemporaryDirectory() as work:
            data = Path(work)
            db["volumes"][0].update(type="bind", source=str(data))
            (data / "17/docker").mkdir(parents=True)
            (data / "17/docker/PG_VERSION").write_text("17\n")
            for major in ("16", "17", "18", "19", "invalid"):
                db["image"] = f"ghcr.io/lukaszon/davinci-project-manager-web:0.6.0-pg{major}"
                errors, _ = doctor.check(self.services, self.settings)
                self.assertEqual(bool(errors), major != "17", (major, errors))

    def test_backup_roles_cannot_be_used_as_administrators(self):
        for login in ("dpm_backup_reader", "dpm_dump_test", "dpm_replica"):
            with self.subTest(login=login):
                self.services["postgres"]["environment"]["POSTGRES_USER"] = login
                self.assertTrue(doctor.check(self.services, self.settings)[0])
                self.services["postgres"]["environment"]["POSTGRES_USER"] = "postgres"
                self.services["resolve-panel"]["environment"]["PANEL_DB_USER"] = login
                self.assertTrue(doctor.check(self.services, self.settings)[0])
                self.services["resolve-panel"]["environment"].pop("PANEL_DB_USER")

    def test_replication_settings(self):
        db = self.services["postgres"]
        db["environment"].update(PRIMARY_VPN_IP="100.64.0.1", STANDBY_VPN_IP="100.64.0.2")
        db["ports"] = [{"host_ip": "100.64.0.1", "published": "5432"}]
        self.assertTrue(doctor.check(self.services, self.settings)[0])
        self.settings["REPLICATION_PASSWORD"] = "ab" * 32
        self.assertFalse(doctor.check(self.services, self.settings)[0])
        for address in ("100.64.0.1", "0.0.0.0", "127.0.0.1", "10.0.0.1/24", "192.0.2.1", "100.128.0.1"):
            with self.subTest(address=address):
                db["environment"]["STANDBY_VPN_IP"] = address
                self.assertTrue(doctor.check(self.services, self.settings)[0])

    def test_case_collisions_depend_on_storage(self):
        worker = self.services["pgbackups"]
        worker["environment"]["POSTGRES_DB"] = "studio,Studio,sound"
        errors, warnings = doctor.check(self.services, self.settings)
        self.assertFalse(errors)
        self.assertTrue(any("only by case" in text for text in warnings))
        worker["volumes"][0].update(type="bind", source=str(ROOT / "copies"))
        with patch.object(doctor, "os", wraps=doctor.os) as local:
            local.name = "nt"
            self.assertTrue(any("only by case" in text for text in doctor.check(self.services, self.settings)[0]))
            worker["environment"]["POSTGRES_DB"] = "studio,Studio_2"
            self.assertFalse(doctor.check(self.services, self.settings)[0])

    def test_storage_layout_and_major_version_before_start(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            data = folder / "data/postgres-18"
            archive = folder / "backups"
            self.services["postgres"]["volumes"][0].update(type="bind", source=str(data))
            self.services["pgbackups"]["volumes"][0].update(type="bind", source=str(archive))
            def errors():
                return " ".join(doctor.check(self.services, self.settings)[0])
            self.assertEqual(errors(), "")
            old = data.parent / "postgres-17/17/docker"
            old.mkdir(parents=True)
            (old / "PG_VERSION").write_text("17\n")
            self.assertIn("POSTGRES_VERSION", errors())
            current = data / "18/docker"
            current.mkdir(parents=True)
            (current / "PG_VERSION").write_text("17\n")
            self.assertIn("major version", errors())
            (current / "PG_VERSION").write_text("18\n")
            self.assertEqual(errors(), "")
            archive.mkdir()
            (archive / "PG_VERSION").write_text("18\n")
            (data / ".dpm-system").touch()
            self.assertIn("BACKUP_DIR", errors())
            self.assertIn("POSTGRES_DATA_DIR", errors())

    def test_bind_only_to_loopback_private_lan_or_vpn(self):
        for address in ("127.0.0.1", "::1", "192.168.10.1", "172.31.0.2", "100.64.0.3", "fd01::1"):
            self.services["postgres"]["ports"] = [{"host_ip": address, "published": "5432"}]
            self.assertFalse(doctor.check(self.services, self.settings)[0], address)
        for address in ("0.0.0.0", "0.0.0.1", "192.0.2.1", "224.1.1.1", "::", "2001:db8::1"):
            self.services["postgres"]["ports"] = [{"host_ip": address, "published": "5432"}]
            self.assertTrue(doctor.check(self.services, self.settings)[0], address)

    def test_status_tracks_partial_reconfiguration(self):
        with tempfile.TemporaryDirectory() as work, patch.object(backup_status, "STATUS", Path(work)):
            folder = Path(work)
            (folder / "state").write_text("complete")
            (folder / ".libraries").write_text("studio,sound\n")
            state, rows = backup_status.snapshot(["studio"], 36)
            self.assertEqual((state, rows), ("outdated", []))
            self.assertIn("settings changed", notify.event(state, rows))
            self.assertEqual(backup_status.snapshot(["sound", "studio"], 36)[0], "complete")
            (folder / ".libraries").write_text("studio,invalid-name")
            self.assertEqual(backup_status.snapshot(["studio"], 36), ("unknown", []))
            (folder / ".source-conflict").touch()
            state, rows = backup_status.snapshot(["studio"], 36)
            self.assertEqual((state, rows), ("source_conflict", []))
            self.assertIn("source unavailable", notify.event(state, rows))

    def test_backup_settings_reject_invalid_names_duplicates_and_limits(self):
        self.assertEqual(backup_status.settings("", ""), ([], None))
        self.assertEqual(backup_status.settings("studio,Sound", "36"), (["studio", "Sound"], 36))
        for value in ("studio,studio", "studio,", ",audio", "sound, studio", "ALL", "postgres", "template1"):
            with self.assertRaises(ValueError):
                backup_status.settings(value, "36")
        for hours in ("", "0", "36.0", "10000", "x"):
            with self.assertRaises(ValueError):
                backup_status.settings("studio", hours)

    def test_backup_preview_uses_the_next_daily_run(self):
        now = datetime(2026, 12, 31, 2, 30, tzinfo=timezone.utc)
        self.assertEqual(doctor.next_daily("30 2 * * *", "UTC", now),
                         datetime(2027, 1, 1, 2, 30, tzinfo=timezone.utc))
        self.assertEqual(doctor.next_daily("@daily", "UTC", now),
                         datetime(2027, 1, 1, tzinfo=timezone.utc))
        self.assertIsNone(doctor.next_daily("@every 1h", "UTC", now))
        self.assertIsNone(doctor.next_daily("0 */4 * * *", "UTC", now))
        if doctor.valid_zone("Europe/Warsaw"):
            before = datetime(2026, 3, 29, 0, 30, tzinfo=timezone.utc)
            self.assertEqual(doctor.next_daily("30 2 * * *", "Europe/Warsaw", before).astimezone(timezone.utc),
                             datetime(2026, 3, 30, 0, 30, tzinfo=timezone.utc))

    def test_schedules_zones_and_reserved_names(self):
        for value in ("30 2 * * *", "*/15 0-23 * jan,mar mon-fri", "@daily", "@every 1h30m"):
            self.assertTrue(doctor.valid_schedule(value), value)
        for value in ("88 29 * * *", "@not-valid", "@every 0h", "@every 9999999999h", "*/0 * * * *", "1 4 * * 7",
                      "0 0 0 * *", "* * * 13 mon", "0 0 * * 4-2", "0 2 * *", "0,,3 * * * *"):
            self.assertFalse(doctor.valid_schedule(value), value)
        for name in ("all", "ALL", "replication", "Postgres", "Template1"):
            self.assertFalse(doctor.valid_library(name))
        self.assertTrue(doctor.valid_zone("UTC"))
        self.assertFalse(doctor.valid_zone("Nowhere/Example"))
        self.services["pgbackups"]["environment"].update(TZ="Nowhere/Example", SCHEDULE="@bogus")
        self.assertEqual(len(doctor.check(self.services, self.settings)[0]), 2)

    def test_schedule_must_match_a_calendar_day(self):
        for value in ("0 0 31 FEB *", "0 0 30-31 2 ?", "5 2 31 4,6,9,11 *", "5 2 31 APR */1"):
            self.assertFalse(doctor.valid_schedule(value), value)
        for value in ("0 0 29 FEB *", "0 0 31 FEB MON", "5 2 31 APR */2", "0 0 31 apr-jun *",
                      "0 0 29,31 2 *", "0 0 31 2/1 *"):
            self.assertTrue(doctor.valid_schedule(value), value)

    def test_worker_schedule_matches_preflight_without_starting_cron(self):
        bash = shutil.which("bash")
        if os.name == "nt":
            git = shutil.which("git")
            bash = Path(git).parents[1] / "bin/bash.exe" if git else None
        if not bash or not Path(bash).is_file():
            self.skipTest("Requires Bash and awk")
        script = (ROOT / "deployment/scheduler.sh").read_text(encoding="utf-8")
        start = script.index("valid_schedule()")
        validator = script[start:script.index("\nif ! valid_schedule ", start)]
        cases = [
            "30 2 * * *", "0 0 29 FEB *", "0 0 31 FEB MON", "5 2 31 APR */2", "0 0 31 apr-jun *",
            "0 0 31 2/1 *", "*/15 0-23 * jan,mar mon-fri", "@daily", "@weekly", "@every 1h30m",
            "@every 1.5s", "@every 7ms", "0 0 31 FEB *", "0 0 30-31 2 ?", "5 2 31 4,6,9,11 *",
            "5 2 31 APR */1", "77 2 * * *", "59 24 * * *", "1 4 * * 7", "0 2 * *", "0,,3 * * * *",
            "0 0 * * 4-2", "@bad", "@every 0h", "@every 9999999999h", "*/0 * * * *", "0 0 0 * *",
            "0 2 * abc sat", "0 0 * 13 mon", "0 0 * 8 wed/0", "*/9/2 * * * *", "", " "*513,
            " @daily", "@daily ", "@every  5m", "@every\t5m", "30 2\n* * *", "30 2 * * *\r",
        ]
        program = validator + '\nfor SCHEDULE; do if valid_schedule; then echo yes; else echo no; fi; done\n'
        output = subprocess.run([bash, "-s", "--", *cases], input=program.encode(), capture_output=True,
                                check=True, timeout=30)
        self.assertEqual(len(output.stdout.splitlines()), len(cases))
        for value, actual in zip(cases, output.stdout.splitlines()):
            self.assertEqual(actual, b"yes" if doctor.valid_schedule(value) else b"no", value)

    def test_unresponsive_worker_cannot_report_success(self):
        with tempfile.TemporaryDirectory() as work, patch.object(backup_status, "STATUS", Path(work)):
            folder = Path(work)
            (folder / "state").write_text("complete")
            beat = folder / ".heartbeat"
            beat.touch()
            os.utime(beat, (100, 100))
            state, rows = backup_status.snapshot(["studio"], 36)
            self.assertEqual(state, "offline")
            self.assertIn("not responding", notify.event(state, rows))
            beat.touch()
            self.assertEqual(backup_status.snapshot(["studio"], 36)[0], "complete")

    def test_reserved_names_and_mount_collisions(self):
        self.settings["RESOLVE_LIBRARY"] = "postgres"
        self.assertTrue(doctor.check(self.services, self.settings)[0])
        self.settings["RESOLVE_LIBRARY"] = "studio"
        self.services["pgbackups"]["volumes"][0]["source"] = "pgdata"
        self.assertTrue(doctor.check(self.services, self.settings)[0])
        for service, path in [("postgres", "data"), ("pgbackups", "data/copies")]:
            self.services[service]["volumes"][0].update(type="bind", source=str(ROOT / path))
        self.assertTrue(doctor.check(self.services, self.settings)[0])

    def test_restore_results_belong_to_one_archive(self):
        with tempfile.TemporaryDirectory() as work, patch.object(backup_status, "STATUS", Path(work)):
            def state(now=1700000010):
                return backup_status.archive("studio", 1, now)["state"]

            checked = Path(work) / "studio.checked"
            trial = Path(work) / "studio.restore"
            self.assertEqual(state(), "Pending")
            checked.write_text("1700000000 4096")
            self.assertEqual(state(), "Unknown")
            record = f"1700000000 4096 {'a' * 32} {'b' * 32} {'c' * 64}"
            checked.write_text(record)
            self.assertEqual(state(), "Checked")
            trial.write_text(record + " location")
            self.assertEqual(state(), "Check backup folder")
            self.assertIn("settings changed", notify.event("complete", [{"state": state()}]))
            trial.write_text(record + " failed")
            self.assertEqual(state(), "Restore failed")
            self.assertEqual(notify.event("complete", [{"state": state()}]), "Backup restore test failed.")
            trial.write_text(record + " restored")
            self.assertEqual(state(), "Restored")
            self.assertEqual(state(1700003601), "Overdue")
            for bad in ("", "malformed", record+" bad_result"):
                trial.write_text(bad)
                self.assertEqual(state(), "Unknown")
            trial.write_text(record + " restored")
            for field in ("a", "b", "c"):
                checked.write_text(record.replace(field, "d"))
                self.assertEqual(state(), "Checked")
            missing = Path(work) / "studio.missing"
            missing.touch()
            self.assertEqual(state(), "Archive missing")
            self.assertIn("failed", notify.event("complete", [{"state": state()}]))
            missing.unlink()
            checked.write_text("invalid")
            self.assertEqual(state(), "Unknown")

    def test_notification_does_not_send_names(self):
        message = notify.event("failed", [{"name": "private_fixture", "state": "Unknown"}])
        self.assertNotIn("private_fixture", message)
        with patch.object(notify, "HTTPSConnection") as client:
            client.return_value.getresponse.return_value.status = 204
            notify.post_webhook(notify.webhook_target("https://example.invalid/hooks"), message)
            self.assertNotIn("private_fixture", str(client.return_value.request.call_args))
            client.return_value.close.assert_called_once()
        with self.assertRaises(ValueError):
            notify.webhook_target("http://example.invalid")

    def test_bad_notification_settings_stop_without_revealing_secrets(self):
        smtp = dict(host="example.invalid", sender="a@example.invalid", recipient="b@example.invalid",
                    username="test", password="private_fixture")
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "alerts.json"
            for bad in (None, [], {}, {"webhook": 1}, {"webhook": "https://private_fixture@example.invalid/"},
                        {"webhook": "https://example.invalid:99999/"}, {"webhook": "https://example.invalid/#secret"},
                        {"smtp": [1]}, {"smtp": dict(smtp, port=-1)}, {"smtp": dict(smtp, sender="a\nb")}):
                path.write_text(json.dumps(bad))
                with self.assertRaises(SystemExit) as failure:
                    notify.channels_from(path)
                self.assertNotIn("private_fixture", str(failure.exception))
            path.write_text(json.dumps(dict(smtp=dict(smtp, port="465"), webhook="https://example.invalid/ok")))
            with patch.object(notify, "HTTPSConnection") as web, patch.object(notify.smtplib, "SMTP_SSL") as mail:
                web.return_value.getresponse.return_value.status = 204
                channels = notify.channels_from(path)
                self.assertEqual(set(channels), {"smtp", "webhook"})
                for send in channels.values():
                    send("trial")
                web.return_value.request.assert_called_once()
                mail.return_value.__enter__.return_value.send_message.assert_called_once()

    def test_notification_via_email_is_opt_in(self):
        config = dict(host="example.invalid", sender="a@example.invalid", recipient="b@example.invalid",
                      username="test", password="x" * 32)
        with patch.object(notify.smtplib, "SMTP_SSL") as smtp:
            notify.notify_email(config, "test")
            smtp.return_value.__enter__.return_value.send_message.assert_called_once()
