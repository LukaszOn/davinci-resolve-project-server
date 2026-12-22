"""Exercise the disposable Compose fixture from the deployment workflow only."""
import http.cookiejar
import os
import re
import secrets
import subprocess
import time
from urllib import parse, request


def check(base, admin_password, compose, library):
    browser = request.build_opener(request.ProxyHandler({}), request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    username = "ci_" + secrets.token_hex(6)

    def form(url, reject=False, **values):
        with browser.open(base + ("/login" if url == "/login" else "/?osoba=" + username), timeout=10) as page:
            html = page.read()
            token = re.search(rb'name="csrf" value="([^"]+)"', html).group(1).decode()
            if url == "/people" and values["action"] != "create":
                values.setdefault("revision", re.search(rb'name="revision" value="([^"]+)"', html).group(1).decode())
        data = parse.urlencode(dict(csrf=token, **values)).encode()
        with browser.open(base + url, data, timeout=15) as result:
            if result.status != 200 or (b'role="status" class="notice error"' in result.read()) != reject:
                raise RuntimeError("Unexpected panel response for " + values.get("action", url))
        return values.get("revision")

    def change(action, expected, **values):
        revision = form("/people", username=username, action=action, **values)
        query = ("SELECT enabled::text || ':' || cardinality(libraries) "
                 f"FROM resolve_access.directory WHERE username = '{username}'")
        result = compose("exec", "-T", "postgres", "psql", "-XAtw", "-U", "postgres", "-d", "postgres", "-c", query)
        if result != expected:
            raise RuntimeError(f"Unexpected directory state after {action}.")
        return revision

    form("/login", username="admin", password=admin_password)
    change("create", "", label="Test editor", libraries="missing", reject=True)
    change("create", "true:0", label="Test editor")
    revision = change("grant", "true:1", library=library)
    change("disable", "true:1", revision=revision, reject=True)
    change("revoke", "true:0", library=library)
    change("disable", "false:0")
    change("enable", "true:0")
    before_password = change("password", "true:0", generate_password="1")
    change("password", "true:0", generate_password="1", revision=before_password, reject=True)
    change("delete", "true:0", confirm="wrong", reject=True)
    deleted = change("delete", "", confirm=username)
    change("create", "true:0", label="Test editor")
    change("delete", "true:0", confirm=username, revision=deleted, reject=True)
    change("delete", "", confirm=username)
    # Preserve real objects when their creator leaves. A second editor must
    # still be able to work on them with a separate login.
    password = secrets.token_hex(24)
    change("create", "true:1", label="Owner", libraries=library,
           password=password, password_confirmation=password)
    table = "edits_" + username

    def as_editor(query):
        return compose("exec", "-T", "postgres", "sh", "-ec",
                       r"""PGPASSWORD=$(tr -d '\r\n'); export PGPASSWORD; exec psql -XAtqw -h 127.0.0.1 """
                       '-v ON_ERROR_STOP=1 -U "$1" -d "$2" -c "$3"', "check", username, library, query,
                       data=password + "\n")

    as_editor(f"CREATE TABLE {table}(n integer); INSERT INTO {table} VALUES (41)")
    change("delete", "", confirm=username)
    if compose("exec", "-T", "postgres", "psql", "-XAtw", "-U", "postgres", "-d", "postgres", "-c",
               f"SELECT NOT rolcanlogin AND rolpassword IS NULL FROM pg_authid WHERE rolname='{username}'") != "t":
        raise RuntimeError("The object owner must remain locked without a password.")
    change("create", "", label="Reused owner", reject=True)
    username = "ci_" + secrets.token_hex(6)
    password = secrets.token_hex(24)
    change("create", "true:1", label="Next editor", libraries=library,
           password=password, password_confirmation=password)
    if as_editor(f"UPDATE {table} SET n=n+1 RETURNING n") != "42":
        raise RuntimeError("Owner removal broke collaboration")
    change("delete", "", confirm=username)
    with browser.open(base + "/backups", timeout=10) as page:
        html = page.read()
    if library.encode() not in html or not (b"Checked" in html or b"Restored" in html):
        raise RuntimeError("Missing checked backup record.")

    def last_check():
        return compose("exec", "-T", "pgbackups", "cat", f"/status/{library}.checked")

    previous = last_check()
    form("/backups")
    for _ in range(30):
        time.sleep(2)
        if last_check() != previous:
            break
    else:
        raise RuntimeError("The panel request did not produce a new checked backup.")


if __name__ == "__main__":
    if os.getenv("GITHUB_ACTIONS") != "true" or os.getenv("RESOLVE_LIBRARY") != "deployment_test":
        raise SystemExit("Run only inside the deployment CI fixture.")

    def compose(*args, data=None):
        return subprocess.check_output(["docker", "compose", *args], input=data, timeout=15, encoding="utf-8").strip()

    check("http://127.0.0.1:3012", os.environ["PANEL_ADMIN_PASSWORD"], compose, "deployment_test")
