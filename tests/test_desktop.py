"""Verify the public catalog consumed by the desktop setup wizard."""
from pathlib import Path
import re
import sys
from textwrap import indent
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from desktop import templates
from compose import render


class DesktopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.parts = templates()

    def test_database_and_backup_use_the_same_patched_runtime(self):
        prefix = "ghcr.io/lukaszon/davinci-project-manager-web:0.6.0-pg"
        for text in (render(), render(local=True), render(manager=True)):
            self.assertEqual(text.count("image: " + prefix + "${POSTGRES_VERSION:-18}"), 4)
            self.assertNotIn("postgres-backup-local", text)
            self.assertNotIn("image: postgres:", text)
        for role in ("single", "primary", "standby", "writer", "restore", "verify"):
            self.assertIn(prefix, self.parts[role], role)
            self.assertNotIn("FROM postgres:", self.parts[role])
        for name in ("standby.yml", "writer.yml", "return-volume.sh"):
            self.assertIn(prefix, (ROOT / "replication" / name).read_text(encoding="utf-8"))

    def test_self_contained_builds_without_host_files(self):
        for name, template in self.parts.items():
            with self.subTest(name=name):
                self.assertNotIn("context:", template)
                self.assertNotRegex(template, r"(?m)^\s*- \./")
                self.assertNotIn("docker.sock", template)
                self.assertNotRegex(template, r"@[A-Z_]+@")
                inline = False
                for line in template.splitlines():
                    if inline:
                        inline = line.strip() != "DPM_END"
                    elif re.match(r"^\s*(ADD|COPY) ", line, re.I):
                        self.assertTrue(line.strip().startswith("COPY --chmod=0644 <<'DPM_END' "))
                        inline = True
                self.assertFalse(inline)

    def test_credentials_and_ports_are_separate(self):
        standby = self.parts["standby"]
        for role in ("single", "primary"):
            self.assertIn('published: "${POSTGRES_PORT:-5432}"', self.parts[role])
        self.assertIn('PRIMARY_PORT: ${PRIMARY_PORT:-5432}', standby)
        self.assertIn('port=$$port user=dpm_replica', standby)
        self.assertNotIn("    ports:", standby)
        self.assertNotIn("POSTGRES_PASSWORD", standby)
        self.assertIn('command: ["bootstrap"]', standby)
        self.assertIn('127.0.0.1:55432:5432', self.parts["writer"])
        self.assertNotIn("REPLICATION_PASSWORD", self.parts["single"])
        self.assertIn("STANDBY_VPN_IP", self.parts["primary"])
        self.assertIn("environment: REPLICATION_PASSWORD", standby)
        self.assertIn("secrets: [notifications]", self.parts["notify"])

    def test_lan_is_optional_and_only_published_by_primary(self):
        dual = self.parts["primary_lan"]
        local = self.parts["lan_only"]
        for part in (dual, local):
            self.assertEqual(part.count('host_ip: ${POSTGRES_LAN_IP:?'), 1)
            self.assertNotIn("0.0.0.0", part)
        self.assertIn('host_ip: ${POSTGRES_BIND_IP', dual)
        self.assertNotIn('host_ip: ${POSTGRES_BIND_IP', local)
        self.assertEqual(dual.count('published: "${POSTGRES_PORT:-5432}"'), 2)
        for role in ("single", "primary", "standby", "writer"):
            self.assertNotIn("POSTGRES_LAN_IP", self.parts[role])

    def test_control_is_a_separate_manual_tool(self):
        helper = (ROOT / "replication/standby-control.sh").read_text(encoding="utf-8")
        self.assertEqual(self.parts["control"], helper)
        for role in ("single", "primary", "standby", "writer"):
            self.assertNotIn("standby-control.sh", self.parts[role])

    def test_distributed_sources_include_notices(self):
        self.assertEqual((ROOT / "panel/LICENSE").read_text(), (ROOT / "LICENSE").read_text())
        for part in ("notice", "primary", "standby", "writer", "panel", "notify"):
            self.assertIn("Copyright (c) 2022 Elliot Matson", self.parts[part])
        self.assertTrue(self.parts["single"].startswith("services:\n"))
        self.assertIn("LGPL-3.0-only", self.parts["panel"])

    def test_compose_scripts_are_local_or_self_contained(self):
        local = render(local=True)
        standalone = render()
        self.assertNotIn("    command:\n", local)
        self.assertNotIn("    configs:", standalone)
        self.assertNotIn("./deployment/", standalone)
        for name, shell, key in (("provision.sh", "sh", "entrypoint"),
                                 ("scheduler.sh", "bash", "command"),
                                 ("verify.sh", "bash", "entrypoint")):
            with self.subTest(script=name):
                self.assertIn(f'    {key}: ["/bin/{shell}", "/{name}"]\n    configs: [{name}]', local)
                self.assertIn(f"  {name}:\n    file: ./deployment/{name}", local)
                script = (ROOT / "deployment" / name).read_text(encoding="utf-8").rstrip()
                self.assertIn(indent(script.replace("$", "$$"), "        "), standalone)
        self.assertTrue(standalone.rstrip().endswith(self.parts["notice"]))
