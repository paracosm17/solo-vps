# Upgrade guide

Use the [platform update walkthrough](operations/updates.md) for a working Solo VPS. This reference covers host and tool updates and describes what to do when an upgrade stops.

Record which component changes before entering a maintenance window. A Solo VPS source checkout, a Coolify update, a Traefik image change and a Docker package change have separate procedures.

## Upgrade safety model

1. Record the exact installed versions and choose a release that supports the planned transition.
2. Confirm administrator SSH and provider console access. Verify a recent off-host backup and an isolated restore.
3. Run the component's read-only preflight. If it reports unexpected versions, active work or a pending transaction, stop and investigate.
4. Change one component, then verify it before moving to the next one.
5. Run `make verify` and `make audit`. Open the dashboard and the actual application URLs and confirm expected behavior.

If a change cannot describe its recovery path, it is not ready for production execution. A previous project checkout is **not** a generic runtime rollback. Use the component's own recovery path for package changes, database migrations and external state.

## Check for updates

Run from your workstation checkout:

```bash
make updates-check
make updates-check UPDATE_COMPONENT=coolify
make updates-plan
```

`updates-check` reads published GitHub releases for Solo VPS and Coolify. It prints the exact source revision, the reviewed Coolify target and its evidence, and upstream release notes. It never installs a discovered version. `updates-plan` is offline. For an untagged checkout, the installed Solo VPS release comparison is unknown; the exact commit is reported instead. A network failure or API rate limit stops discovery without changing anything.

Updating Solo VPS source and updating Coolify are separate actions. Small reviewed compatibility changes can ship in a Solo VPS patch release; a new Coolify patch does not require a Solo VPS minor release. This source's version-neutral release manifest is `config/coolify-release.yml`; the evaluation commands reuse it. Upstream versions still need release-note review, checksummed artifacts, source checks and a test-VPS upgrade before production use.

## Update Solo VPS source

**Before v2.1.1** the existing checkout may reject the new GitHub organization. Save the output of `make paths` and finish pending operations with their original version. Skip the `make source-update-prepare` block below. Follow the [GitHub ownership change procedure](command-reference.md#github-owner) with the full verified commit SHA. Keep the previous checkout, its `origin` and the registration intact. Check the new checkout separately before switching.

Solo VPS source is updated by opening a **new checkout of a reviewed release**, not by running `git pull` in the active checkout. Installation-specific config, inventory and encrypted operator state live outside the source tree, so both checkouts use the same persistent state.

This procedure updates between published releases. Choose a target from [GitHub Releases](https://github.com/smisla-net/solo-vps/releases), then run the following in the **old checkout**, replacing the example with that published tag:

```bash
read -r -p 'Published Solo VPS tag: ' RELEASE_VERSION
make source-update-prepare RELEASE_VERSION="$RELEASE_VERSION" &&
  cd "../solo-vps-$RELEASE_VERSION"
```

For example, if the published tag you chose is `v0.2.3`, the equivalent command is `make source-update-prepare RELEASE_VERSION=v0.2.3`.

The command refuses a dirty old checkout or an existing target directory, clones the exact tag into a sibling directory, and verifies that tag. It does not modify the VPS. Then verify the new source before it changes the VPS:

```bash
make setup
make paths
make validate
make doctor
```

Compare the `make paths` output with the old checkout. The config and inventory paths must be identical. Read the target release notes and run only the explicit subsystem migration or lifecycle command required by that release. If the installed Coolify is the target source's previous supported version, run its read-only `make coolify-upgrade-preflight` before the explicit upgrade; the new source's `make verify` will correctly reject that old runtime until the transition finishes. If runtime already matches the new source, run `make verify` directly. Finish with `make verify` and `make audit`. A source update alone does not require `make secure`, a Docker upgrade, or a Coolify upgrade.

Keep the previous checkout until the new source passes verification and the application remains healthy. Returning to it restores only the previous automation source; it does not undo runtime mutations already performed by a subsystem upgrade.

## Project automation and host configuration

Per-installation **controller state is now external to the checkout**. Before switching source revisions, verify where the active state lives:

```bash
make paths
```

For a reviewed Solo VPS source change:

```bash
make validate
make doctor
# apply only the intended subsystem/lifecycle operation
make verify
make audit
```

Compare your persistent configuration with `config/config.example.yml` when the config schema changes. Preserve a source checkpoint, but do not confuse that checkpoint with host/data rollback.

### Retest an existing VPS after a source fix

Keep the current configuration and inventory. From the new checkout, run `make setup` and `make doctor`, then run only the operation named in the release notes. Finish with `make verify`, `make audit` and application health checks.

Keep fixed paths such as `~/solo-vps` intact while any registration or job refers to them. Check all references before changing an automation path. Preserve both source directories, the configuration and inventory. The [launcher](command-reference.md#refresh-launcher) and the [registered source](maintenance.md#select-source) have separate selection and rollback procedures.

## Docker Engine and Compose

Release v2.4.0 supports **Docker 29.x** on Ubuntu 26.04, Ubuntu 24.04 or Debian 13 on amd64. If only an unreviewed **Docker 30** is available, the role must **fail closed** and stop before installation.

The Docker role uses package state `present`. Therefore **`make docker` does not upgrade an already-installed Docker Engine** merely because a newer package is available.

Before widening the Docker window:

1. review upstream release/security notes;
2. update the lifecycle policy and role defaults together;
3. run Docker contract/unit/QA checks;
4. prove Coolify, exposure, application delivery, backup/restore, `make verify`, and `make audit` on a disposable target;
5. only then change the supported window.

After a reviewed Docker package change:

```bash
make verify-docker
make verify
make audit
```

A source rollback is not a Docker package downgrade.

## Coolify

Use the exact origin and target below. A newer announcement can include database migrations even when all three installation files match. Start with the [version comparison](operations/updates.md) and stop at any unsupported transition. Keep the normal deployment token limited to deployment permissions. Coolify reads its version from the container image. Solo VPS removes the obsolete `COOLIFY_VERSION` entry during installation, upgrade and resume.

**For maintainers.** From the development checkout, run `python3 -m scripts.review_coolify_source --help`. Supply a local copy of the official Coolify repository with both tags, their independently checked commit IDs and the newer tag. The offline report compares the current manifest target with that tag. It lists artifact hashes, migration changes and native adapter differences. Add `--json` for one machine-readable result. A successful comparison grants no installation approval. Review data changes, backups, HTTPS, API delivery and recovery on a disposable machine before changing the supported pair.

**Release status: {{ solo_vps_coolify_qualification }}.** This revision reviews the patch transition shown below; realtime remains in-container Reverb. Read [the current evidence record](https://github.com/smisla-net/solo-vps/blob/main/{{ solo_vps_coolify_evidence }}) and [upstream release notes](https://github.com/coollabsio/coolify/releases/tag/v{{ solo_vps_coolify_target }}).

Use Solo VPS upgrade commands below. The Coolify **Update** button and automatic upgrades bypass its checkpoint, reviewed artifact hashes and transaction/resume checks; they are not a qualified upgrade path for this installation.

Solo VPS manages Coolify through a pinned, reviewed integration. It keeps ownership of the host and Docker configuration instead of handing that responsibility to an unreviewed installer path.

The supported lifecycle pair in this source revision is:

```text
previous supported Coolify: `{{ solo_vps_coolify_origin }}`
current supported Coolify: `{{ solo_vps_coolify_target }}`
transition:                 {{ solo_vps_coolify_origin }} -> {{ solo_vps_coolify_target }}
AUTOUPDATE=false
```

`make update` and `make platform-lifecycle-plan` are read-only planning surfaces.

### Preflight

After preparing this source revision on an existing host, run `make firewall` to establish the bounded proxy ingress guard, then `make verify-firewall`. Keep a working administrator SSH session and provider recovery access. This host protection is required before the platform transition; it also runs before Docker restores containers after reboot.

Before the supported transition, configure **Servers → `server.hostname` → Sentinel → Configuration → Coolify URL** to the working HTTPS dashboard URL in the origin Coolify release, enable and sync Sentinel, and confirm **Sentinel In Sync**. Keep raw management port `8000` and Sentinel port `8888` private. Then run:

```bash
COOLIFY_SENTINEL_URL=https://coolify.example.com make coolify-upgrade-preflight
```

The preflight checks the managed installation, exact version pair, Docker support window, current runtime health, loopback-only management ports, the reviewed HTTPS Sentinel endpoint and privileged boundary, `AUTOUPDATE=false`, and the absence of an unresolved install/upgrade transaction. The Sentinel inspector checks local health and configuration; confirm **Sentinel In Sync** in the UI to prove delivery.

### Upgrade

The mutating path is intentionally confirmation-gated:

```bash
COOLIFY_UPGRADE_CONFIRM=I_HAVE_REVIEWED_THE_COOLIFY_UPGRADE_PLAN \
COOLIFY_SENTINEL_URL=https://coolify.example.com \
make coolify-upgrade
```

Before mutation, the upgrade automatically creates a local checkpoint under `/var/lib/solo-vps/checkpoints/coolify-*`: a custom-format Coolify database dump, an archive of `source` (including `.env`), SSH keys and the ownership marker, plus SHA-256 metadata. `pg_restore --list` validates the dump; failure prevents the upgrade. Only root can access it. The checkpoint survives success/failure and its path is recorded in `.solo-vps-upgrading`. S3 and restic are not required.

This copy contains secrets and excludes application data. It cannot survive VPS loss; archive inspection is not a restore test. Pause deployments and UI/ENV changes before upgrading. For installations with off-site backup enabled, also run `make backup-now`, `make backup-check`, `make backup-restore-test` and verify a fresh Coolify instance database backup before mutation. If forward resume is unsafe, preserve the checkpoint and investigate recovery on a separate test instance at the original version. Automated restore of this local checkpoint is not provided yet. Remove old checkpoints manually only after upgrade verification and your chosen retention period.

### Interrupted upgrade

Solo VPS **does not automatically downgrade Coolify** after an interrupted/failed transition. Coolify **database migrations** may already have run, so blindly restoring only an older container image can create an invalid app/schema pairing.

Inspect the failure first. To explicitly resume the same supported forward transition:

```bash
COOLIFY_UPGRADE_RESUME_CONFIRM=I_HAVE_REVIEWED_THE_INTERRUPTED_COOLIFY_UPGRADE \
make coolify-upgrade-resume
```

Otherwise use the disaster-recovery path with verified recovery inputs. Never delete a transaction marker simply to bypass the safety gate.

## Traefik reverse proxy

Update Coolify first. From the active controller checkout:

```bash
make proxy-upgrade-preflight
PROXY_UPGRADE_CONFIRM=I_HAVE_REVIEWED_THE_PROXY_UPGRADE_PLAN make proxy-upgrade
make verify
make audit
```

The reviewed image and source identities live in `config/coolify-release.yml`. The command changes only the image scalar through Coolify's native Save/Start actions. Analytics, dynamic configuration and certificates remain intact. It requires a healthy owned proxy with TCP 80/443 only, and rejects unexpected content, configuration drift and networks a native restart cannot preserve. Existing application containers are retained; proxy recreation briefly interrupts incoming requests.

Before production execution, prepare and verify a fresh encrypted off-host backup of the Coolify database/configuration and proxy files/image. The upgrade itself creates a root-private checkpoint `/var/lib/solo-vps/checkpoints/proxy-*` before Save: configuration, proxy files and previous image archive, with checksums. Export that generated checkpoint afterward. After success, check HTTPS application URLs and analytics delivery as well as verify/audit.

After interruption, review the retained checkpoint and use `PROXY_UPGRADE_CONFIRM=I_HAVE_REVIEWED_THE_PROXY_UPGRADE_PLAN make proxy-upgrade-resume`. To restore configuration and the previous image:

```bash
PROXY_UPGRADE_CONFIRM=I_HAVE_REVIEWED_THE_PROXY_UPGRADE_PLAN \
PROXY_UPGRADE_CHECKPOINT=/var/lib/solo-vps/checkpoints/proxy-EXAMPLE make proxy-upgrade-rollback
```

Rollback restores configuration and image through Coolify, pinning the previous image's recorded digest. Coolify's native start requires registry access; a failed pull stops before recreation. It does not overwrite current certificates or extract the proxy-files archive; that archive remains available for reviewed manual recovery. Concurrent changes or a different pending transaction stop automatic recovery. Ordinary proxy port reconciliation does not update Traefik.

## Pinned controller and project dependencies

Treat dependency changes as source-maintenance changes. The authoritative sources are:

| Component | Source of truth |
| --- | --- |
| `community.general` | `ansible/requirements.yml` |
| Ansible QA stack | `tools/qa-requirements.txt` |
| SOPS + age | `tools/secrets-toolchain.json` |
| restic | `ansible/roles/backup/defaults/main.yml` |
| sample Python image | `examples/hello-app/Dockerfile` |
| consumer GitHub Actions | `templates/github-actions/hello-app-ci.yml` |
| Docker lifecycle | `docs/contracts/platform-lifecycle-policy.yml` |
| Coolify release and components | `config/coolify-release.yml` |

Update one dependency class at a time: review upstream notes → change the authoritative pin → run its validators/tests → `make validate` → obtain real integration evidence when runtime behavior changes.

Do not replace exact pins with floating `latest` merely for convenience.

## SOPS, age, and restic

For SOPS/age, update `tools/secrets-toolchain.json` from reviewed releases and re-run the project crypto/toolchain checks before retiring known-good binaries.

For restic, update `ansible/roles/backup/defaults/main.yml` and its hashes. Do not make `restic self-update` the Solo VPS management path.

After a reviewed restic change:

```bash
make validate-backup-tooling
make backup-tooling
make verify-backup-tooling
```

When a real repository exists, also prove repository readability and restore behavior before calling the change operationally verified.

## Optional modules

Optional capabilities are not part of the core upgrade path unless you enabled them. Tailscale, Grafana/Alloy, error tracking, pgAdmin, and shell customization should not force unrelated core upgrades.

Each enabled optional module needs its own version source, verification step, and recovery/data-impact note.

## Rollback and recovery

There is no universal `make rollback`.

| Change | Recovery boundary |
| --- | --- |
| Solo VPS source | return to a reviewed source checkpoint; runtime may still need subsystem recovery |
| SSH/firewall/sudo | provider recovery + proven human-admin access |
| Docker | package/runtime-specific recovery |
| Coolify | explicit forward resume or disaster recovery; no automatic downgrade |
| SOPS/age | retain previous verified tooling until new crypto checks pass |
| restic | retain a known-compatible client until repository + restore compatibility is proven |
| application image | container image rollback only |
| database/schema/data | database backup/restore; image rollback does not roll back data |

If a change cannot describe its recovery path, it is not ready for production execution.

## Upgrade checklist

Before:

```text
[ ] exact current and target versions are known
[ ] target is inside the reviewed support window
[ ] release/security notes were reviewed
[ ] backup/recovery prerequisites are proven
[ ] make validate passes
[ ] make doctor passes
[ ] read-only subsystem preflight passes
[ ] disposable proof is planned for runtime/data-sensitive changes
```

After:

```text
[ ] subsystem verifier passes
[ ] make verify passes
[ ] make audit has no unexplained new finding
[ ] public application behavior is checked
[ ] recovery inputs are retained
[ ] source/version evidence is recorded
```

## Current limitations

The supported update scope is:

- source updates use published tags and a new checkout; installation state stays in the external data directory;
- Docker support for v2.4.0 covers 29.x on Ubuntu 26.04, Ubuntu 24.04 or Debian 13 on amd64 without automatic major upgrades,
- only the manifest-selected Coolify transition is represented by the current lifecycle source;
- optional modules retain separate lifecycle contracts.

See [Disaster recovery](disaster-recovery.md) before any change that can affect data or control-plane recovery.
