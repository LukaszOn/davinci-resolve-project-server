# Set up a primary and a standby

[Project Server](../README.md) · [Polski](para.md)

**For trials on two new hosts only.** Work in Resolve on the primary. The standby replays changes and waits for an administrator to approve a switch. Recent writes may be missing. Deletions replicate too, so keep an [independent off-host backup](recovery.md).

Already hosting a library? Keep its configuration. [Test a restore](operations.md) and try the pair separately. [Manual Compose setup](replication.md) is a separate option. Keep its commands separate from the wizard.

## 1. Prepare two packages

Use two Linux hosts with the same CPU architecture, local Docker with current Compose and an encrypted VPN with stable IPv4 addresses. Restrict port 5432 to trusted devices. The wizard leaves VPN and firewall settings unchanged.

Extract the project in a private directory on Linux with Bash and GNU tar. Run `bash replication/pair.sh en`. Enter the primary VPN address, the standby address as seen by PostgreSQL, the PostgreSQL major version (16–18), the library name and an editor login. If Docker replaces the standby address with a shared gateway, stop and check routing and NAT.

Look in `private/resolve-pair/` for two folders and two archives. Transfer only the matching archive to each host over SSH. **Both contain credentials to download all databases and roles.** The primary package alone contains the administrator password. Protect the entire directory, including extracted files. Never publish it. Keep the `pair.id` files and deployment directories to reuse the same volumes.

## 2. Start the primary

Use an empty private directory on each host. Stop on any error. The `check` command validates the Compose configuration and local Docker selection. You will test connectivity between hosts later.

```sh
tar -xzf primary.tar.gz
cd primary
bash server.sh check
bash server.sh start
```

In Resolve select **Project Manager → Network → Add Project Library → Create**. Use the library name from the wizard, the primary VPN address, the `postgres` login and `POSTGRES_PASSWORD` from `primary.env`. Daily backup setup can finish once the library exists.

Create a regular editor account with the login from the wizard, a SCRAM password and write access to this library. You can use the account setup in the [desktop Manager](setup.md#connect-the-desktop-manager). For the default setup without a certificate, choose **Prefer TLS** only on a trusted encrypted VPN or SSH tunnel. Entering a login in the pair wizard alone does not create an account. Test saving a project as the editor.

## 3. Start the standby

```sh
tar -xzf standby.tar.gz
cd standby
bash server.sh check
bash server.sh seed
bash server.sh status
```

Run `seed` once on an empty volume. It downloads and verifies the data before startup. The standby publishes no port. For subsequent starts use `bash server.sh start` in the corresponding host directory. If seeding fails, preserve the volume and check the cause.

Run `bash server.sh status` on both hosts. Expect `standby_streaming` on the standby and `streaming_clients=1` with `reply_recent=true` on the primary. After a test save, `sender_gap_bytes` should return to zero. During outages watch `slot_bytes_left`. The default slot limit is 1 GB of WAL, so the time available to catch up depends on write volume. Losing the slot may require a new copy. See [diagnostics and alerts](replication.md#3-check-that-changes-arrive).

## 4. Administrator-approved emergency switch

**Loss of connectivity alone is insufficient.** Close all projects on every workstation. For a planned rehearsal stop writes, verify synchronization and take a backup. Isolate the previous primary from clients and prevent it from restarting. Stop if you cannot confirm isolation.

Check `bash server.sh status` on the standby. Only after confirming isolation and accepting possible loss of recent changes may the administrator end replication in this direction.

```sh
bash server.sh promote --primary-fenced --accept-possible-data-loss
```

Stop and inspect both servers on any error. Enable write access only after confirmed promotion.

```sh
bash server.sh writer
```

On the workstation replace `backup-host` with the standby SSH alias. Leave the tunnel open.

```sh
ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:55432:127.0.0.1:55432 backup-host
```

In the emergency Manager profile use `127.0.0.1`, port `55432`, the editor login and **the library name as the connection database**. Emergency mode accepts this account and library only. Separately test connecting to the library through the tunnel and saving a sample project in Resolve.

Start backups on the new server. Keep the previous primary isolated. Preserve its data and build a fresh standby from the current writer. Switching back requires another administrator decision.
