# Server setup

[Project Server](../README.md) · [Polski](kreator.md)

Manager 0.10.0 RC2 for Windows x64 can prepare the Docker files without connecting to a database. If you already run a server, [import your existing files](#edit-a-manager-deployment) to keep the passwords and point Docker at the right data.

## 1. Prepare files

Open **Server setup**. For a new installation, use an empty data directory or a new volume.

1. **Server**. Choose **Single server**, enter the library name and select a PostgreSQL version. Keep `127.0.0.1` if Resolve runs on the same computer. Leave **Postgres password** empty to generate a random password.
2. **Backups & services**. Pick a time and time zone (UTC by default). To test each backup, enable **Test backup restores**. [Check how much memory you need](operations.md#automatic-backup-checks).
3. **Review**. Check the address, library name and backup location. Click **Generate files**.
4. **Files**. Click **Save ZIP** for each server. **The archive contains passwords.** Save it in a private folder. Clipboard history and sync may retain any passwords you copy.

To change the Compose project name, port or storage paths, open **Server → Advanced**. Leave the paths blank to use Docker volumes. On a NAS, choose separate directories for data and backups.

### When to choose two servers

To keep a replica on another computer, choose **Two servers** in the first step. Use two hosts with the same architecture and stable IPv4 addresses. Pick a login for the editor who will work during an outage. The standby uses its own volume.

Connect both servers over a trusted LAN or an encrypted VPN. PostgreSQL must see the standby's IP address. If it sees a gateway address, check your NAT rules.

### Work offline

If the servers use a VPN, you can enter an additional primary LAN address for Resolve and Manager. Both addresses must belong to the primary host. Leave the extra field blank for a trusted LAN-only pair. Restrict access to trusted devices.

If internet access fails, keep working locally while the primary is reachable. When connectivity returns check replication. A lost slot requires a standby rebuild. The `lan-only.yml` instructions below apply only to pairs with an additional LAN address.

<details><summary>Restart without a VPN address</summary>

Only when the primary is still the sole writer and Docker cannot bind its VPN address. From the same folder with the same project, volume and existing images run `docker compose -f lan-only.yml up -d --no-build`. Once VPN returns, close projects and resume with `docker compose -f compose.yml up -d --no-build`. Port changes recreate the container. Never run both variants in parallel.

</details>

## 2. Start the server in Docker

Start with the primary. Use SSH to transfer only its ZIP. Extract it into a private directory and open `START.txt`. With an up-to-date version of Docker Compose and BuildKit, run these commands in order from the directory containing `.env` and `compose.yml`.

```sh
docker compose config --quiet
docker compose up -d --build
docker compose ps -a
```

If your NAS has a Compose editor, you can create a new project there. Paste `compose.yml` into the editor and `.env` into its environment section. Enable builds. If the editor lacks support for `dockerfile_inline` or `secrets.environment`, use a terminal and the files from the ZIP.

Once `postgres` is `healthy`, [create the library in Resolve](../README.md#create-a-library). Use the name from `RESOLVE_LIBRARY`, the login `postgres` and the password from `POSTGRES_PASSWORD`. [Make your first backup](operations.md#back-up-a-library) and test a restore. The [web panel and pgAdmin](setup.md#options-for-a-new-server) are local to the server by default.

### Connect Manager

1. In **Connections**, enter the address, port and connection database `postgres`. The default installation has no TLS certificate. On localhost or over a private VPN, choose **Prefer TLS** and check whether the connection is encrypted.
2. Select a library and refresh the view. In **Backups**, check the last server backup time and confirm the file exists on disk.
3. To add an editor, sign in as a PostgreSQL administrator and choose **Users → Enable accounts**. If Manager lists missing rules, add them to `pg_hba.conf`, reload the configuration and click **Check rules**. Confirm installation once the checks pass. Manager does not edit server files.

### If you have a second server

Create a regular editor account with the login you chose in the wizard, a SCRAM password and write access to the library. Test a save in Resolve on the primary.

On the second server, extract its own ZIP and follow `START.txt`. On first startup, the standby downloads a copy to an empty volume and verifies it. It exposes no port. Keep both packages, project names and volumes. Creating a new pair from scratch changes the passwords and identifiers.

## 3. Verify replication

Choose **Replication → Check**. A dash means no reading. Estimated time depends on recent writes and remaining WAL capacity. History covers changes observed on this computer.

On the primary expect `streaming_clients=1` and `reply_recent=true`.

```sh
docker compose exec -T -u postgres postgres sh /opt/replication/status.sh
```

On the standby expect `standby_streaming`.

```sh
docker compose exec -T -u postgres standby sh /opt/replication/status.sh
```

After a test save, confirm that `sender_gap_bytes` returns to zero on the primary. A long outage can exhaust WAL retention and require a new copy. The wizard webhook reports backups. [Replication alerts](replication.md#longer-outages-and-alerts) need separate setup.

## Manual failover

**Loss of connectivity alone is insufficient.** Close all projects on every workstation. For a planned rehearsal stop writes, verify synchronization and take a backup. Isolate the previous primary from clients and prevent it restarting. Stop if you cannot confirm isolation.

### With Manager

Use the original wizard pair with the original Compose project name and volume. Prepare local Docker access on the standby host, Bash and a working editor login. Keep the trusted standby files `compose.yml`, `writer.yml` and `.env` together. Upgrade older pairs before an outage. Import both ZIPs, export and rebuild under the original project names. The script alone cannot update the image.

1. Choose **Replication → Emergency switch** and disconnect Manager. Disconnecting the app does not isolate a server.
2. Run `bash standby-control.sh check` in the standby directory. Paste only the `DPM1|READY|…` line into Manager and click **Check**. The script checks replay and the editor's permissions. It cannot detect changes the standby never received. At this point the standby is still read-only.
3. Once you have confirmed isolation and the administrator accepts the risk of losing recent changes, type the project name. Click **Prepare command**, then **Prepare**.
4. The administrator runs the command **once**, from the same directory, within 10 minutes. The script repeats its checks and enables writes on the same volume.
5. On success, paste only the `DPM1|ACTIVE|…` line and click **Verify receipt**. Choose **Fill profile** and [open the SSH tunnel](#connect-after-promotion). Manager fills in the profile without a password. You run the commands and change the connection in Resolve yourself.

**On error or session loss, stop and inspect both servers.** Keep the previous primary isolated. Do not retry activation or bypass a refusal with the manual instructions.

### Alternative procedure without Manager

Check the standby status. Only after an administrator accepts possible loss of recent changes may you end replication in this direction.

```sh
docker compose exec -T standby bash /opt/replication/promote.sh --primary-fenced --accept-possible-data-loss
```

Stop on any error. Only after confirmed promotion, run the standby package's `writer.yml` from the same directory with the same Compose project name and volume. If your editor assigned a project name, supply it via `-p` for every Compose command.

```sh
docker compose stop standby
docker compose -f writer.yml up -d --build --wait
```

### Connect after promotion

On the workstation replace `backup-host` with your SSH alias and open a tunnel.

```sh
ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:55432:127.0.0.1:55432 backup-host
```

For the emergency profile in Manager, use `127.0.0.1`, port `55432` and the editor login. Set the connection database to the library name. Connect Resolve to the promoted server and save a test project. Set up separate backups. Keep the previous primary isolated until you rebuild a standby from the latest data.

## Edit a Manager deployment

1. [Back up the server](operations.md#recover-the-server-with-team-accounts). Check the project name in Docker.
2. Choose **Server setup → Import files**. Open the original ZIP or `compose.yml` with `.env` in the same folder. For a pair, start with the primary. Click **Load standby** and select the matching package with `writer.yml`. Manager may reject incomplete or manually edited sets.
3. Save the new files separately. Manager keeps the project name, PostgreSQL version, library, data directory and existing passwords. Compare them with the running installation and [update the same project](operations.md#upgrade).

If you change the backup directory, previous archives stay in the old location. If you change the port, update the clients, network rules and standby package together.

Without the Windows app, use [manual setup](setup.md) or the [Bash wizard](pair.md).

## Return to primary

**Only after working on the standby.** For a network interruption, just verify sync. If both servers accepted writes, stop and preserve both versions.

<details><summary>Administrator · maintenance window</summary>

For a wizard pair on matching PostgreSQL builds and architectures without extra tablespaces. Requires the original files and matching credentials. Examples assume PostgreSQL 16, Linux and Docker volumes. Stop on any error.

1. Close Resolve. Isolate both servers from clients and prevent automatic restarts. Preserve original data and backups. On the emergency host prepare an empty private folder on encrypted media. Stop the writer and copy its volume.

   ```bash
   docker compose -f writer.yml stop standby &&
   id=$(docker compose -f writer.yml ps -a -q standby) &&
   test -n "$id" && test "$(docker inspect -f '{{.State.Status}}' "$id")" = exited &&
   docker cp -a "$id":/var/lib/postgresql/replica/. /secure/writer-copy/
   ```

2. Transfer the copy to the primary. Check integrity, date, version, permissions and origin. Retain the original `backup-auth` and, with the panel, `panel-secrets` volumes. After disk loss restore them under the same names.

3. In Manager choose **Server setup → Import files**. Select the primary ZIP, then the standby. Click **Return after failover**. Save both new ZIPs and extract each on its host into an empty folder. Do not override project names with `-p`.

4. Prepare the volume in the new primary folder. The script checks the copy and service credentials offline. Clients stay disconnected.

   ```bash
   bash restore.sh --both-fenced --verified-copy /secure/writer-copy
   ```

5. After administrator approval start the primary with clients still blocked. Wait for `backup-setup` to reach `Exited (0)`.

   ```bash
   docker compose up -d --build --wait postgres &&
   docker compose up -d --build &&
   docker compose ps -a backup-setup
   ```

6. Verify latest edits and the editor account. Make a [fresh backup and test restore](operations.md#test-a-restore). Start the new standby in its own folder.

   ```bash
   docker compose up -d --build --wait standby
   ```

Verify sync and test a save in Resolve before reconnecting the team. Keep this new ZIP pair for future recovery. Leave old deployments stopped. Keep the shared credentials volumes.

</details>
