# Recover after a disk failure

[Project Server](../README.md) · [Polski](odbudowa.md)

**Before the disk fails**, store the full Project Server ZIP (including `recovery/`) and a separate private backup safely. If a replacement writer already has newer changes, build a standby from that writer. Never start a second writer.

## 1. Save a private backup

Use local Docker, Compose and Python 3.10+. The source must be a primary running an official PostgreSQL 16–18 image with the standard layout, local administrator access, no extra tablespaces and an internal access file. Replace the container name and use a new directory on mounted, encrypted off-host storage. Check that the storage is mounted first. Allow space in the container's `/tmp` for a temporary full cluster copy. Run outside peak hours.

```sh
python3 recovery/recover.py save resolve_pgsql /secure/offsite/resolve-01 --offline
```

The `--offline` option includes the actual source image. The directory also contains the database, roles and authentication data, SHA-256 checksums and a recovery tool. **Keep the directory private. The backup is not automatically encrypted.** Keep several dated generations. This is a snapshot. Continue daily library backups.

Protect Compose settings, passwords, panel and backup volumes, VPN settings and network rules separately. Additional services such as the panel may need other images. The tool does not recover the entire Unraid system.

## Encrypted option for Unraid without Python

Instead of step 1 you can use Bash, local Docker and OpenSSL 3 with CMS and AES-256-GCM support. The source requirements and temporary space in `/tmp` still apply. Rehearse on a disposable system first. Run these commands on Linux from the kit root and stop on any error.

**On a separate trusted computer**, create the key, choose a strong passphrase at the OpenSSL prompt and record the displayed SHA-256 fingerprint. Use a new destination. Keep two protected copies of the key and store the passphrase separately. Losing either the key or the passphrase prevents recovery.

```sh
bash recovery/portable.sh keys /secure/resolve-keys
```

**On the source**, copy only the public `recovery.crt` file. Keep the scripts in a location others cannot modify. Substitute your container and certificate path. In the example, `/mnt/offsite` must be a separate mounted device with space for the cluster and the image. Enter the previously recorded fingerprint without spaces. Use a new output name for every backup.

```sh
read -r -p 'SHA-256: ' fingerprint
mountpoint -q /mnt/offsite && bash recovery/portable.sh save resolve_pgsql /secure/recovery.crt "$fingerprint" /mnt/offsite/resolve-01
```

Protect the three `.cms` files against loss and replacement. The destination receives encrypted files. The container temporarily stores a cleartext copy which may remain in `/tmp` after an interruption. The image contains PostgreSQL software. Keep taking separate library backups.

**On the isolated recovery host**, use a trusted kit and a new protected destination for the decrypted data. OpenSSL may prompt three times. Use only backups from a trusted source. Anyone with the public certificate can create an alternative archive. Never load unknown Docker images. Leave partial output unused on failure.

```sh
bash recovery/portable.sh open /mnt/offsite/resolve-01 /secure/resolve-keys /secure/offsite/resolve-01
```

Continue with step 2 using Python 3.10+ on the recovery host. Rehearse before a real failure. Verify accounts, permissions and a project in Resolve.

## 2. Verify recovery on a replacement host

Use a compatible CPU architecture, a trusted kit and a backup from secure storage. Checksums detect corruption but cannot authenticate the source. From the extracted kit run

```sh
python3 recovery/recover.py restore /secure/offsite/resolve-01 --load-image
```

The tool checks hashes, loads the image and creates a **new volume**. It runs `pg_verifybackup`, starts PostgreSQL without networking, performs a query and stops the server. Discard partial results on failure. On success, keep the three printed settings including the volume name.

New restores include a `.dpm-recovery` completion marker on the recovered volume. The `recovery/volume.yml` overlay checks it against the volume, image, major version and administrator. On failure keep the original, check the settings and repeat the restore to a fresh volume if needed. Do not remove the marker. Check those settings manually for older sets without one.

## 3. Start after administrator approval

Isolate the old primary first and confirm that no other host has taken over writes. Save the three printed settings in a new private `.env.recovered` file with the original `POSTGRES_USER` and `POSTGRES_PASSWORD` and `POSTGRES_BIND_IP=127.0.0.1`. Changing the file does not reset a restored password. Confirm port 5432 is free.

```sh
docker compose -p resolve-recovered --env-file .env.recovered -f davinci-resolve-project-server.yml -f recovery/volume.yml config --quiet
docker compose -p resolve-recovered --env-file .env.recovered -f davinci-resolve-project-server.yml -f recovery/volume.yml up -d --wait postgres
```

Check accounts, access restrictions and opening and saving a sample project in Resolve. Reestablish backups, VPN access and [replication](replication.md) from a new base backup. Old slots are excluded from physical backups. Test each service before reconnecting the team.

## Rehearse without user data

In the full repository this command uses temporary containers and synthetic data. Choose 16, 17 or 18.

```sh
python3 tests/recovery.py 16
```
