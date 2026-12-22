BEGIN;
SET LOCAL search_path = pg_catalog, pg_temp;
SELECT pg_advisory_xact_lock(912780041);
-- A new database can reuse an old name. Never reconnect the former team
-- automatically, including members who inherit access through a group.
SELECT EXISTS (
    SELECT FROM pg_database d
    WHERE d.datname = :'library' AND NOT d.datistemplate AND d.datallowconn
      AND (EXISTS (SELECT FROM resolve_access.libraries l
                   WHERE l.name = d.datname AND l.database_oid = d.oid
                     AND l.access_role = 'resolve_lib_' || md5(d.datname))
           OR NOT EXISTS (SELECT FROM pg_auth_members m JOIN pg_roles r ON r.oid = m.roleid
                          WHERE r.rolname = 'resolve_lib_' || md5(d.datname)))
) AS safe_to_register \gset
\if :safe_to_register
\else
DO $$ BEGIN
    RAISE EXCEPTION 'Library unavailable or previous access remains under this name. Check the registry and use a new library name.';
END $$;
\endif
\if :{?check_only}
\else
INSERT INTO resolve_access.libraries(name, database_oid, access_role)
SELECT datname, oid, 'resolve_lib_' || md5(datname)
FROM pg_database WHERE datname = :'library' AND NOT datistemplate AND datallowconn
ON CONFLICT (name) DO UPDATE SET database_oid = EXCLUDED.database_oid, access_role = EXCLUDED.access_role;
\endif
COMMIT;
