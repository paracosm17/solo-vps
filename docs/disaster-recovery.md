# Recover from a lost VPS

If the original VPS is still available, [prepare for a move](move.md) first. Account for uploads, database copies, images and the last successful restore of each resource while you can still correct gaps.

If the **old VPS is lost**, rebuild on a fresh Ubuntu LTS replacement. Release v0.3.0 targets Ubuntu 24.04 only.

Use the same Ubuntu LTS release as the lost host. Private VM tests of the development version restored the panel, a sample database and a file on separate replacements within Ubuntu 24.04 and within Ubuntu 26.04. The tests used private HTTPS. They did not cover moving between Ubuntu releases or switching public traffic. The earlier provider recovery exercise used Ubuntu 24.04.

> Use the source release and Coolify version associated with the recovery backup. A patch upgrade test does not prove a complete replacement-host recovery on the current release. Verify recovery on a separate target before relying on it for important data.

## Recovery sequence

```text
old VPS lost
↓
fresh replacement with the same Ubuntu LTS release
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

Create a kit to a protected path:

```bash
make recovery-kit-export \
  RECOVERY_KIT_OUTPUT="$HOME/solo-vps-recovery-kit.tar.gz" \
  RECOVERY_SOURCE_REVISION='<release-or-reviewed-revision>'
```

Copy that archive **off the VPS**, then verify the copied file there:

```bash
make recovery-kit-verify \
  RECOVERY_KIT_OUTPUT=/path/to/copied/solo-vps-recovery-kit.tar.gz
```

The kit may contain config, SOPS public policy/ciphertext, and small controller state. It never contains the age private key, SSH private keys, or plaintext storage credentials.

## 2. Prepare the replacement VPS

Provision a clean replacement on the same Ubuntu LTS release as the lost host. Use Ubuntu 24.04 for v0.3.0 and obtain the reviewed Solo VPS source revision.

Extract the verified recovery inputs into the external Solo VPS data root without overwriting existing files:

```bash
make recovery-kit-extract \
  RECOVERY_KIT_OUTPUT=/path/to/copied/solo-vps-recovery-kit.tar.gz
```

Update `server.host` to the replacement address. Keep the intended hostname stable when restoring the same installation identity.

Run the normal host lifecycle through the hardened administrator path:

```bash
make apply
make secure
```

## 3. Install Coolify fresh

Install the **same supported pinned Coolify version** as a new platform:

```bash
make platform
```

Do not overlay the old `/data/coolify` tree on top of a running fresh installation.

## 4. Stage the restic filesystem material

Install the backup runtime/credentials on the replacement and restore the selected snapshot into a **new private staging directory**:

```bash
RECOVERY_STAGING_ROOT=/var/tmp/solo-vps-disaster-recovery/recovery-<id> \
RECOVERY_STAGING_CONFIRM=I_HAVE_VERIFIED_A_PRIVATE_DISASTER_RECOVERY_STAGING_DIRECTORY \
make backup-restore-staging
```

The target must be a new empty private path. The staged tree is input to the recovery procedure, not a direct overlay.

## 5. Inspect the Coolify instance backup and restore plan

```bash
make coolify-instance-restore-inspect \
  COOLIFY_INSTANCE_BACKUP_ARCHIVE=/path/to/coolify-instance.dmp

make coolify-instance-restore-plan \
  COOLIFY_INSTANCE_BACKUP_ARCHIVE=/path/to/coolify-instance.dmp \
  RECOVERY_STAGING_ROOT=/var/tmp/solo-vps-disaster-recovery/recovery-<id>
```

The archive inspector uses a local `pg_restore` when available, or the `pg_restore` in the running fresh `coolify-db` container on the replacement VPS. The actual destructive restore is intentionally safety-gated and reserved for the reviewed replacement target.

**Use the same Coolify version on both sides.** The plan and apply steps check the replacement marker, the staged managed marker when present, and any `LATEST_IMAGE` entries in the staged and fresh environments. Conflicting versions, malformed image references or conflicting SHA-256 pins stop recovery before the first container stop or database change. Keep the dump and configuration from the same backup. A readable PostgreSQL dump cannot establish the Coolify version on its own. Verify older snapshots without version metadata against independent records. Never edit the marker or strip an image pin to force a match.

Before stopping services, the restore compares the running panel, the local image ID and the effective Compose configuration. It uses the local Docker socket and ignores inherited Docker contexts and Compose image overrides. All Compose images must already be available locally. Recovery reuses them without pulling new tags. A tag alone cannot prove the original backup's image content. The Make targets use the checkout's Reviewed version. A newer Stable export requires a separately qualified matching installation.

The supported restore keeps the **fresh** platform secrets where appropriate, restores the old Coolify instance database, restores the previous Coolify application encryption key through `APP_PREVIOUS_KEYS`, and restores the required Coolify SSH identities without authorizing every recovered key for localhost login.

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
