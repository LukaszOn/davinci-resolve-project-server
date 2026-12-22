# Backups and maintenance

[Project Server](../README.md) · [Polski](operacje.md)

A `.backup` archive covers [one library](#test-a-restore). [Recovering the server with its accounts](recovery.md) requires a full PostgreSQL cluster backup.

## Back up a library

These commands use the `studio` library and the `postgres` role.

After creating the library in Resolve, run `docker compose ps -a backup-setup`. The status `Exited (0)` means setup has granted access to all the libraries on your backup list. If it keeps waiting, check the names in `.env`.

In the web panel choose **Backups → Back up now**, or run this command from the server directory. Both methods back up **every library on the list**.

```sh
docker compose exec -T pgbackups /backup.sh
```

Stop if the job fails. The file `studio-checked.backup` may still hold the previous successful backup. When the job finishes, check the archive timestamp and size.

```sh
docker compose exec -T pgbackups ls -lh /backups/last
```

Copy the checked archive to the current directory. If it already contains a file called `studio.backup`, choose a different destination filename.

```sh
docker compose cp pgbackups:/backups/last/studio-checked.backup ./studio.backup
```

Move the copy to separate, protected storage. On a NAS you can also copy a dated file from `BACKUP_DIR/last/`. To use pgAdmin, upload the chosen archive through **Tools → Storage Manager**. The pgAdmin container has no access to the backup directory.

### Schedule and multiple libraries

By default, the server backs up the library named in `RESOLVE_LIBRARY` at **02:30 UTC**. It keeps daily backups for 7 days, weekly backups for 4 weeks and monthly backups for 6 months.

- To run at 04:30 in Warsaw, set `TZ=Europe/Warsaw` and `BACKUP_SCHEDULE='30 4 * * *'`. Pick a local time that still occurs on the day the clocks move forward.
- For two libraries, set `BACKUP_DATABASES=studio,dzwiek`. Include every library you want backed up, with no spaces. If the disk treats `studio` and `Studio` as the same name, the service skips both and reports a conflict. The other libraries get separate results.

After changing the list, folder or schedule, run `docker compose up -d` for the entire project. Keep the same project name, Compose files and active profiles. Once `backup-setup` finishes, run a new backup and check each library.

Check free space after an upgrade. The service rotates only archives it registered itself. Older files may remain on disk. Filenames ending in `-latest.backup` and `-checked.backup` are reserved for the service.

### When the backup source changes

**Pause writes.** Check the Compose project name, server, data volume and backup directory. Keep the last good backups off the server.

- **The PostgreSQL cluster changed.** The server blocks all backups. The `backup-auth` volume stores the cluster ID, and `.dpm-system` ties the backup directory to that cluster. Restore the correct paths and start the entire project. For a planned migration, use a separate Compose project and an empty backup folder.
- **One library changed.** Recreating a database under an old name gives it a new ID. The server protects that library’s existing archives from being overwritten. Recover the original or give the replacement a different name or a separate backup folder. Check the results for the other libraries.

Keep hidden `.dpm-*` files and service volumes intact. Never delete them to bypass a warning. The first upgrade from an older installation creates these markers from the connected data. Check the source and recently saved projects before upgrading. Verify older backups without markers separately.

## Automatic backup checks

The integrated web panel shows the schedule and time zone, the UTC time of each backup, its size and the result of the latest check. The standalone Unraid container manages accounts only.

| Panel status | What it means |
| --- | --- |
| Checked | The service read the entire archive. [Test a restore](#test-a-restore). |
| Restored | PostgreSQL restored the archive in a temporary database. Verify accounts and write access in Resolve separately. |
| Overdue | The backup is older than `BACKUP_MAX_AGE_HOURS` (36 hours by default). Check the last job. |
| The backup service is not responding | The `pgbackups` service hasn’t reported for more than 90 seconds. The panel has suspended new requests. Check `docker compose ps -a` and the logs. |

To test each backup, set `COMPOSE_PROFILES=verify` or `COMPOSE_PROFILES=pgadmin,verify` and run `docker compose up -d`. The `backup-verify` service restores trusted archives in a temporary PostgreSQL instance without a network connection. Allow enough memory for the entire expanded library.

If the restore runs out of space, raise `RESTORE_TMP_SIZE` (default `1g`) and `RESTORE_MEMORY` (`1536m`). With the `verify` profile enabled, run `docker compose up -d backup-verify`. On restart the service retries the same failed archive. Match the timestamp and library name to the backup you wanted to check.

## Optional notifications

In the full repository, create a private `secrets/notifications.json` file. Restrict read access to the owner and the container user with UID 10001.

- For Discord or another HTTPS webhook, use `{"webhook":"https://example.invalid/hooks/example"}` with your own URL.
- For email, add an `smtp` object with `host`, `port` (465), `username`, `password`, `sender` and `recipient`. Use SMTP over TLS. You can use email alone or both channels.

This command is for the integrated panel. For a basic installation, replace the first file with `docker-compose.yml`.

```sh
docker compose -f davinci-resolve-project-server-with-manager.yml -f compose.notify.yml up -d backup-notify
```

The service checks results every five minutes. When the status changes, it sends a message without library names. To turn it off, repeat the command with the same files and replace `up -d` with `stop`.

## Test a restore

Prepare a **separate test server**. Use another computer or a free IP address, a different Compose project name and empty directories for data and backups. Before each command, make sure you're in the test installation directory. **Stop on the first error.**

Copy the trusted `studio.backup` archive next to the test Compose file. Set `RESOLVE_LIBRARY=studio` in the test `.env`. Start only PostgreSQL so panel setup can’t change the database during the restore.

```sh
docker compose up -d --wait postgres
```

When the server is ready, copy the archive into the container.

```sh
docker compose cp ./studio.backup postgres:/tmp/studio.backup
```

Create an empty database.

```sh
docker compose exec -T postgres createdb -U postgres studio
```

**If the database already exists, stop.** Check the server and volume. Choose an unused name and update `RESOLVE_LIBRARY` and both database commands. Only run the import after creating the empty database.

```sh
docker compose exec -T postgres pg_restore -U postgres -d studio --no-owner --no-acl --exit-on-error --single-transaction /tmp/studio.backup
```

The options `--no-owner` and `--no-acl` skip ownership and privileges. If you restored an older backup on a server with the integrated panel, start `docker compose up -d panel-setup resolve-panel` first and wait for the panel to be ready. Then start the full installation with `docker compose up -d --build` and reassign access.

On the test instance, verify recent changes and write access in Resolve with an editor account. After verification, remove the temporary archive from the container.

## Recover the server with team accounts

To recover roles and the account registry, follow the [disk failure recovery guide](recovery.md). Administrators can also take a physical cluster backup with tools matching the PostgreSQL major version.

You need a replication account and a replication rule in `pg_hba.conf`. On a trusted machine outside the repository, substitute the server address, login and an empty destination directory.

```sh
pg_basebackup -h db.example.internal -U backup_operator -D studio-cluster -Fp -X stream -P -W
pg_verifybackup studio-cluster
```

Encrypt the backup. Separately protect Compose settings, `.env`, the `panel/.env` file or `panel-secrets` volume, the `backup-auth` volume and configuration outside `PGDATA`. Losing the service password may prevent the panel from reconnecting.

Restore the data to a new volume on a compatible platform with the same `PGDATA` layout, owner and PostgreSQL major version. Test team accounts, group access and denial of access to an unassigned library. [PostgreSQL guide](https://www.postgresql.org/docs/18/continuous-archiving.html)

## Upgrade

Version 0.6.0 uses the same Debian 13 runtime for PostgreSQL and scheduled backups. Keep the existing major version. To upgrade a Manager deployment, import its original package in Manager 0.10.0 and regenerate files for each host. For a pair, stop writes, update both hosts and check streaming before reopening access. An offline recovery still uses the image saved with the original cluster.

**Changing the PostgreSQL major version requires a migration.** Prepare a new instance and restore the library from a logical archive. Check compatibility with your version of Resolve before switching the team over.

1. Verify the backup and test a restore. Keep the same Compose variant, project name, paths and volumes, including `backup-auth`. **Never use `down -v` during an upgrade.**
2. Check `BACKUP_DATABASES`. The default comes from `RESOLVE_LIBRARY`. The `POSTGRES_DB` setting selects the initial PostgreSQL database. Set web addresses separately. If you use pgAdmin, keep `pgadmin` in `COMPOSE_PROFILES`.
3. For an update within the same PostgreSQL major version, run `docker compose config --quiet`, then `docker compose up -d --build` if the check succeeds. Keep both `-f` arguments for a separate panel. The `backup-setup` service creates the `dpm_backup_reader` login and grants read access to the selected libraries.
4. Sign in again. Make a fresh backup and test the restore.

## Troubleshooting

### A library disappeared after an update

Pause writes. Check the address, Compose project name, PostgreSQL version and volume. **Don’t create an empty database under the old name.** The installer stops registration if previous grants remain. Check the original library and assigned accounts with your administrator.

### Resolve and the web panel

| Symptom | What to check |
| --- | --- |
| Another computer cannot connect | Check the [LAN or VPN address](setup.md#connect-another-computer), firewall and port 5432. |
| The panel is waiting for a library | Compare the name in Resolve with `RESOLVE_LIBRARY`. Check `docker compose logs --tail 30 panel-setup`. |
| Changing the password in `.env` has no effect | Change the PostgreSQL role password on the existing server first, then update the configuration. |

The web panel’s `/livez` endpoint checks the process. Both `/readyz` and `/healthz` also check database access and library registration.

### A backup failed

Check each library’s result. **1 of 2 backups completed** means only one library has a new archive. **Previous archive** refers to the last successful run for that library.

For **Library busy**, the job moves on after waiting five seconds for a lock. Retry once the lock clears. For other failures, check `docker compose logs --tail 30 pgbackups`, library names, free space and hard link support.

If the panel shows no next backup time, check `BACKUP_SCHEDULE` and `TZ`. An invalid date, time or missing zone in the image disables the schedule. Manual backups remain available. After correcting the settings run `docker compose up -d` and check the next run in the panel.

Remove personal names, project titles, addresses and secrets before sharing any log excerpts.
