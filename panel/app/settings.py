"""Read Docker secrets without logging values or paths."""
import hmac
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from werkzeug.security import check_password_hash, generate_password_hash


def secret_setting(name, minimum_length=32):
    value = os.environ.get(name, '')
    path = os.environ.get(name + '_FILE', '')
    if value and path:
        raise RuntimeError(f'Set either {name} or {name}_FILE.')
    if path:
        try:
            value = Path(path).read_text(encoding='utf-8').rstrip('\r\n')
        except (OSError, UnicodeError) as error:
            raise RuntimeError(f'Could not read the {name}_FILE secret.') from error
    if len(value) < minimum_length:
        raise RuntimeError(f'{name} must be at least {minimum_length} characters long.')
    return value


def signing_key(password):
    # A password rotation invalidates all old cookies even with persistent panel secrets.
    key = secret_setting('PANEL_SESSION_KEY').encode()
    return hmac.digest(key, b'panel-session-v1:' + password, 'sha256')


def prepare_admin_hash(destination):
    """The offline setup job writes only a salted verifier to the shared volume."""
    password = secret_setting('PANEL_ADMIN_PASSWORD', minimum_length=8)
    if destination.exists() and check_password_hash(destination.read_text(encoding='ascii'), password):
        return  # Keep current sessions on an unchanged, repeated setup.
    verifier = generate_password_hash(password)
    with NamedTemporaryFile(dir=destination.parent, mode='w', encoding='ascii', delete=False) as tmp:
        tmp.write(verifier)
    Path(tmp.name).replace(destination)


def admin_credentials():
    if os.environ.get('PANEL_ADMIN_HASH_FILE'):
        if os.environ.get('PANEL_ADMIN_PASSWORD') or os.environ.get('PANEL_ADMIN_PASSWORD_FILE'):
            raise RuntimeError('Choose a single panel administrator credential source.')
        verifier = secret_setting('PANEL_ADMIN_HASH')
        return signing_key(verifier.encode()), lambda value: check_password_hash(verifier, value)
    # Standalone installations can supply a password directly or through a secret file.
    password = secret_setting('PANEL_ADMIN_PASSWORD', minimum_length=8).encode()
    return signing_key(password), lambda value: hmac.compare_digest(password, value.encode())


if __name__ == '__main__':
    prepare_admin_hash(Path('/run/panel-auth/admin.hash'))
