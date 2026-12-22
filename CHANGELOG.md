# Changelog

## 0.6.0 · 2026-12-22

- PostgreSQL 16, 17 and 18 and the backup worker now use the same Debian 13 runtime for AMD64 and ARM64. The database major version, directory layout and backup format stay unchanged.
- Rebuilt gosu and go-cron with Go 1.27.5 and backported the libxml2 fix. See [runtime verification](SECURITY.md#postgresql-runtime-in-060) for the raw scan and the package-specific OpenVEX statement.
- Manager 0.10.0 imports previously generated RC2 packages and preserves project names, credentials and data paths. The optional Windows x64 executable is unsigned.

## 0.6.0 RC3 · 2026-12-22

- **Library identity** · The worker checks the source cluster and database before rotating archives. Reusing an old database name with outstanding access grants requires administrator review.
- **Account changes** · Stale forms are rejected. The panel requires explicit password generation during a reset and the login for deletion. It reports when PostgreSQL keeps a disabled owner role.
- **Backup status** · The panel displays the worker's schedule and time zone. Invalid schedules leave manual copies available. A stale heartbeat, incomplete update, missing archive or failed restore requires attention. Restart the verifier to retry after increasing storage.
- **Recovery** · New offline recoveries carry a completion marker checked against the selected volume, image, administrator and PostgreSQL major version.
- **Windows companion** · Manager 0.10.0 RC1 reads entire archives before accepting them, checks the file again before restore and shows the actual TLS status. Its wizard exports a private start guide for each host.
- **Manager 0.10.0 RC2** · The separate Windows x64 build includes keyboard search across servers, libraries, people and groups. The [setup guide](docs/wizard.md) follows the RC2 interface.

## Earlier 0.6.0 candidates

- **Profile photos** · Crop and zoom in Manager or the web panel. Only the compressed thumbnail (up to 128 KB) is stored in the account registry.
- **Setup** · Manager 0.9.7 creates and updates private Compose packages. It preserves project names, credentials and data paths. A Bash wizard is available for two Linux servers.
- **Backups** · A dedicated login backs up each library independently. Busy libraries and conflicting file names are reported separately. Rotation keeps the last checked archive. Optional restore checks and notifications track failures.
- **Panel** · View backup status, request a backup and see outdated settings. The standalone Unraid panel manages accounts only. Password changes invalidate administrator sessions.
- **Replication** · Use separate LAN and VPN addresses, check WAL retention and monitor a read-only standby. Failover requires administrator approval. Prepare a return pair to keep emergency edits.
- **Recovery** · Save an offline copy with accounts and rehearse a restore. Linux hosts without Python can create encrypted backups.
- **Distribution** · The server and desktop app include English and Polish guides. Release checks cover private files, container images and SHA-256 checksums.

**Upgrade notes.** Keep the same data layout. Enable `COMPOSE_PROFILES=pgadmin` to retain pgAdmin. Set web bind addresses separately. Save the new `backup-auth` volume. Use a Docker Compose version supporting secrets sourced from the environment. Read [operations](docs/operations.md) or [instrukcję aktualizacji](docs/operacje.md) first.

## 0.5.0

- Configurable panel service login and detection of existing access registries.
