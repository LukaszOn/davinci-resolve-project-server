# Networking and installation

[Project Server](../README.md) · [Polski](instalacja.md)

Keep the Compose file used by the running server. Switching variants can attach an empty volume. If you use `docker-compose.yml`, [add the panel as a separate service](#add-the-panel-to-an-existing-docker-composeyml-installation).

## Options for a new server

Server and backup images for Linux AMD64 and ARM64 are available on GHCR. In the full repository, copy `.env.example` to `.env`. Set `POSTGRES_PASSWORD` and choose where to store your data.

| Installation | Where the database and backups live |
| --- | --- |
| [Default](../README.md#start-a-new-server) | In `data/` and `backups/` next to `docker-compose.yml`. Keep the `deployment/` folder there too. |
| With the integrated web panel | In Docker volumes unless you specify your own paths. The build needs the `panel/` directory from the repository. |
| [Single file](#single-file-deployment) or [Windows setup wizard](wizard.md) | In Docker volumes by default. On a NAS you can specify [your own directories](#key-settings). |

To manage accounts in a browser, set a separate `PANEL_ADMIN_PASSWORD` of at least eight characters in `.env`. Add the following line to the same file.

```ini
COMPOSE_FILE=davinci-resolve-project-server-with-manager.yml
```

After starting the server and creating the library, open the [web panel](http://127.0.0.1:3012) on the server and sign in as `admin`.

For **pgAdmin**, set `COMPOSE_PROFILES=pgadmin`, `PGADMIN_DEFAULT_EMAIL` and a separate `PGADMIN_DEFAULT_PASSWORD`. Use that email address and password to sign in to [pgAdmin](http://127.0.0.1:3001).

Use Docker Compose with support for [secrets from environment variables](https://docs.docker.com/reference/compose-file/secrets/). Put [single quotes](https://docs.docker.com/compose/how-tos/environment-variables/variable-interpolation/#env-file-syntax) around passwords containing `$`. The containers read passwords from files under `/run/secrets`. The `panel-auth` service runs without network access and stores only the web password hash in a private volume.

With Python 3.10 or later, you can run `python scripts/doctor.py` before startup. It checks settings such as library names, addresses and directories without starting containers or displaying passwords. For a fixed daily schedule it prints the next backup time. Time zones other than UTC may need the `tzdata` package.

After [server startup](../README.md#start-a-new-server), panel setup waits for the library named in `RESOLVE_LIBRARY`.

## Connect another computer

1. Set `POSTGRES_BIND_IP` in `.env` to the server’s LAN or VPN address. Restrict TCP port 5432 to trusted devices.
2. Close active projects and run `docker compose up -d` with the existing Compose project name and files. Use the new address on the local workstation as well.
3. Grant access to individual accounts in Manager or the web panel. [Connect in Resolve](../README.md#join-your-teams-library) and verify write access with an editor account.

The default PostgreSQL configuration does not encrypt the connection. Use a private VPN outside a trusted network. Changing the database address leaves the web interfaces on localhost. To reach them from another device, set `PANEL_BIND_IP` or `PGADMIN_BIND_IP` separately to the server’s VPN address. Set `PANEL_SECURE_COOKIE=1` behind an HTTPS reverse proxy.

## Connect the desktop Manager

Enabling accounts in Manager requires PostgreSQL superuser privileges. Under **Connections → Advanced**, set **Connection database** to `postgres`. Select the target library in the toolbar.

### Library permissions

Ask editors to save and close their projects before changing permissions. Revoking the last grant ends that person’s sessions in the library. Locking an account affects the entire server.

If someone still has access after you remove a direct grant, check group membership in Manager. The web panel also shows access through groups. If another administrator changes the list while you’re editing, refresh it and check the selected person again.

- **Passwords.** In the web panel, enter a new password or select the option to generate one. Save it immediately.
- **Removing an account.** Enter the username to confirm. If the account owns data, PostgreSQL may keep its role with sign-in disabled. Choose a different username for the new person. Never delete someone’s objects to free up a name.
- **Profile photos.** Choose a JPG, PNG or WebP, adjust the crop and zoom, click **Use photo** and save the account. After a refresh, both Manager and the web panel show the same thumbnail of up to 128 KB. Resolve has its own profile.

If a library disappears after an update, [check the server and volume](operations.md#troubleshooting) before saving anything.

## Single-file deployment

**Without the web panel**, use the [base file](../davinci-resolve-project-server.yml) from the repository.

**With the web panel**, download `*-with-manager.yml` and `SHA256SUMS` from the same [GitHub release](https://github.com/LukaszOn/davinci-resolve-project-server/releases). Check the file’s checksum. This version pulls a prebuilt panel image from GHCR. The installer has access to PostgreSQL data, so use only a trusted image.

If the release files are unavailable, use the [full repository](#options-for-a-new-server). The repository’s `*-with-manager.yml` builds the image from the `panel/` directory. Copying that file alone to the NAS won’t work.

1. Save the selected file as `compose.yml` in an empty folder.
2. Create a private `.env` beside it with a random `POSTGRES_PASSWORD`. For the panel, set a separate `PANEL_ADMIN_PASSWORD`. Omit `COMPOSE_FILE`.
3. Run `docker compose up -d`. Once `docker compose ps postgres` shows `healthy`, [create a library in Resolve](../README.md#create-a-library). On another computer use the [server’s address](#connect-another-computer).

### Change the integrated panel administrator password

Update `PANEL_ADMIN_PASSWORD` in `.env`. Run the second command only if the first succeeds.

```sh
docker compose run --rm --no-deps panel-auth
docker compose up -d --force-recreate --no-deps resolve-panel
```

Sign in to the panel again. The database stays running.

## Add the panel to an existing docker-compose.yml installation

This procedure keeps your existing server directories. [Back up the server and its accounts](operations.md#recover-the-server-with-team-accounts) first. The installer changes roles and `pg_hba.conf` rules.

Use a shell with `sh` and Python 3 in the repository directory. Replace `studio` with an existing library. The first command creates `panel/.env`. If the file already exists, keep it and skip that command.

```sh
python3 panel/configure.py init --db-host postgres --output panel/.env
PANEL_ENV_FILE=.env \
  PANEL_POSTGRES_CONTAINER="$(docker compose ps -q postgres)" \
  PANEL_POSTGRES_ADMIN="$(docker compose exec -T postgres printenv POSTGRES_USER)" \
  sh panel/install-db.sh studio
docker compose -f docker-compose.yml -f compose.panel.yml up -d --build
```

The installer changes to the `panel/` directory, so `PANEL_ENV_FILE=.env` refers to `panel/.env`. This file holds the panel password and HTTPS cookie setting. Set the address and port in the root `.env`. Keep both `-f` arguments on subsequent Compose runs.

To add another library, repeat only the installer command with its three variables and the new library name. Reuse the same secrets file.

## Unraid Community Apps

If your installation already has a web panel, open it directly. The standalone Unraid container manages accounts only. It does not show backup status.

In the repository directory, replace `your-postgres` with the PostgreSQL container name and `studio` with the library name. On first installation the script saves credentials in `panel/.env`. Keep this file for future runs.

```sh
PANEL_POSTGRES_CONTAINER=your-postgres PANEL_ENV_FILE="$PWD/panel/.env" \
  sh panel/install-db.sh studio
```

1. Choose **Apps → Project Manager for DaVinci Resolve**. Alternatively, save the [XML template](../templates/davinci-project-manager.xml) from a published release under `/boot/config/plugins/dockerMan/templates-user/` and select **Docker → Add Container**. The development template can point to an image that’s still in preparation.
2. Enter the PostgreSQL host. Copy `PANEL_DB_USER` and `PANEL_DB_PASSWORD` from `panel/.env`. Set a separate password for the web administrator.
3. Restrict access to the WebUI port on your Unraid network.

## Key settings

| Setting | Meaning |
| --- | --- |
| `POSTGRES_VERSION` | Defaults to 18. Also supports 16 and 17. Changing major versions requires a [migration](operations.md#upgrade). |
| `RESOLVE_LIBRARY` | Library name in Resolve. Defaults to `studio`. Setting it in `.env` does not create the library. |
| `POSTGRES_DATA_DIR` | Data directory. The default in `docker-compose.yml` is `./data/postgres-<version>`. PostgreSQL uses `<version>/docker` inside it. |
| `BACKUP_DIR` | Separate backup directory. On a NAS use an absolute path on a filesystem that supports hard links. |
| `PANEL_DB_USER` | Panel service login, default `resolve_panel_agent`. Set before installation. |
| `PGADMIN_PORT`, `PANEL_PORT` | Web ports, default 3001 and 3012. |
