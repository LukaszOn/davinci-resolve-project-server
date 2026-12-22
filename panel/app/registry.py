"""PostgreSQL connections and directory queries for the access module."""
import os
from contextlib import contextmanager, nullcontext
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

from settings import secret_setting


DB_PASSWORD = secret_setting('PANEL_DB_PASSWORD')
DB_SSLMODE = os.environ.get('PANEL_DB_SSLMODE', 'prefer')
if DB_SSLMODE not in {'disable', 'prefer', 'require', 'verify-ca', 'verify-full'}:
    raise RuntimeError('Invalid PANEL_DB_SSLMODE.')
DB_ROOT_CERT = os.environ.get('PANEL_DB_SSLROOTCERT', '')
module_directory = Path(__file__).resolve().parent
sql_directory = module_directory / 'sql' if (module_directory / 'sql').is_dir() else module_directory.parent / 'sql'
REGISTRY_LAYOUT = (sql_directory / 'registry-layout.sql').read_text(encoding='utf-8')


@contextmanager
def database():
    with psycopg.connect(
        host=os.environ.get('PANEL_DB_HOST', 'postgres'),
        port=os.environ.get('PANEL_DB_PORT', '5432'),
        dbname=os.environ.get('PANEL_DB_NAME', 'postgres'),
        user=os.environ.get('PANEL_DB_USER') or 'resolve_panel_agent',
        password=DB_PASSWORD, sslmode=DB_SSLMODE,
        **({'sslrootcert': DB_ROOT_CERT} if DB_ROOT_CERT else {}),
        row_factory=dict_row, connect_timeout=3, application_name='davinci_project_manager_web',
        options='-c search_path=pg_catalog,pg_temp -c statement_timeout=6000 -c lock_timeout=2500',
    ) as conn:
        layout = conn.execute(REGISTRY_LAYOUT).fetchone()['layout']
        if not layout:
            raise psycopg.OperationalError('The access registry could not be identified.')
        conn.execute(sql.SQL('SET LOCAL search_path = pg_catalog, {}, pg_temp').format(sql.Identifier(f'{layout}_access')))
        yield conn


def panel_administrator(username, conn=None):
    with (database() if conn is None else nullcontext(conn)) as registry:
        return registry.execute('SELECT * FROM panel_administrator(%s)', (username,)).fetchone()


def read_people(conn, username=None):
    groups_available = conn.execute("""
        SELECT to_regclass('member_direct_access') IS NOT NULL AS available
    """).fetchone()['available']
    fields = join = sql.SQL('')
    if groups_available:
        fields = sql.SQL(""", a.libraries AS direct_libraries,
            (SELECT jsonb_object_agg(grants.library, grants.groups)
             FROM (
                SELECT library, array_agg(g.label ORDER BY lower(g.label), g.group_key) AS groups
                FROM group_directory g CROSS JOIN LATERAL unnest(g.libraries) library
                WHERE d.username::text = ANY(g.logins) GROUP BY library
             ) grants) AS groups_by_library""")
        join = sql.SQL('JOIN member_direct_access a USING (username)')
    # Older registries have no row revision. Always include the actual role
    # identity so recreating a login cannot revive a previous account form.
    return conn.execute(sql.SQL("""
        SELECT d.*, r.oid AS login_oid {}
        FROM directory d {} JOIN pg_roles r ON r.rolname = d.username
        WHERE %s::text IS NULL OR d.username = %s
        ORDER BY lower(d.label), d.username
    """).format(fields, join), (username, username)).fetchall()


def read_directory():
    with database() as conn:
        libraries = [row['name'] for row in conn.execute('SELECT name FROM available_libraries ORDER BY name')]
        return libraries, read_people(conn)


def apply(conn, action, username, label=None, verifier=None, library=None):
    conn.execute('SELECT apply_change(%s, %s, %s, %s, %s)', (action, username, label, verifier, library))
