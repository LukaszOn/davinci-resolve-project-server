"""Panel checks use synthetic settings and never connect to the user's database."""
import io
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "panel" / "app"))
PASSWORD = secrets.token_urlsafe(24)
KEY = secrets.token_hex(32)
with patch.object(os, "environ", {
    "PANEL_SESSION_KEY": KEY, "PANEL_ADMIN_PASSWORD": PASSWORD,
    "PANEL_DB_PASSWORD": secrets.token_hex(32), "PANEL_MANAGED_LIBRARY": "studio",
}):
    import app
    import settings


class PanelTests(unittest.TestCase):
    def setUp(self):
        app.app.testing = True
        self.client = app.app.test_client()
        max_age = patch.object(app, "MAX_AGE", 36)
        max_age.start()
        self.addCleanup(max_age.stop)
        app.FAILED_LOGINS.clear()
        db = patch.object(app, "database")
        self.connect = db.start()
        self.addCleanup(db.stop)
        directory = patch.object(app, "read_directory", return_value=(["studio"], []))
        self.directory = directory.start()
        self.addCleanup(directory.stop)
        self.editor = dict(username="editor", label="Editor", account_role="collaborator",
                           login_oid=10001, enabled=True, libraries=["studio"], has_avatar=False,
                           member_revision="324")
        people = patch.object(app, "read_people", return_value=[self.editor])
        self.people = people.start()
        self.addCleanup(people.stop)

    def csrf(self):
        with self.client.session_transaction() as session:
            return session["csrf"]

    def login(self):
        self.assertEqual(self.client.get("/login").status_code, 200)
        result = self.client.post("/login", data=dict(username="admin", password=PASSWORD, csrf=self.csrf()))
        self.assertEqual(result.status_code, 302)
        self.assertEqual(self.client.get("/").status_code, 200)

    def submit(self, action, **data):
        fields = dict(username="editor", csrf=self.csrf(), action=action,
                      revision=app.member_revision(self.editor), account_role="collaborator")
        return self.client.post("/people", data={**fields, **data}, follow_redirects=True)

    def test_selected_user_must_be_visible_and_explicit_selection_never_switches(self):
        self.login()
        self.directory.return_value = (["studio", "sound"], [self.editor])
        self.assertIn(b'name="revision"', self.client.get("/?osoba=editor").data)
        for query in ("osoba=editor&q=other", "osoba=editor&biblioteka=sound", "osoba=removed"):
            with self.subTest(query=query):
                page = self.client.get("/?" + query).data
                self.assertNotIn(b'name="revision"', page)
                self.assertNotIn(b'data-open-dialog="delete-person"', page)
        self.assertIn(b"currently unavailable", self.client.get("/?biblioteka=gone", follow_redirects=True).data)

    def test_stale_account_actions_are_rejected_before_writing(self):
        self.login()
        execute = self.connect.return_value.__enter__.return_value.execute
        for current in ([], [dict(self.editor, login_oid=20001)], [dict(self.editor, member_revision="325")],
                        [dict(self.editor, libraries=[])], [dict(self.editor, enabled=False)]):
            self.people.return_value = current
            for action in ("delete", "password", "grant", "revoke", "disable", "enable", "edit"):
                with self.subTest(action=action, current=current):
                    execute.reset_mock()
                    page = self.submit(action, label="New", confirm="editor", generate_password="1", library="studio")
                    self.assertIn(b"has changed or no longer exists", page.data)
                    execute.assert_called_once_with("SELECT pg_advisory_xact_lock(912780041)")
        self.people.return_value = [self.editor]
        self.assertIn(b"has changed", self.submit("enable", revision="").data)

    def test_delete_requires_exact_login_and_preserves_filters(self):
        self.login()
        for confirm in ("", "Editor", "editor2"):
            self.assertIn(b"Nothing was changed", self.submit("delete", confirm=confirm).data)
        self.connect.assert_not_called()
        self.connect.return_value.__enter__.return_value.execute.return_value.fetchone.return_value = None
        page = self.submit("delete", confirm="editor", biblioteka="studio", q="edit")
        self.assertIn(b"Account deleted", page.data)
        self.assertEqual(page.request.args.to_dict(), {"q": "edit", "biblioteka": "studio"})

    def test_owner_deletion_explains_reserved_login(self):
        self.login()
        self.connect.return_value.__enter__.return_value.execute.return_value.fetchone.return_value = {"exists": 1}
        page = self.submit("delete", confirm="editor")
        self.assertIn(b"username remains reserved", page.data)
        self.assertNotIn(b"Account deleted.", page.data)

    def test_revoked_administrator_cannot_write_from_open_tab(self):
        self.login()
        with self.client.session_transaction() as session:
            session.update(principal="owner", identity=[100, 1])
        conn = self.connect.return_value.__enter__.return_value
        with patch.object(app, "panel_administrator", return_value=None) as verify:
            result = self.submit("disable")
            verify.assert_called_once_with("owner", conn)
        conn.execute.assert_called_once_with("SELECT pg_advisory_xact_lock(912780041)")
        self.people.assert_not_called()
        self.assertEqual(result.request.path, "/login")

    def test_blank_password_reset_requires_explicit_generation(self):
        self.login()
        self.assertIn(b"choose to generate", self.submit("password").data)
        for password in ("x", " " * 8, "\x00" * 10):
            self.assertIn(b"Enter the same", self.submit("password", password=password, password_confirmation=password).data)
        self.connect.assert_not_called()
        page = self.submit("password", generate_password="1")
        self.assertIn(b'id="new-password"', page.data)
        self.assertEqual(page.headers["Cache-Control"], "no-store")

    def test_oversize_form_and_missing_role_do_not_write(self):
        self.login()
        page = self.submit("create", label="Test", avatar=(io.BytesIO(b"x" * 153600), "avatar.jpg"))
        self.assertEqual(page.status_code, 413)
        self.assertIn(b"Nothing was saved", page.data)
        self.assertIn(b"Check the display name", self.submit("edit", label="Name", account_role="").data)
        self.assertIn(b"Check the display name", self.submit("edit", label="A\x00B").data)
        self.connect.assert_not_called()

    def test_password_rotation_rejects_existing_session(self):
        self.login()
        with patch.object(os, "environ", {"PANEL_SESSION_KEY": KEY}):
            self.assertEqual(settings.signing_key(PASSWORD.encode()), app.app.secret_key)
            with patch.dict(app.app.config, SECRET_KEY=settings.signing_key(secrets.token_bytes(32))):
                self.assertEqual(self.client.get("/").status_code, 302)

    def test_integrated_admin_hash_and_rotation(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            source, verifier = folder / "secret", folder / "admin.hash"
            writer = {"PANEL_ADMIN_PASSWORD_FILE": str(source)}
            panel = {"PANEL_ADMIN_HASH_FILE": str(verifier), "PANEL_SESSION_KEY": KEY}
            source.write_text(PASSWORD)
            with patch.object(os, "environ", writer):
                settings.prepare_admin_hash(verifier)
                initial = verifier.read_bytes()
                self.assertNotIn(PASSWORD.encode(), initial)
                settings.prepare_admin_hash(verifier)
                self.assertEqual(verifier.read_bytes(), initial)
            with patch.object(os, "environ", panel):
                old_key, verify = settings.admin_credentials()
                self.assertTrue(verify(PASSWORD))
            replacement = secrets.token_urlsafe(24)
            source.write_text(replacement)
            with patch.object(os, "environ", writer):
                settings.prepare_admin_hash(verifier)
            with patch.object(os, "environ", panel):
                new_key, verify = settings.admin_credentials()
                self.assertNotEqual(new_key, old_key)
                self.assertFalse(verify(PASSWORD))
                self.assertTrue(verify(replacement))
            with patch.object(os, "environ", {**panel, **writer}):
                with self.assertRaises(RuntimeError):
                    settings.admin_credentials()

    def test_readiness_waits_for_registered_library(self):
        query = self.connect.return_value.__enter__.return_value.execute
        query.return_value.fetchone.return_value = None
        self.assertEqual(self.client.get("/readyz").status_code, 503)
        self.assertEqual(query.call_args.args[1], ("studio", "studio"))
        query.return_value.fetchone.return_value = {"name": "studio"}
        for url in ("/readyz", "/healthz"):
            self.assertEqual(self.client.get(url).status_code, 200)

    def test_outage_and_login_are_distinguishable(self):
        self.connect.side_effect = app.psycopg.OperationalError("synthetic outage")
        for url in ("/login", "/livez"):
            self.assertEqual(self.client.get(url).status_code, 200)
        for url in ("/readyz", "/healthz"):
            self.assertEqual(self.client.get(url).status_code, 503)

    def test_csrf_logout_and_polish(self):
        self.login()
        self.assertEqual(self.client.post("/people", data={"action": "create"}).status_code, 400)
        self.client.post("/language", data=dict(csrf=self.csrf(), language="pl"))
        page = self.client.get("/")
        self.assertIn(b'lang="pl"', page.data)
        self.assertEqual(page.headers["Cache-Control"], "no-store")
        self.client.post("/logout", data=dict(csrf=self.csrf()))
        self.assertEqual(self.client.get("/").status_code, 302)

    def test_photo_editor_does_not_send_original_file(self):
        self.login()
        page = self.client.get("/")
        self.assertIn(b'photo-editor', page.data)
        self.assertIn(b'avatar.js', page.data)
        self.assertIn(b'accept="image/png,image/jpeg,image/webp"', page.data)
        self.assertNotIn(b'name="avatar"', page.data)
        self.assertIn("img-src 'self'", page.headers["Content-Security-Policy"])

    def test_photo_change_preserves_or_clears_explicitly(self):
        self.login()
        conn = self.connect.return_value.__enter__.return_value
        for clear in ("0", "1"):
            self.submit("edit", label="Editor", clear_photo=clear)
            self.assertEqual(conn.execute.call_args.args[1][-2:], (None, clear == "1"))
        with patch.object(app, "avatar_type", return_value="image/jpeg"):
            payload = b"x" * app.MAX_AVATAR
            response = self.submit("edit", label="Editor", avatar=(io.BytesIO(payload), "avatar.jpg"))
            self.assertIn(b"Account changes saved", response.data)
            self.assertEqual(conn.execute.call_args.args[1][-2:], (payload, False))

    def test_bad_photo_preserves_existing_account(self):
        self.login()
        for data in (b"not an image", b"\xff\xd8\xff" + b"x" * (app.MAX_AVATAR - 4) + b"\xff\xd9"):
            page = self.submit("edit", label="Editor", avatar=(io.BytesIO(data), "avatar.jpg"))
            self.assertIn(b"Select a PNG or JPEG", page.data)
        self.connect.assert_not_called()

    def test_unknown_database_error_is_not_displayed(self):
        self.login()
        with patch.object(app, "apply", side_effect=app.errors.RaiseException("private details")):
            page = self.submit("enable")
        self.assertNotIn(b"private details", page.data)
        self.assertIn(b"Could not confirm", page.data)

    def test_requires_named_login(self):
        self.client.get("/login")
        result = self.client.post("/login", data=dict(password=PASSWORD, csrf=self.csrf()))
        self.assertEqual(result.status_code, 401)

    def test_revoked_administrator(self):
        self.login()
        with self.client.session_transaction() as session:
            session.update(principal="tester", identity=[100, 1])
        with patch.object(app, "panel_administrator", return_value={"login_oid": 100, "auth_version": 2}):
            self.assertEqual(self.client.get("/").status_code, 302)
        self.assertEqual(self.client.get("/").status_code, 302)

    def test_secret_source_is_unambiguous(self):
        with patch.object(os, "environ", {"TEST_SETTING": "a" * 64, "TEST_SETTING_FILE": "unused"}):
            with self.assertRaises(RuntimeError):
                settings.secret_setting("TEST_SETTING")

    def test_backup_page_and_queue(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            request = folder / "run"
            with (patch.object(app, "BACKUP_LIBRARIES", ["studio"]),
                  patch.object(app.backup_status, "STATUS", folder),
                  patch.object(app.backup_status, "REQUEST", request)):
                self.assertEqual(self.client.get("/backups").status_code, 302)
                self.login()
                self.assertIn(b"Waiting for the first backup", self.client.get("/backups").data)
                plan = folder / ".schedule"
                plan.write_text("@every 8s\nUTC\n")
                self.assertIn(b"@every 8s", self.client.get("/backups").data)
                for bad in ("", "88 3 * * *\nUTC", "30 2 * * *\n../bad", "one\ntwo\nthree"):
                    plan.write_text(bad)
                    self.assertIn(b"Schedule unavailable", self.client.get("/backups").data)
                plan.write_text("@daily\nUTC\n")
                self.assertIn(b"Every day at 00:00", self.client.get("/backups").data)
                plan.write_text("30 2 * * *\nEurope/Warsaw\n")
                self.assertIn(b"Every day at 02:30", self.client.get("/backups").data)
                self.assertEqual(self.client.post("/backups").status_code, 400)
                self.assertFalse(request.exists())
                response = self.client.post("/backups", data=dict(csrf=self.csrf()), follow_redirects=True)
                self.assertIn(b"Backup queued", response.data)
                self.assertEqual(request.read_bytes(), b"")
                self.assertFalse(app.backup_status.enqueue())
                request.unlink()
                (folder / "state").write_text("complete")
                no_schedule = folder / ".no-schedule"
                no_schedule.touch()
                page = self.client.get("/backups").data
                self.assertIn(b"No matching date", page)
                self.assertNotIn(b"Every day", page)
                self.assertNotIn(b"finished successfully", page)
                no_schedule.unlink()
                (folder / "studio.checked").write_text(f"{int(time.time())} 2097152 {'a' * 32} {'b' * 32} {'c' * 64}")
                page = self.client.get("/backups").data
                self.assertIn(b"2.0 MiB", page)
                self.assertIn(b"Checked", page)
                current = (folder / "studio.checked").read_text()
                (folder / "studio.restore").write_text(current + " failed")
                page = self.client.get("/backups").data
                self.assertIn(b"A test restore failed", page)
                self.assertNotIn(b"finished successfully", page)
                missing = folder / "studio.missing"
                missing.touch()
                page = self.client.get("/backups").data
                self.assertIn(b"No verified backup here", page)
                self.assertNotIn(b"finished successfully", page)
                missing.unlink()
                (folder / "studio.checked").write_text("1 128 " + current.split(" ", 2)[2])
                page = self.client.post("/language", data=dict(
                    csrf=self.csrf(), language="pl", section="backups"), follow_redirects=True)
                self.assertIn(b"Nieaktualna", page.data)
                self.assertIn(b"Codziennie o 02:30", page.data)
                self.assertIn(b"Europe/Warsaw", page.data)
                (folder / "studio.checked").write_text("invalid")
                self.assertIn(b"Brak danych", self.client.get("/backups").data)

    def test_partial_update_disables_stale_panel_action(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            with (patch.object(app, "BACKUP_LIBRARIES", ["studio"]),
                  patch.object(app.backup_status, "STATUS", folder),
                  patch.object(app.backup_status, "REQUEST", folder / "run")):
                self.login()
                (folder / "state").write_text("complete")
                (folder / ".libraries").write_text("studio,sound")
                page = self.client.post("/backups", data=dict(csrf=self.csrf()), follow_redirects=True).data
                self.assertIn(b"docker compose up -d", page)
                self.assertNotIn(b"finished successfully", page)
                self.assertFalse((folder / "run").exists())
                (folder / ".libraries").write_text("studio")
                record = f"{int(time.time())} 2048 {'a' * 32} {'b' * 32} {'c' * 64}"
                (folder / "studio.checked").write_text(record)
                (folder / "studio.restore").write_text(record + " location")
                page = self.client.get("/backups").data
                self.assertIn(b"Check backup folder", page)
                self.assertNotIn(b"Restore failed", page)
                (folder / "studio.restore").write_text(record + " restored")
                self.assertIn(b"finished successfully", self.client.get("/backups").data)
                (folder / ".heartbeat").touch()
                os.utime(folder / ".heartbeat", (100, 100))
                page = self.client.post("/backups", data=dict(csrf=self.csrf()), follow_redirects=True).data
                self.assertIn(b"service is not responding", page)
                self.assertNotIn(b"finished successfully", page)
                self.assertFalse((folder / "run").exists())

    def test_partial_backup_does_not_hide_the_failed_library(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            with (patch.object(app, "BACKUP_LIBRARIES", ["sound", "studio"]),
                  patch.object(app.backup_status, "STATUS", folder),
                  patch.object(app.backup_status, "REQUEST", folder / "run")):
                self.login()
                (folder / "state").write_text("failed")
                (folder / "results").write_text("sound access\nstudio ok\n")
                for name in ("studio", "sound"):
                    (folder / (name + ".checked")).write_text(f"{int(time.time())} 2048 {'a' * 32} {'b' * 32} {'c' * 64}")
                page = self.client.get("/backups").data
                self.assertIn(b"1 of 2 backups completed", page)
                self.assertIn(b"Library unavailable", page)
                self.assertNotIn(b"finished successfully", page)
                page = self.client.post("/language", data=dict(
                    csrf=self.csrf(), language="pl", section="backups"), follow_redirects=True)
                self.assertIn(b"Wykonano 1 z 2 kopii", page.data)
                (folder / "results").write_text("sound busy\nstudio ok\n")
                self.assertIn(b"Biblioteka zaj", self.client.get("/backups").data)
                (folder / "results").write_text("sound conflict\nstudio ok\n")
                self.assertIn(b"Konflikt nazw kopii", self.client.get("/backups").data)
                (folder / "results").write_text("sound replaced\nstudio ok\n")
                self.assertIn(b"Inna biblioteka. Zachowaj stare kopie.", self.client.get("/backups").data)
                (folder / "results").write_text("other ok\nstudio ok\n")
                self.assertNotIn(b"Wykonano", self.client.get("/backups").data)

    def test_no_backup_controls_in_standalone_panel(self):
        self.login()
        self.assertEqual(self.client.get("/backups").status_code, 404)
        self.assertNotIn(b"/backups", self.client.get("/").data)

    def test_bad_backup_settings_do_not_break_accounts_or_enqueue(self):
        with patch.object(app, "BACKUP_LIBRARIES", None), patch.object(app.backup_status, "enqueue") as enqueue:
            self.login()
            self.assertIn(b"/backups", self.client.get("/").data)
            result = self.client.post("/backups", data=dict(csrf=self.csrf()))
            self.assertEqual(result.status_code, 503)
            self.assertIn(b"BACKUP_DATABASES", result.data)
            self.assertIn(b"disabled", result.data)
            enqueue.assert_not_called()

    def test_audit_contains_no_personal_details(self):
        with app.app.test_request_context("/"), self.assertLogs("dpm.audit", level="INFO") as logs:
            app.session.update(principal="synthetic_owner")
            app.audit("password", "saved", "synthetic_editor")
        self.assertIn("action=password", logs.output[0])
        self.assertNotIn("synthetic", logs.output[0])
        self.assertNotIn(PASSWORD, logs.output[0])


class ConfigurationTests(unittest.TestCase):
    def test_read_only_service_login_and_never_overwrite_secrets(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            sentinel = secrets.token_hex(32)
            (folder / ".env").write_text(f"POSTGRES_PASSWORD={sentinel}\nPANEL_DB_USER=custom_panel\n")
            command = [sys.executable, str(ROOT / "panel/configure.py"), "init",
                       "--db-host", "postgres", "--output", "panel.env"]
            env = {k: v for k, v in os.environ.items() if k != "PANEL_DB_USER"}
            subprocess.run(command, cwd=work, env=env, check=True, capture_output=True)
            generated = (folder / "panel.env").read_text()
            self.assertIn("PANEL_DB_USER=custom_panel\n", generated)
            self.assertNotIn(sentinel, generated)
            self.assertNotEqual(subprocess.run(command, cwd=work, env=env, capture_output=True).returncode, 0)
            self.assertEqual(generated, (folder / "panel.env").read_text())
