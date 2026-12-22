# Standby with manual failover

[Project Server](../README.md) · [Polski](replikacja.md)

Choose the [Manager wizard](wizard.md) or [Bash wizard](pair.md) to generate both packages. The commands below apply only to manual setup.

**For rehearsals on two new hosts.** The primary accepts writes. The standby replays changes and stays read-only. If the connection drops, it waits for an administrator. The latest changes may be missing.

Already have a library? Keep your current setup and [verify your backup](operations.md). Keep this example away from existing data. To rehearse locally, use Docker with current Compose and Python. The test creates temporary databases on an isolated network, checks an outage and a manual switch, then removes the fixtures. Choose 16, 17 or 18.

```sh
python tests/replication.py 16
```

## Prepare the hosts

- Use the full repository, the same PostgreSQL version and the same CPU architecture on both hosts. Run Bash commands from the repository root. Define the appropriate function again in each new shell. Stop on any error.
- Connect the hosts through an encrypted VPN. Restrict port 5432 to trusted devices. A private IP alone provides no encryption. Verify routing and the source address after Docker forwarding. A shared NAT gateway requires separate access controls.
- Generate 32 random bytes as 64 hexadecimal characters in a password manager. Set this unique secret as `REPLICATION_PASSWORD` in each host's private settings file. Limit file access to the owner. The `dpm_replica` account can download **all databases and roles**.
- Keep independent backups. Deletions replicate too. Back up configuration files, access rules and panel secrets separately. Later configuration file changes do not travel in the database log.

## 1. New primary

Prepare the [usual .env file](../README.md) without `COMPOSE_FILE`. Set `POSTGRES_BIND_IP` to the IPv4 address of the primary VPN interface. Add `STANDBY_VPN_IP` with the single standby address seen by PostgreSQL. Add the replication secret. Leave the data and backup path settings empty. Keep using the same two Compose files on every start.

```sh
resolve_primary() {
  docker compose -p resolve-primary --env-file .env \
    -f davinci-resolve-project-server.yml -f replication/primary.yml "$@"
}
python scripts/doctor.py -f davinci-resolve-project-server.yml -f replication/primary.yml
resolve_primary up -d --wait postgres
resolve_primary up -d
```

Create the library and a regular editor login with write access and a SCRAM password. Test saving in Resolve and restoring an independent backup. The replication rule is created on first initialization only. Later edits to the address or password in the file do not update the database.

## 2. New standby

Create a separate `.env.standby` file. Match `POSTGRES_VERSION`, `POSTGRES_USER` and `RESOLVE_LIBRARY`. Add the primary address as `PRIMARY_VPN_IP`, the replication secret and the editor login as `EMERGENCY_LOGIN`. Use lowercase letters, digits and underscores, starting with a letter. Keep the administrator password on the primary.

```sh
resolve_replica() {
  docker compose -p resolve-backup --env-file .env.standby -f replication/standby.yml "$@"
}
resolve_replica run --rm --no-deps -T standby seed
resolve_replica up -d --wait --wait-timeout 90 standby
```

`seed` creates and verifies the first copy on an empty volume. Skip it on subsequent starts. The standby publishes no port. If initialization fails, retain the volume and investigate.

## 3. Check that changes arrive

On the primary, check the connection count and lag.

```sh
resolve_primary exec -T -u postgres postgres sh /opt/replication/status.sh
```

On the standby, check the receiver.

```sh
resolve_replica exec -T -u postgres standby sh /opt/replication/status.sh
```

Expect `streaming_clients=1`, `reply_recent=true` and `standby_streaming`. After saving a test project, verify that `sender_gap_bytes` returns to zero. The last transaction can get older while idle. Zero `received_not_replayed_bytes` only indicates an empty local queue. Monitor container health even on quiet days.

For `standby_disconnected`, check the VPN, logs on both hosts and [access rule order](https://www.postgresql.org/docs/16/auth-pg-hba-conf.html). The default `WAL_KEEP_SIZE=256MB` sets a minimum for log retention. Size it for your write rate and monitor disk usage. Fresh installs use the permanent slot `dpm_standby`. `SLOT_WAL_LIMIT=1GB` limits its retention at checkpoints. Disk usage can exceed that value. A long interruption can still invalidate the slot. In that case, take a [new base backup](https://www.postgresql.org/docs/16/warm-standby.html) on a fresh volume.

### Longer outages and alerts

For new installations only, optionally append `-f replication/archive-primary.yml` to primary commands and `-f replication/archive-standby.yml` to standby commands. Set `WAL_ARCHIVE_DIR` on each host to a separate protected archive for this cluster, writable by PostgreSQL on the primary and mounted read-only on the standby. Use storage supporting hard links and atomic operations. Plan retention, capacity alerts and pruning separately. The example never deletes old segments. An unavailable archive can fill the primary disk. If the slot becomes invalid, investigate and recreate it before resuming streaming. Never mix archives across clusters.

On a host with Python and Docker, replace the container name. Add `--watch secrets/notifications.json` only after configuring [private notifications](operations.md). This runs continuously, checks every minute and sends the initial state and changes. Run it under a supervisor. Monitor the host independently for outages. Use the primary check only with the new bounded slot.

```sh
python3 replication/monitor.py standby resolve-backup-standby-1
python3 replication/monitor.py primary resolve-primary-postgres-1
```

## 4. Administrator-only failover

1. Close projects on all workstations. For a planned rehearsal, stop writes and verify synchronization. Keep a backup.
2. **Isolate the old primary from clients and prevent it from restarting.** A lost connection proves neither. Stop if you cannot confirm isolation or assess potential data loss.
3. Check standby status. Run the command below only after accepting the risk. It ends the current replication direction. The script cannot verify physical isolation of the other host.

```sh
resolve_replica exec -T standby bash /opt/replication/promote.sh \
  --primary-fenced --accept-possible-data-loss
```

On error, inspect both servers. After promotion is confirmed, start emergency mode on the same volume. Keep the exact Compose project name.

```sh
resolve_replica stop standby
docker compose -p resolve-backup --env-file .env.standby -f replication/writer.yml up -d --wait
```

Emergency mode permits TCP access for one specified login to one library. The port is bound to `127.0.0.1:55432` on the backup host. On the workstation, replace `backup-host` with your SSH alias and open a tunnel.

```sh
ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:55432:127.0.0.1:55432 backup-host
```

In **Project Manager for DaVinci Resolve**, select the emergency profile with address `127.0.0.1`, port `55432` and the editor login. Set the connection database to the library name. Test opening and saving a sample project. The desktop app selects a connection. Keep database promotion rights, Docker access and MCP credentials out of the app.

Set up backups on the new server separately. Emergency mode starts neither the panel nor the scheduler. Keep the former primary isolated, preserve its data and build a fresh standby from the current writer. [Plan the return as another controlled switch](https://www.postgresql.org/docs/16/warm-standby-failover.html).
