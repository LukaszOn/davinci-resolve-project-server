from hashlib import sha256
import io
import posixpath
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import privacy


class PublicationTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("gitleaks"), "Requires the release Gitleaks scanner")
    def test_image_metadata_exception_is_specific_to_one_public_fingerprint(self):
        public = "7169605F62C751356D054A26A821E680E5FA6305"
        scanner = ["gitleaks", "dir", "--redact=100", "--no-banner", "--max-archive-depth=3"]
        config = ROOT / "scripts/gitleaks-images.toml"
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "image.tar"
            for metadata, value, expected in ((True, public, 0), (True, public[::-1], 1), (False, public, 1)):
                data = ('{"Env":["GPG_KEY=' + value + '"]}').encode()
                name = "blobs/sha256/" + sha256(data).hexdigest() if metadata else "another.json"
                with tarfile.open(path, "w") as archive:
                    entry = tarfile.TarInfo(name)
                    entry.size = len(data)
                    archive.addfile(entry, io.BytesIO(data))
                baseline = subprocess.run([*scanner, path], capture_output=True, timeout=30, check=False)
                result = subprocess.run([*scanner, "--config", config, path], capture_output=True, timeout=30, check=False)
                self.assertEqual((baseline.returncode, result.returncode), (1, expected))
            report = Path(work) / "dist/davinci-project-manager-web.licenses.json"
            report.parent.mkdir()
            for value, expected in ((public, 0), (public[::-1], 1)):
                report.write_text('{"Env":["GPG_KEY=' + value + '"]}')
                result = subprocess.run([*scanner, "--config", config, report.parent], capture_output=True,
                                        timeout=30, check=False)
                self.assertEqual(result.returncode, expected)

    def test_local_files_are_ignored(self):
        for path in (".env", ".env.dev", "panel/.env", "local/session.txt", "private/file", "private/resolve-pair/primary.tar.gz",
                     "private/resolve-pair/standby/standby.env", "primary.env", "standby.tar.gz",
                     "data/project", "shots/clip.drp", "db.backup", "cluster.cms", "recovery.key", "recovery.crt",
                     "studio-cluster/PG_VERSION"):
            with self.subTest(path=path):
                self.assertEqual(subprocess.run(
                    ["git", "check-ignore", "--no-index", "-q", path], cwd=ROOT).returncode, 0)

    def test_synthetic_personal_settings(self):
        for value in (b"POSTGRES_PASSWORD=" + b"x" * 24, b"REPLICATION_PASSWORD=" + b"a" * 64,
                      b"EXAMPLE_MCP_KEY=" + b"x" * 24, b"C:" + b"/Users/" + b"example/work"):
            with self.assertRaises(SystemExit):
                privacy.check_content(value)
        privacy.check_content(b"POSTGRES_PASSWORD=\n")

    def test_private_terms_stay_local_and_redacted(self):
        for data in [b"private-STUDIO.Example", b"private-studio.EXAMPLE/file", "Dane Próby".encode()]:
            with self.assertRaises(SystemExit) as failure:
                privacy.check_private_terms(data, ("private-studio.example", "próby"))
            self.assertNotIn("studio", str(failure.exception).lower())
            self.assertNotIn("próby", str(failure.exception).lower())
        privacy.check_private_terms(b"studio", ("private-studio.example",))
        privacy.check_private_terms(b"private-studio.example", ())

    def test_docker_allowlists_include_only_public_sources(self):
        public = set((ROOT / "scripts/public-files.txt").read_text().splitlines())
        for folder in ("panel", "pgadmin-config-creator"):
            lines = (ROOT / folder / ".dockerignore").read_text().splitlines()
            self.assertEqual(lines[0], "**")
            for line in lines[1:]:
                self.assertTrue(line.startswith("!"))
                self.assertIn(f"{folder}/{line[1:]}", public)

    def test_guide_links(self):
        public = set((ROOT / "scripts/public-files.txt").read_text().splitlines())
        for name in sorted(p for p in public if p.endswith(".md")):
            text = (ROOT / name).read_text(encoding="utf-8")
            for link in re.findall(r"\]\(([^)]+)\)", text):
                with self.subTest(page=name, link=link):
                    if link.startswith(("http:", "https:")):
                        self.assertNotRegex(link, r"/davinci-(?:resolve-project-server|project-manager)/(?:archive/refs/heads|blob/main)/")
                        continue
                    path, _, anchor = link.partition("#")
                    target = posixpath.normpath(posixpath.join(posixpath.dirname(name), path)) if path else name
                    # Check spelling and case even on Windows, and exclude private files.
                    self.assertIn(target, public)
                    self.assertTrue((ROOT / target).is_file())
                    if anchor:
                        page = (ROOT / target).read_text(encoding="utf-8")
                        headings = re.findall(r"^#{1,6} (.+)$", page, re.M)
                        ids = {re.sub(r"[^\w -]", "", h.lower()).replace(" ", "-") for h in headings}
                        ids.update(re.findall(r'<a id="([^"]+)"', page))
                        self.assertIn(anchor, ids)

    def test_unraid_help(self):
        from xml.etree import ElementTree
        template = ElementTree.parse(ROOT / "templates/davinci-project-manager.xml")
        self.assertEqual(template.findtext("ReadMe"), template.findtext("Project") + "#unraid-community-apps")
        self.assertIn('<a id="unraid-community-apps"></a>', (ROOT / "README.md").read_text(encoding="utf-8"))
        for readme, guide in (("README.md", "setup.md"), ("README.pl.md", "instalacja.md")):
            self.assertIn(f"(docs/{guide}#unraid-community-apps)", (ROOT / readme).read_text(encoding="utf-8"))

    def test_release_uses_only_commit_objects(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            for name in ("LICENSE", "scripts/compose.py", "deployment/base.yml.in", "deployment/manager.yml.in",
                         "deployment/provision.sh", "deployment/scheduler.sh", "deployment/verify.sh", "pgadmin-config-creator/app.py"):
                (folder / name).parent.mkdir(exist_ok=True)
                shutil.copyfile(ROOT / name, folder / name)

            def git(*args):
                return subprocess.check_output(["git", *args], cwd=folder, text=True).strip()

            git("init", "--quiet")
            git("add", "LICENSE", "scripts", "deployment", "pgadmin-config-creator")
            tree = git("write-tree")
            ref = git("-c", "user.name=Test", "-c", "user.email=test@example.org",
                      "commit-tree", tree, "-m", "Fixture")
            digest = "sha256:" + "a" * 64
            command = [sys.executable, "scripts/compose.py", "--image-digest", digest, "--release"]
            for invalid in [tree, "b" * 40, "main", ""]:
                self.assertNotEqual(subprocess.run(command + [invalid], cwd=folder, capture_output=True).returncode, 0)
            for name in ("deployment/base.yml.in", "pgadmin-config-creator/app.py", "deployment/provision.sh"):
                with (folder / name).open("a") as out:
                    out.write("\n# SYNTHETIC_LOCAL_NOTE\n")
            subprocess.run(command + [ref], cwd=folder, check=True)
            out = folder / "dist"
            files = sorted(out.glob("*.yml"))
            self.assertEqual(len(files), 2)
            for file in files:
                stack = file.read_text(encoding="utf-8")
                self.assertIn(ref, stack)
                self.assertIn("Copyright (c) 2022 Elliot Matson", stack)
                self.assertNotIn("SYNTHETIC_LOCAL_NOTE", stack)
                self.assertNotIn("build:", stack)
                self.assertNotIn(":-$" + "{POSTGRES_BIND_IP", stack)
                self.assertNotIn("/backups:ro", stack.split("  pgadmin:")[1])
                self.assertIn("network_mode: none", stack)
                self.assertNotIn("POSTGRES_PASSWORD:", stack)
                self.assertNotIn("PANEL_ADMIN_PASSWORD:", stack)
                self.assertIn("profiles: [pgadmin]", stack)
            stack = next(out.glob("*-with-manager.yml")).read_text(encoding="utf-8")
            self.assertIn("/readyz", stack)
            self.assertEqual(stack.count("ghcr.io/lukaszon/davinci-project-manager-web@" + digest), 3)
            web = stack.split("  resolve-panel:")[1].split("\nvolumes:")[0]
            self.assertIn("read_only: true", web)
            self.assertIn("panel-auth:/run/panel-auth:ro", web)
            self.assertNotIn("panel_admin_password", web)
            self.assertIn("PANEL_ADMIN_HASH_FILE:", web)
            checksums = (out / "SHA256SUMS").read_text().splitlines()
            self.assertCountEqual(checksums, [sha256(f.read_bytes()).hexdigest() + "  " + f.name for f in files])
            self.assertNotEqual(subprocess.run(command + [ref], cwd=folder, capture_output=True).returncode, 0)

    def test_polish_and_english_commands_match(self):
        for english, polish in [("README.md", "README.pl.md"), ("docs/setup.md", "docs/instalacja.md"),
                                ("docs/operations.md", "docs/operacje.md"), ("docs/development.md", "docs/rozwoj.md"),
                                ("docs/replication.md", "docs/replikacja.md"),
                                ("docs/pair.md", "docs/para.md"), ("docs/wizard.md", "docs/kreator.md"),
                                ("docs/recovery.md", "docs/odbudowa.md")]:
            def examples(name):
                return re.findall(r"\x60{3}[^\n]*\n(.*?)\x60{3}", (ROOT / name).read_text(encoding="utf-8"), re.S)
            self.assertEqual(examples(english), examples(polish), english)
