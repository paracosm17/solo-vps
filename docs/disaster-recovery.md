# Recover from a lost VPS

If the old VPS is still reachable, [inventory its backups, images and volumes](move.md) while you can fill any gaps. If the server is lost, use a fresh replacement on the same distribution and release, with the exact reviewed Solo VPS source and Coolify version recorded with the backup.

The private VM exercises recovered the panel, a sample database and a file on replacements with Ubuntu 24.04, Ubuntu 26.04 and Debian 13. Each used the same OS release as its source and private HTTPS. Public traffic cutover and cross-release recovery require their own rehearsal.

The [2.2 tests](setup.md#systems-22) use the same OS release and Coolify version on both VMs. This scenario excludes cross-distribution restores and adoption of a running panel with `recover-management`.

## Recovery sequence

```text
old VPS lost
↓
fresh replacement with the same distribution and release
↓
restore Solo VPS operator inputs
↓
apply host baseline + harden SSH
↓
install the same pinned Coolify version fresh
↓
restore Coolify instance database + identity material
↓
restore application PostgreSQL
↓
redeploy immutable application images
↓
repoint DNS if required
↓
verify + audit + public health checks
```

## What must survive outside the old VPS

Before you can claim disaster-recovery readiness, keep these independently recoverable:

1. a reviewed Solo VPS release/source revision;
2. an off-VPS recovery kit;
3. the workstation age private identity and its separate backup;
4. the managed off-site restic repository and encrypted backup credentials;
5. a **Coolify instance database backup** outside the VPS;
6. application PostgreSQL logical backups outside the VPS;
7. Git repositories and **immutable** GHCR image artifacts;
8. DNS/provider account access.

If an application stores important data in **arbitrary persistent volumes**, the core alpha does not automatically protect that data. Add an application-specific backup/restore procedure.

## 1. Export and copy the recovery kit before disaster

On the active controller, run the export from the reviewed Solo VPS checkout. Use a new private destination. Record the exact source commit from that checkout with the kit.

```bash
KIT_PATH="$HOME/solo-vps-recovery-kit.tar.gz"
SOURCE_REVISION=$(git rev-parse HEAD) &&
  make recovery-kit-export RECOVERY_KIT_OUTPUT="$KIT_PATH" RECOVERY_SOURCE_REVISION="$SOURCE_REVISION"
```

Copy the archive to a private directory on the workstation or independent storage. From a Solo VPS checkout on the workstation, verify the copied file. Enter its absolute path:

```bash
read -r -p 'Path to the copied recovery kit: ' KIT_PATH
make recovery-kit-verify RECOVERY_KIT_OUTPUT="$KIT_PATH"
```

An export can include non-secret config, public SOPS policy, encrypted bundles and small controller state. If you created encrypted bundles on another computer, check for them there and keep them independently recoverable. Keep the private age identity and administrator SSH key in separate protected storage.

## 2. Prepare the replacement VPS

Provision Ubuntu 26.04, Ubuntu 24.04 or Debian 13, matching the original host. Before restoring data, keep public traffic and any deployment jobs pointed away from the new host.

On the new VPS, prepare the work directory and extract the verified kit into the external data directory. The command refuses to overwrite existing files. Use the same `SOLO_VPS_DATA_DIR` for extraction and subsequent setup when using a custom data directory.

```bash
read -r -p 'Path to the copied recovery kit: ' KIT_PATH
make recovery-kit-extract RECOVERY_KIT_OUTPUT="$KIT_PATH"
```

Set `server.host` to the replacement address and keep the original `server.hostname` so restic finds the existing repository and matching snapshots. Recreate the inventory for the new host. Verify the new SSH host fingerprint over the provider console. Use the fresh-host and administrator-access steps in [Quick Start](quick-start.md), including `make apply`, a fresh administrator login and sudo check, then `make secure`.

## 3. Install Coolify fresh

Install the **same supported pinned Coolify version** as a new platform:

```bash
make platform
```

Do not overlay the old `/data/coolify` tree on top of a running fresh installation.

## 4. Stage the restic filesystem material

Use the original `backup.enc.yaml` and age key on the workstation to [deliver runtime credentials](backups-restic.md). On the replacement VPS, install the backup runtime and check access with `make backup-repository-adopt`. A repository access failure calls for checking the endpoint, host name and credentials. The repository already exists.

On the replacement VPS, open the project directory as the administrator. Choose a new name for each attempt. Ansible checks that the path is unused and creates a private root-owned directory with mode `0700`. If the command fails, stop and preserve any partial data for inspection. On success, use the same shell for step 5 so `RECOVERY_STAGING_ROOT` stays set.

```bash
unset RECOVERY_STAGING_ROOT && read -r RECOVERY_SUFFIX < /proc/sys/kernel/random/uuid &&
  RECOVERY_STAGING_ROOT="/var/tmp/solo-vps-disaster-recovery/recovery-${RECOVERY_SUFFIX:?}"
```

Once the new name is set, start the restore in this shell.

```bash
make backup-restore-staging RECOVERY_STAGING_ROOT="${RECOVERY_STAGING_ROOT:?}" \
  RECOVERY_STAGING_CONFIRM=I_HAVE_VERIFIED_A_PRIVATE_DISASTER_RECOVERY_STAGING_DIRECTORY
```

The command retains the latest fresh matching snapshot in this directory. Compare the printed snapshot identity and time with your Coolify backup records. If the chosen copy is stale, mismatched or missing essential files, stop and review your recovery inputs. Keep the staged files separate from `/data/coolify`.

## 5. Inspect the Coolify instance backup and restore plan

Download the Coolify instance dump to a private location on the replacement VPS. In the same shell as step 4, enter its absolute path. The read-only plan needs root to read the root-owned staged files.

```bash
read -r -p 'Path to the Coolify instance dump: ' COOLIFY_DUMP_PATH
sudo make coolify-instance-restore-inspect COOLIFY_INSTANCE_BACKUP_ARCHIVE="$COOLIFY_DUMP_PATH"
```

After inspection succeeds:

```bash
sudo make coolify-instance-restore-plan \
  COOLIFY_INSTANCE_BACKUP_ARCHIVE="$COOLIFY_DUMP_PATH" \
  RECOVERY_STAGING_ROOT="$RECOVERY_STAGING_ROOT"
```

The archive inspector uses a local `pg_restore` when available, or the `pg_restore` in the running fresh `coolify-db` container on the replacement VPS. The actual destructive restore is intentionally safety-gated and reserved for the reviewed replacement target.

**Use the same Coolify version on both sides.** The plan and apply steps check the replacement marker, the staged managed marker when present, and any `LATEST_IMAGE` entries in the staged and fresh environments. Conflicting versions, malformed image references or conflicting SHA-256 pins stop recovery before the first container stop or database change. Keep the dump and configuration from the same backup. A readable PostgreSQL dump cannot establish the Coolify version on its own. Verify older snapshots without version metadata against independent records. Never edit the marker or strip an image pin to force a match.

Before stopping services, the restore compares the running panel, the local image ID and the effective Compose configuration. It uses the local Docker socket and ignores inherited Docker contexts and Compose image overrides. All Compose images must already be available locally. Recovery reuses them without pulling new tags. A tag alone cannot prove the original backup's image content. The Make targets use the checkout's Reviewed version. A newer Stable export requires a separately qualified matching installation.

The supported restore keeps the **fresh** platform secrets where appropriate, restores the old Coolify instance database, restores the previous Coolify application encryption key through `APP_PREVIOUS_KEYS`, and restores the required Coolify SSH identities without authorizing every recovered key for localhost login.

### Restore on the verified replacement

Stop before applying unless the provider console confirms you are on the fresh replacement, the archive and snapshot match, and the inspection and plan both passed. The restore replaces the Coolify instance database and temporarily stops the panel. Pause all other platform changes. Keep provider console access open.

In the administrator shell from steps 4–5, choose a unique ID for this recovery. Create its marker only on the replacement. The command refuses to overwrite an existing marker.

```bash
RECOVERY_TARGET_ID=$(basename "$RECOVERY_STAGING_ROOT")
printf '%s\n' "$RECOVERY_TARGET_ID" | sudo sh -c 'umask 077; set -C; cat > /root/.solo-vps-disaster-recovery-target'
```

After the marker is created, apply the restore from the same Solo VPS checkout:

```bash
make coolify-instance-restore-apply \
  COOLIFY_INSTANCE_BACKUP_ARCHIVE="$COOLIFY_DUMP_PATH" \
  RECOVERY_STAGING_ROOT="$RECOVERY_STAGING_ROOT" \
  RECOVERY_TARGET_ID="$RECOVERY_TARGET_ID" \
  RECOVERY_TARGET_CONFIRM=I_HAVE_VERIFIED_THE_REPLACEMENT_VPS_FOR_COOLIFY_RESTORE
```

Expect `PASS Coolify instance database + identity restore`. Sign in to the restored dashboard and check its resources. On any failure, preserve the dump, staged files and marker, then inspect the error before repeating a restore.

## 6. Restore application PostgreSQL

Each protected application database needs its logical archive restored into the replacement database and verified with an application-relevant read-only query.

Use the procedure in [PostgreSQL backups and restore](database-backups.md).

Restoring the Coolify instance database does **not** restore application PostgreSQL contents.

## 7. Redeploy applications

Redeploy from reviewed Git/GHCR sources using exact **immutable** image identities. Do not depend on a mutable tag as disaster-recovery evidence.

Container-image rollback remains separate from database/schema recovery.

## 8. Repoint DNS and verify

If the public address changed, update DNS/provider routing. Then run:

```bash
make verify-coolify
make verify
make audit
```

Finally verify from outside the VPS:

- the public application health endpoint;
- expected application data after PostgreSQL restore;
- external uptime recovery notification;
- optional retained logs, if configured.

## Recovery is complete only when the application is useful

A replacement host that merely boots is not a successful recovery. The proof must establish that:

- Coolify metadata is usable;
- application PostgreSQL contains the expected data;
- immutable applications redeploy;
- public routing works;
- host verification and audit pass;
- the externally visible service is healthy.

## Important boundary

The restic filesystem snapshot, Coolify instance database, application PostgreSQL backups, recovery kit, Git/GHCR artifacts, and provider access are separate inputs by design. Losing the only VPS must not destroy every authority needed to rebuild it.
