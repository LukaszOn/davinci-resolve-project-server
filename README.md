# Project Server for DaVinci Resolve

[Polski](README.pl.md) · [0.6.0](CHANGELOG.md) · [Download](https://github.com/LukaszOn/davinci-resolve-project-server/releases/tag/v0.6.0) · [Upgrade](docs/operations.md#upgrade)

Host DaVinci Resolve network project libraries on PostgreSQL 16–18. Docker Compose starts the database and a backup service that creates a separate archive for each library and checks it for readability. The optional web panel lets you manage accounts, permissions and backups.

<a id="start-on-one-computer"></a>

## Start a new server

The server runs on Linux AMD64 and ARM64. These commands use `docker-compose.yml` from the repository. Packages from the [Manager setup wizard](docs/wizard.md) include their own instructions in `START.txt`.

Copy `.env.example` to `.env` and set `POSTGRES_PASSWORD`. The defaults are `POSTGRES_VERSION=18` and `RESOLVE_LIBRARY=studio`. If you need the [web panel or pgAdmin](docs/setup.md#options-for-a-new-server), enable them before the first start.

You can check names, paths and the backup schedule with `python scripts/doctor.py` (Python 3.10+).

```sh
docker compose config --quiet
docker compose up -d --build
docker compose ps postgres
```

## Create a library

Once `postgres` is `healthy`, create the library in Resolve under **Network → Add Project Library → Create**. The name must match `RESOLVE_LIBRARY`.

| Field | Default setup |
| --- | --- |
| Name | `studio` |
| Location | `127.0.0.1` |
| Username | `postgres` |
| Password | From `.env` |

<a id="join-your-teams-library"></a>

PostgreSQL listens on localhost by default. Before using **Connect** on other workstations, [configure the LAN or VPN address and permissions](docs/setup.md#connect-another-computer).

## Backups

Backups run daily at **02:30 UTC** by default. The `backup-setup` service waits for the library named in `RESOLVE_LIBRARY`. If you set `BACKUP_DATABASES`, it waits for every library on that list.

```sh
docker compose ps -a backup-setup
```

Once `backup-setup` shows `Exited (0)`, you can run a manual backup.

```sh
docker compose exec -T pgbackups /backup.sh
```

The default installation keeps the last checked archive at `backups/last/studio-checked.backup`. With the integrated web panel, the default location is a [Docker volume](docs/operations.md#back-up-a-library).

After a failed job, the `-checked.backup` file may still hold the previous backup. Check its timestamp. You can [test a restore on a separate instance](docs/operations.md#test-a-restore) or [run a restore check after every backup](docs/operations.md#automatic-backup-checks).

<a id="unraid-community-apps"></a>

## Administration

- [NAS deployment](docs/setup.md#single-file-deployment) and [the Unraid web panel](docs/setup.md#unraid-community-apps)
- [Schedules, retention and multiple libraries](docs/operations.md#schedule-and-multiple-libraries)
- [Replication](docs/wizard.md#3-verify-replication) and [recovery after a disk failure](docs/recovery.md)
- [Troubleshooting](docs/operations.md#troubleshooting) and [bug reports](https://github.com/LukaszOn/davinci-resolve-project-server/issues/new/choose)

Based on [Elliot Matson’s project](https://github.com/elliotmatson/Docker-Davinci-Resolve-Project-Server). Independent of Blackmagic Design. [MIT license](LICENSE) · [Security](SECURITY.md)
