import hmac
import json
import logging
import os
import re
import secrets
import time
from collections import deque
from datetime import timedelta
from threading import Lock

import psycopg
from flask import Flask, Response, abort, flash, redirect, render_template, request, session, url_for
from psycopg import errors
from werkzeug.security import check_password_hash, generate_password_hash

import backup_status
from registry import apply, database, panel_administrator, read_directory, read_people
from settings import admin_credentials
from translations import LEGACY_SQL_MESSAGES, POLISH


SESSION_KEY, verify_admin = admin_credentials()
app = Flask(__name__)
app.config.update(
    SECRET_KEY=SESSION_KEY,
    SESSION_COOKIE_NAME='resolve_panel_session',
    SESSION_COOKIE_SECURE=os.environ.get('PANEL_SECURE_COOKIE') == '1',
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE='Strict',
    SESSION_REFRESH_EACH_REQUEST=False,
    PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
    MAX_CONTENT_LENGTH=144 * 1024,
)
PANEL_DISPLAY_NAME = os.environ.get('PANEL_DISPLAY_NAME', '').strip() or 'Project Manager for DaVinci Resolve'
PANEL_MANAGED_LIBRARY = os.environ.get('PANEL_MANAGED_LIBRARY', '')
if len(PANEL_DISPLAY_NAME) > 80:
    raise RuntimeError('PANEL_DISPLAY_NAME can be up to 80 characters long.')
LOGIN_NAME = re.compile(r'[a-z][a-z0-9_]{1,30}\Z')
ROLES = {'collaborator': 'Collaborator', 'administrator': 'Administrator'}
LANGUAGE_COOKIE = 'dpm_language'
LANGUAGES = {'en', 'pl'}
MAX_AVATAR = 128 * 1024
LOGIN_DUMMY_HASH = generate_password_hash(secrets.token_urlsafe(32))
FAILED_LOGINS = deque(maxlen=8)
LOGIN_LOCK = Lock()


def authorized_admin(conn=None):
    if not session.get('principal'):
        return True
    member = panel_administrator(session['principal'], conn)
    if not member or [member['login_oid'], member['auth_version']] != session.get('identity'):
        session.clear()
        return False
    return True


@app.before_request
def protect_routes():
    if request.endpoint in ('static', 'livez', 'readyz'):
        return None
    if request.method == 'POST':
        expected = session.get('csrf', '')
        supplied = request.form.get('csrf', '')
        if not expected or not hmac.compare_digest(expected.encode(), supplied.encode()):
            abort(400)
    if request.endpoint == 'set_language':
        return None
    if request.endpoint != 'login' and not session.get('admin'):
        return redirect(url_for('login'))
    # Account writes recheck the administrator under the registry lock instead.
    if request.endpoint not in ('login', 'logout', 'change_person'):
        try:
            if not authorized_admin():
                return redirect(url_for('login'))
        except psycopg.Error:
            return render_template('unavailable.html'), 503
    return None


@app.after_request
def protect_response(response):
    response.headers['Cache-Control'] = 'no-store'
    response.headers['Content-Security-Policy'] = (
        "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; "
        "base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
    )
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['Referrer-Policy'] = 'no-referrer'
    return response


def current_language():
    language = request.cookies.get(LANGUAGE_COOKIE, 'en')
    return language if language in LANGUAGES else 'en'


def translate(message, **values):
    if current_language() == 'pl':
        message = POLISH.get(message, message)
    return message.format(**values) if values else message


@app.post('/language')
def set_language():
    language = request.form.get('language')
    if language not in LANGUAGES:
        abort(400)
    target = url_for('login')
    if session.get('admin'):
        target = url_for('index', biblioteka=request.form.get('library', '')[:63] or None,
                         q=request.form.get('q', '')[:80] or None, osoba=request.form.get('person', '')[:31] or None)
    if session.get('admin') and request.form.get('section') == 'backups' and BACKUP_LIBRARIES != []:
        target = url_for('backups')
    response = redirect(target, code=303)
    response.set_cookie(LANGUAGE_COOKIE, language, max_age=365 * 24 * 60 * 60,
                        secure=app.config['SESSION_COOKIE_SECURE'], httponly=True, samesite='Strict')
    return response


@app.context_processor
def form_context():
    return {
        'show_backups': BACKUP_LIBRARIES != [],
        'csrf': session.setdefault('csrf', secrets.token_urlsafe(32)),
        'roles': {key: translate(label) for key, label in ROLES.items()},
        'language': current_language(),
        'tr': translate,
        'panel_display_name': PANEL_DISPLAY_NAME,
        'panel_managed_library': PANEL_MANAGED_LIBRARY,
    }


@app.route('/login', methods=['GET', 'POST'])
def login():
    if session.get('admin'):
        return redirect(url_for('index'))
    if request.method == 'POST':
        with LOGIN_LOCK:
            now = time.monotonic()
            while FAILED_LOGINS and FAILED_LOGINS[0] <= now - 60:
                FAILED_LOGINS.popleft()
            if len(FAILED_LOGINS) >= FAILED_LOGINS.maxlen:
                return render_template('login.html', error='Wait one minute before trying again.'), 429
            username = request.form.get('username', '').strip().lower()
            password = request.form.get('password', '')
            member = None
            authenticated = username == 'admin' and verify_admin(password)
            if not authenticated and LOGIN_NAME.fullmatch(username) and len(password) <= 128:
                try:
                    member = panel_administrator(username)
                except psycopg.Error:
                    return render_template('unavailable.html'), 503
                web_hash = member['panel_hash'] if member else LOGIN_DUMMY_HASH
                authenticated = check_password_hash(web_hash, password) and member is not None
            if authenticated:
                FAILED_LOGINS.clear()
                session.clear()
                session.permanent = True
                session.update(admin=True, csrf=secrets.token_urlsafe(32))
                if member:
                    session.update(principal=username, identity=[member['login_oid'], member['auth_version']])
                audit('login', 'ok')
                return redirect(url_for('index'))
            FAILED_LOGINS.append(now)
        return render_template('login.html', error='Check your administrator username and password.'), 401
    return render_template('login.html')


@app.post('/logout')
def logout():
    audit('logout', 'ok')
    session.clear()
    return redirect(url_for('login'))


try:
    BACKUP_LIBRARIES, MAX_AGE = backup_status.settings(
        os.getenv('BACKUP_DATABASES', ''), os.getenv('BACKUP_MAX_AGE_HOURS', '36')
    )
except ValueError as error:
    app.logger.error("Backup requests are disabled. %s", error)
    BACKUP_LIBRARIES = MAX_AGE = None

RUN_MESSAGES = {
    'pending': 'Waiting for the first backup.',
    'running': 'Creating and checking the archives.',
    'complete': 'The last backup finished successfully.',
    'unscheduled': 'No matching date or invalid settings. Check BACKUP_SCHEDULE and TZ. Manual backups only.',
    'offline': 'The backup service is not responding. Check pgbackups. The dates below are from earlier checks.',
    'source_conflict': 'Backups blocked. Check backup-setup, the data volume and the backup folder. Keep the original volumes and archives.',
    'outdated': 'Backup settings changed. Run docker compose up -d for the full project.',
    'missing': 'No verified backup here. Run a backup.',
    'restore_failed': 'A test restore failed. Check the archive before relying on it.',
    'overdue': 'At least one backup is overdue. Check the schedule and backup logs.',
    'failed': 'Backup failed. Previous archives are shown below. Check the pgbackups logs.',
    'unknown': 'Backup status is unavailable.',
    'queued': 'Backup queued.',
}


def audit(action, result, target=''):
    # Log correlation IDs, never passwords, submitted form data or library names.
    def code(value):
        return hmac.digest(app.secret_key, b'audit:' + value.encode(), 'sha256').hex()[:16]
    actor = session.get('principal')
    audit_log.info('action=%s result=%s actor=%s target=%s', action, result,
                   code(actor) if actor else 'admin', code(target) if target else '-')


audit_log = logging.getLogger('dpm.audit')
audit_log.setLevel(logging.INFO)
audit_log.propagate = False
if not audit_log.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter('%(asctime)s audit %(message)s'))
    audit_log.addHandler(handler)


@app.route('/backups', methods=['GET', 'POST'])
def backups():
    if BACKUP_LIBRARIES == []:
        abort(404)
    if BACKUP_LIBRARIES is None:
        message = translate('Check BACKUP_DATABASES and BACKUP_MAX_AGE_HOURS. Backup requests are disabled until you correct the settings.')
        return render_template('backups.html', archives=[], state='unknown', message=message, busy=True, hours=None), 503
    state, archives = backup_status.snapshot(BACKUP_LIBRARIES, MAX_AGE)
    if state == 'complete':
        results = {row['state'] for row in archives}
        if 'Restore failed' in results:
            state = 'restore_failed'
        elif 'Check backup folder' in results:
            state = 'outdated'
        elif 'Archive missing' in results:
            state = 'missing'
        elif 'Unknown' in results:
            state = 'unknown'
        elif 'Overdue' in results:
            state = 'overdue'
        elif 'Pending' in results:
            state = 'pending'
    blocked = state in ('outdated', 'offline', 'source_conflict') or (state == 'unknown' and not archives)
    if not blocked and backup_status.REQUEST.is_file():
        state = 'queued'
    busy = blocked or state in ('running', 'queued')
    if request.method == 'POST':
        try:
            if not busy and backup_status.enqueue():
                audit('backup', 'queued')
        except OSError:
            audit('backup', 'failed')
            flash('Cannot request a backup. Check the backup services.', 'error')
        return redirect(url_for('backups'), code=303)
    message = translate(RUN_MESSAGES[state])
    if state == 'failed' and all(row['error'] is not None for row in archives):
        done = sum(not row['error'] for row in archives)
        if 0 < done < len(archives):
            message = translate('{done} of {total} backups completed.', done=done, total=len(archives))
    return render_template('backups.html', archives=archives, state=state, message=message,
                           busy=busy, hours=MAX_AGE, plan=backup_status.schedule() if archives else None)


@app.get('/livez')
def livez():
    return 'ok\n'


@app.get('/healthz')
@app.get('/readyz')
def readyz():
    try:
        with database() as conn:
            row = conn.execute(
                "SELECT name FROM available_libraries WHERE %s = '' OR name = %s LIMIT 1",
                (PANEL_MANAGED_LIBRARY, PANEL_MANAGED_LIBRARY),
            ).fetchone()
            if not row:
                return 'unavailable\n', 503
    except psycopg.Error:
        return 'unavailable\n', 503
    return 'ok\n'


def member_revision(person):
    data = json.dumps(person, sort_keys=True).encode()
    return hmac.digest(app.secret_key, b'member:' + data, 'sha256').hex()


@app.get('/')
def index():
    query = request.args.get('q', '').strip()[:80]
    library_filter = request.args.get('biblioteka', '')
    try:
        libraries, everyone = read_directory()
    except psycopg.Error as error:
        app.logger.warning('Could not read the account directory. SQLSTATE=%s', error.sqlstate)
        return render_template('unavailable.html'), 503
    if library_filter and library_filter not in libraries:
        flash('This library is currently unavailable.', 'error')
        return redirect(url_for('index'), code=303)
    people = [
        person for person in everyone
        if (not library_filter or library_filter in person['libraries'])
        and (not query or query.casefold() in f"{person['label']} {person['username']}".casefold())
    ]
    requested = request.args.get('osoba')
    selected = next((p for p in people if p['username'] == requested), None) if requested else next(iter(people), None)
    counts = {library: sum(library in person['libraries'] for person in everyone) for library in libraries}
    return render_template(
        'index.html', libraries=libraries, people=people, selected=selected, counts=counts,
        revision=member_revision(selected) if selected else None,
        query=query, library_filter=library_filter, total=len(everyone),
        active=sum(person['enabled'] for person in everyone),
    )


def avatar_type(content):
    if content.startswith(b'\x89PNG\r\n\x1a\n') and content.endswith(b'IEND\xaeB`\x82'):
        return 'image/png'
    if content.startswith(b'\xff\xd8\xff') and content.endswith(b'\xff\xd9'):
        return 'image/jpeg'
    return None


@app.get('/people/<username>/avatar')
def member_avatar(username):
    if not LOGIN_NAME.fullmatch(username):
        abort(404)
    try:
        with database() as conn:
            avatar = conn.execute('SELECT member_avatar(%s) AS photo', (username,)).fetchone()['photo']
    except psycopg.Error:
        return 'unavailable\n', 503
    mimetype = avatar_type(avatar) if avatar else None
    if not mimetype:
        abort(404)
    return Response(avatar, mimetype=mimetype)


@app.post('/people')
def change_person():
    action = request.form.get('action', '')
    username = request.form.get('username', '').strip().lower()
    if not LOGIN_NAME.fullmatch(username):
        flash('Use a username of 2–31 characters. Start with a letter and use a–z, digits, or underscores.', 'error')
        return redirect(url_for('index'), code=303)
    filters = {'biblioteka': request.form.get('biblioteka', '')[:63] or None,
               'q': request.form.get('q', '')[:80] or None}
    return_url = url_for('index', osoba=username, **filters)
    messages = {
        'grant': 'Access granted.', 'revoke': 'Access revoked.',
        'enable': 'Account unlocked.', 'disable': 'Account locked.',
        'edit': 'Account changes saved.', 'password': 'Password updated.',
        'create': 'The account is ready.', 'delete': 'Account deleted.',
    }
    if action not in messages:
        abort(400)
    library = request.form.get('library')
    label = request.form.get('label', '').strip()
    new_login = request.form.get('new_username', username).strip().lower()
    role = request.form.get('account_role', 'collaborator' if action == 'create' else '')
    if action in ('edit', 'create') and (
        not 1 <= len(label) <= 80 or any(ord(char) < 32 for char in label)
        or not LOGIN_NAME.fullmatch(new_login) or role not in ROLES
    ):
        flash('Check the display name, username, and account role.', 'error')
        return redirect(return_url, code=303)
    if action == 'delete' and request.form.get('confirm') != username:
        flash('Enter the exact username to delete an account. Nothing was changed.', 'error')
        return redirect(return_url, code=303)
    if session.get('principal') == username and (action in ('delete', 'disable') or (action == 'edit' and role != 'administrator')):
        flash('Ask another administrator to change your role or lock your account.', 'error')
        return redirect(return_url, code=303)

    generated = False
    password = None
    if action in ('create', 'password'):
        password = request.form.get('password', '')
        confirmation = request.form.get('password_confirmation', '')
        if password or confirmation:
            if password != confirmation or not 8 <= len(password) <= 128 or not password.strip() or '\x00' in password:
                flash('Enter the same password of 8–128 characters twice.', 'error')
                return redirect(return_url, code=303)
        elif action == 'password' and request.form.get('generate_password') != '1':
            flash('Enter the new password twice or choose to generate one.', 'error')
            return redirect(return_url, code=303)
        else:
            generated = True
            password = secrets.token_urlsafe(21)

    file = request.files.get('avatar') if action in ('create', 'edit') else None
    photo = file.read(MAX_AVATAR + 1) if file and file.filename else None
    if photo is not None and (len(photo) > MAX_AVATAR or not avatar_type(photo)):
        flash('Select a PNG or JPEG image up to 128 KB.', 'error')
        return redirect(return_url, code=303)

    web_hash = generate_password_hash(password) if password is not None else None
    try:
        with database() as conn:
            # Use the same transaction lock as group edits. Recheck after
            # acquiring it, so a second tab cannot overwrite a newer decision.
            conn.execute('SELECT pg_advisory_xact_lock(912780041)')
            if not authorized_admin(conn):
                return redirect(url_for('login'), code=303)
            if action != 'create':
                current = read_people(conn, username)
                if not current or request.form.get('revision') != member_revision(current[0]):
                    audit(action, 'stale', username)
                    flash('This account has changed or no longer exists. Review the current details before retrying.', 'error')
                    return redirect(return_url, code=303)
            verifier = conn.pgconn.encrypt_password(password.encode(), username.encode(), b'scram-sha-256').decode() if password else None
            if action in ('create', 'edit', 'password', 'delete'):
                conn.execute('SELECT change_member(%s,%s,%s,%s,%s,%s,%s,%s,%s)', (
                    action, username, new_login if action == 'edit' else username, label, role, verifier,
                    web_hash, photo, request.form.get('clear_photo') == '1' and photo is None,
                ))
            else:
                apply(conn, action, username, library=library)
            if action == 'delete' and conn.execute(
                'SELECT 1 FROM pg_roles WHERE rolname = %s', (username,)
            ).fetchone():
                messages['delete'] = 'Sign-in disabled. Database objects were kept, so this username remains reserved.'
            if action == 'revoke' and conn.execute("""
                SELECT EXISTS (
                    SELECT FROM directory WHERE username = %s AND %s = ANY(libraries)
                ) AS still_assigned
            """, (username, library)).fetchone()['still_assigned']:
                messages['revoke'] = 'Direct access revoked. Group access is still active.'
            if action == 'create':
                for library in dict.fromkeys(request.form.getlist('libraries')):
                    apply(conn, 'grant', username, library=library)
    except errors.RaiseException as error:
        audit(action, 'rejected', username)
        raw = error.diag.message_primary
        message = LEGACY_SQL_MESSAGES.get(raw, raw)
        if message not in POLISH:
            message = 'Could not confirm the change. Refresh the page and check the current state.'
        flash(message, 'error')
        return redirect(return_url, code=303)
    except psycopg.Error as error:
        audit(action, 'unconfirmed', username)
        app.logger.warning('Could not save operation %s. SQLSTATE=%s', action, error.sqlstate)
        flash('Could not confirm the change. Refresh the page and check the current state.', 'error')
        return redirect(return_url, code=303)

    audit(action, 'saved', username)
    if action in ('revoke', 'disable'):
        try:
            with database() as conn:
                conn.execute('SELECT close_revoked_sessions(%s)', (username,))
        except psycopg.Error as error:
            app.logger.warning('Could not close sessions. SQLSTATE=%s', error.sqlstate)
            flash('Access changed. Repeat the operation if you still need to close open connections.', 'error')
            return redirect(return_url, code=303)
    if action == 'delete':
        return_url = url_for('index', **filters)
    elif action == 'edit':
        return_url = url_for('index', osoba=new_login, **filters)
    elif action == 'create':
        return_url = url_for('index', osoba=username)
    if session.get('principal') == username and (action == 'password' or action == 'edit' and new_login != username):
        session.clear()
        return_url = url_for('login')
        if not generated:
            flash('Your sign-in details changed. Sign in again.', 'success')
            return redirect(return_url, code=303)
    if generated:
        return render_template('receipt.html', username=username, password=password, created=action == 'create', return_url=return_url)
    flash(messages[action], 'success')
    return redirect(return_url, code=303)


@app.errorhandler(400)
def invalid_request(_error):
    return render_template('unavailable.html', invalid=True), 400


@app.errorhandler(413)
def oversized_request(_error):
    return render_template('unavailable.html', too_large=True), 413
