# Update Solo VPS, Coolify and Traefik

These standalone commands apply to **single**. On an enrolled [Mini](../mini.md) use `bin/solo-vps mini status --profile "$profile"`. Leave single-host writers disabled.

When a new version appears, start with the channel that matches your installation. Use **Reviewed** for the normal update and read the exact Solo VPS release notes. If you are testing **Stable** on a disposable guided installation, use its local planner on the VPS. Prepare backups before either kind of runtime change.

## Choose the channel

**Reviewed** installs Coolify 4.7.10 by default. In v2.4.1 you can opt into the experimental **Stable** channel for compatible patches within the same minor version. Updating the Solo VPS CLI leaves Coolify unchanged.

### Reviewed workflow

Run the remaining commands in Bash or WSL from the existing Solo VPS controller. Preserve config, inventory and keys. On a VPS controller start in `~/solo-vps` as the administrator. If registration rejects group-writable Ansible tools from an old wizard, use `make runtime-tools` in the updated trusted checkout. It removes group write from specific paths owned by the current user in the private default layout. Review custom or shared paths separately.

## What gets updated

In Coolify, select the existing local server by its current display name. New installations use `server.hostname`; custom UI names are preserved. During preflight, the old default name may still be visible; the upgrade initializes it afterward.

| Component | What changes | How to update |
| --- | --- | --- |
| Solo VPS | Automation source and reviewed component versions | Prepare a new checkout of a published tag |
| Coolify | Dashboard, its database and platform containers | From the new source, run `coolify-upgrade-preflight`, then `coolify-upgrade` |
| Traefik | Reverse proxy image | Run `proxy-upgrade-preflight`, then `proxy-upgrade` |

A source update alone leaves running containers intact. When both components need updating, use **Solo VPS → Coolify → Traefik → verification**. Apply only the transitions required by the selected Solo VPS release notes.

## 1. Find a reviewed update

<a id="compare-versions-in-the-v200-cli"></a>

<a id="compare-versions-in-the-v210-cli"></a>
<a id="compare-versions-in-the-v211-cli"></a>
<a id="compare-versions-in-the-v220-cli"></a>
<a id="compare-versions-in-the-v230-cli"></a>

### Compare versions in the v2.4.1 CLI

Choose one command from a reviewed v2.4.1 checkout on Linux or WSL. Leave the registered source unchanged.

| Question | Command | Reads |
| --- | --- | --- |
| What is running, what has Solo VPS checked and what did Coolify publish? | `bin/solo-vps versions` | [Registration](../command-reference.md), one host observation and GitHub Releases |
| What if I started from an older release? | `bin/solo-vps versions --from-tag v0.2.7` | GitHub Releases only, without registration or VPS access |
| What did I register on this controller? | `bin/solo-vps versions --offline` | Local registration, journal and checked-out release only |

The report never starts an update. `Observed` shows running Coolify, Traefik and Sentinel container versions. `Registered` describes the controller source. `Reviewed` shows the latest qualified Solo VPS target and its evidence level. `Upstream` is a separate Coolify announcement. If it is newer, keep the reviewed version until a compatible Solo VPS release is published. An Ubuntu reboot request is reported separately.

**Example with v0.2.9 as the destination.** Starting at v0.2.7, the published manifests describe Coolify 4.7.3 → 4.7.8 (v0.2.8) → 4.7.10 (v0.2.9). A Coolify 4.7.11 announcement adds no step. Starting at v0.2.6, the path stops before v0.2.7. That target requires 4.6.0 and the earlier release provides 4.5.3. Keep the working installation while you investigate the missing transition. Never fill the gap with an upstream installer.

When a live report returns `ROUTE_FOUND`, preview **only its first step**. For the example above, run `bin/solo-vps update --plan --tag v0.2.8`. Read the exact release notes and complete the recovery preparation below. The supported changes still use the release-specific manual procedure. Verify the application, HTTPS, dashboard and Sentinel after each step. Recheck the actual versions before proceeding. A manual change can leave the CLI registration behind. Stop on drift and retain the registration and journal. The version planner leaves the registration in place. For a compatible ordinary registration use [the separate selector](../maintenance.md#select-source).

Treat an unavailable or stale host, pending work, an unverified tag, a different proxy image or missing Sentinel evidence as a stop. Traefik changes require a separate review. The container checks use reviewed x86_64 identities. On ARM64 the report shows the observed versions and withholds a personalized preview. A tag-only comparison never establishes host readiness. See [the agent guide](../agents.md) for the JSON response and bounds.

**GitHub asked me to wait.** If you see `GITHUB_RATE_LIMIT`, use the UTC retry time when one is shown. The local `versions --offline` command can still check the registration. Use the online comparison to choose the supported first step. If only Coolify news is unavailable, the reviewed Solo VPS result remains visible.

### Check from a published Make release

From your current project directory:

```bash
make updates-check
make updates-plan
```

The first command checks GitHub Releases for **Solo VPS and Coolify**; the second shows the local plan offline. It does not separately discover upstream Traefik releases yet: find its reviewed version in Solo VPS release notes and `config/coolify-release.yml`.

A Coolify notification announces an upstream release. **Reviewed** requires a published Solo VPS release that qualifies the transition. If none exists, retain the working version and wait for compatibility qualification. Editing a version number does not replace that qualification. The experimental Stable plan above checks patches separately.

Your installed checkout continues to use its reviewed version even when upstream releases a newer one. Select a published Solo VPS release whose notes support a transition from your installation. A Traefik-only compatibility release may retain the current Coolify version.

## 2. Choose a release and prepare recovery

Open [Solo VPS GitHub Releases](https://github.com/smisla-net/solo-vps/releases). Read the supported origins, changed components and required actions. If your current version differs, follow the documented intermediate releases.

Before changing runtime:

- prepare and verify fresh backups of the Coolify database/configuration, proxy files/image and application data; retain an encrypted copy outside the VPS;
- confirm administrator SSH and provider console/rescue access work;
- let deployments finish, then pause new deployments and settings changes during the transition;
- check the applications' current `/healthz` and retain the previous source directory.

See [off-site backups](offsite-backups.md), [PostgreSQL backups](postgresql-backups.md) and [recovery boundaries](../upgrades.md#rollback-and-recovery). Automatic local upgrade checkpoints supplement those backups and cannot survive VPS loss.

For a one-command encrypted Coolify database/configuration/proxy export straight to your workstation, use [Encrypted Coolify export](coolify-backups.md). Application data remains a separate backup layer.

## 3. Prepare new Solo VPS source

**Before v2.1.1** the existing checkout may reject the new GitHub organization. Save the output of `make paths` and finish pending operations with their original version. Skip the `make source-update-prepare` block below. Follow the [GitHub ownership change procedure](../command-reference.md#github-owner) with the full verified commit SHA. Keep the previous checkout, its `origin` and the registration intact. Check the new checkout separately before switching.

In the **old** project directory, retain the `make paths` output, then enter the exact published tag from Releases:

```bash
make paths
printf '%s' 'Solo VPS tag from GitHub Releases (v2.4.1): '; read -r RELEASE_VERSION
make source-update-prepare RELEASE_VERSION="$RELEASE_VERSION" && cd "../solo-vps-$RELEASE_VERSION"
```

After preparation succeeds, from the new directory:

```bash
make setup
make paths
make validate
make doctor
make updates-plan
```

Continue only after every command succeeds. Config/inventory paths must match between the old and new directories. Preparation preserves the old checkout and does not update the VPS. Review local changes in the old directory or an already-existing target directory separately before proceeding.

Keep both source directories at their original paths. Staging alone leaves the launcher and controller registration unchanged. For a client update use [`install --fetch`](../command-reference.md#refresh-launcher). To change a compatible registered source or switch back, follow [`maintenance plan solo` and `maintenance apply solo`](../maintenance.md#select-source). Leave an existing observer on its [reader workflow](../existing.md).

## 4. Update Coolify when required by the release

Compare the version shown in the dashboard with `make updates-plan` and the **new checkout's** release notes. When they match, continue to the next required component.

For a supported transition, copy the exact HTTPS URL from **Servers → `server.hostname` → Sentinel → Configuration → Coolify URL**, including a trailing `/` when configured. Sentinel must report **In Sync**.

```bash
printf '%s' 'Exact Coolify URL from Sentinel settings: '; read -r COOLIFY_SENTINEL_URL
export COOLIFY_SENTINEL_URL
make coolify-upgrade-preflight
```

After preflight succeeds and backups are verified:

```bash
COOLIFY_UPGRADE_CONFIRM=I_HAVE_REVIEWED_THE_COOLIFY_UPGRADE_PLAN make coolify-upgrade
make verify-coolify
```

The command retains a local checkpoint and performs the reviewed transition. Stop on failure and read [the resume procedure](../upgrades.md#interrupted-upgrade).

Review data migrations in the target Solo VPS release notes before confirming. Coolify patches can delete duplicate environment-variable records or normalize addresses. Source/image rollback does not reverse those changes; keep the pre-upgrade database backup and pause settings/ENV edits until verification finishes.

For Coolify 4.6.0, `COOLIFY_VERSION` is no longer a supported version override: the image tag is authoritative and Solo VPS removes this legacy `.env` entry. Preserve the original `APP_KEY` with the database backup. Existing API tokens with `read`, `write` and `deploy` remain suitable for ordinary deployments when their resource scope permits; **delete operations require the new `delete` ability or `root`**. Do not broaden a deploy-only token just to upgrade. Check token scopes for any custom cleanup automation. Leave optional Coolify host patching disabled because Solo VPS owns host security updates.


For the **4.7.8 → 4.7.10** transition, upgrade directly to 4.7.10; do not install 4.7.9 separately. The upstream tag comparison contains **no database migration files**. The three files managed by Solo VPS (`docker-compose.yml`, `docker-compose.prod.yml`, `.env.production`) are byte-identical to 4.7.8 and retain the same verified SHA-256 values. Coolify's application image still changes to 4.7.10; unchanged Compose artifacts do not mean the runtime update is a no-op.

Compatibility and behavior to review:

- 4.7.9 changes service-network generation: each Compose service joins only its declared networks plus its stack network, instead of every top-level network. If a service communicates across a network, declare that network on that service. An application that accidentally relied on the previous broad attachment may need its Compose file corrected before its next redeploy. Existing running containers are not force-redeployed by this platform upgrade.
- 4.7.9 changes the default Traefik image for **new** proxy configurations to 3.8.0. Existing proxies retain their saved image. Upstream now advertises Traefik 3.8.0 and 3.7.20; this Solo VPS release deliberately keeps the currently installed proxy at **3.7.16**. Coolify may show a separate proxy-update notice. Do not treat it as part of this Coolify upgrade; a Traefik change needs its own reviewed Solo VPS release and explicit proxy lifecycle.
- 4.7.10 restricts Git credentials available to PR preview deployments to the application's own repository. Review previews that need private dependencies from other repositories; configure access within the owning application repository rather than assuming cross-repository credentials are inherited.
- The new Pi-hole template binds DNS to `127.0.0.1` by default to avoid an open resolver. To serve a LAN/VPN, set `PIHOLE_DNS_BIND_ADDRESS` to that interface's address. Do not bind DNS to `0.0.0.0` on a public VPS; Docker-published ports can bypass UFW. This is a template default for new/updated service definitions, not a migration of existing Pi-hole resources.
- 4.7.9 fixes serialization of empty Compose `ports` and `volumes` lists (previously emitted as invalid `{}`). 4.7.10 fixes service image scanning with multiple variable/default expressions, Caddy dynamic configuration creation, cloned service file-storage types/ownership/modes, and service-network recreation after proxy restarts.
- The deploy API now returns the UUID of a deployment already queued or in progress. Start/restart endpoints return HTTP 429 when the deployment queue is full. Custom API clients should treat an existing returned UUID as the active deployment and handle 429 as backpressure, not as an unknown deployment. The Solo VPS reference API deployment flow should be checked against the installed 4.7.10 behavior before claiming a new app-deployment qualification.
- Security updates include Laravel 12.74.0, serversideup/php 5.2.2, nginx 1.31.10 and cloudflared 2026.11.2. PR preview Git credential scope is narrower.
- Upstream `upstream.json` now groups helper/Sentinel versions by major channel. Helper remains 1.0.19; Sentinel remains **1.1.5**, and the Sentinel-host digest is unchanged. Upstream no longer syncs helper/Sentinel versions to the CDN; their own releases set them. Solo VPS pins Sentinel explicitly and does not consume this file as one of its three managed artifacts.

No new Sentinel update, proxy update, port change, Compose artifact change or database migration is required for this Coolify-only transition. Preserve the existing transaction/checkpoint/forward-resume path and verify the Coolify, PostgreSQL, Redis, Sentinel and proxy health before resuming application deployments.

See the [4.7.10 source review](https://github.com/smisla-net/solo-vps/blob/main/reviews/2026-11-29-coolify-4710-source.md), [upstream 4.7.9](https://github.com/coollabsio/coolify/releases/tag/v4.7.9), and [upstream 4.7.10](https://github.com/coollabsio/coolify/releases/tag/v4.7.10). The [maintained-host production record](https://github.com/smisla-net/solo-vps/blob/main/reviews/2026-11-29-coolify-4710-production.md) records bounded V5 for the 4.7.8 → 4.7.10 managed platform transition. It does not establish fresh-install V4, application-specific API/deployment smoke or independent restore evidence.

For the **4.7.3 → 4.7.8** transition, go directly to 4.7.8; do not install 4.7.7 first. The 4.7.6/4.7.7 security changes update the PHP/nginx/Node.js dependencies and restrict PHP-FPM to loopback inside the container. The updated production Compose file uses authenticated Redis and explicit PostgreSQL healthchecks; Solo VPS verifies both control-plane containers before completing the upgrade. Sentinel stays at **1.1.5** (both reviewed x86_64 identities), Traefik stays at **3.7.16**; no separate proxy upgrade is needed.

Before resuming deployments, review these upstream compatibility changes:

- The 4.7.7 migration removes duplicate resource/preview ENV records, keeping the most recently updated non-empty value (or the newest empty record if all are empty), and rewrites stored `ws://`/`wss://` resource domains to HTTP/HTTPS. Existing custom healthcheck response texts are cleared; reconfigure them if needed. Check the affected settings and HTTPS/WebSocket routes without printing secrets.
- 4.7.8 fixes the 4.7.7 variable-based short-syntax Compose bind-mount regression. Existing volume mappings stay in use while their Persistent Storage entry exists. Do not delete that entry or redeploy with a changed mount without checking the existing data and mount identity.
- Public PR previews no longer receive variables resolving to production values; give previews distinct values. Compose repository `env_file` and `include` handling changes; verify Compose applications on their next deployment. The include feature requires Compose 2.25 or later; it is not required for the Solo VPS control-plane Compose.
- Review custom API clients for narrower secret access and new Compose validation (422), invited-account SSO linking, and database backup retention per database. Existing one-click service images are not automatically upgraded.

See the [source review](https://github.com/smisla-net/solo-vps/blob/main/reviews/2026-11-26-coolify-478-source.md) and the [upstream 4.7.8 release](https://github.com/coollabsio/coolify/releases/tag/v4.7.8). The [maintained-host production record](https://github.com/smisla-net/solo-vps/blob/main/reviews/2026-11-26-coolify-478-production.md) qualifies the observed 4.7.3 → 4.7.8 transition at bounded V5; it does not establish fresh-install, application-specific deployment or restore evidence.

For the historical **4.6.0 → 4.7.3** transition, Coolify 4.7.0 makes queued **webhook** deployments auto-cancel when a newer push supersedes them. The existing Solo VPS GitHub Actions API deployment and image rollback paths are not automatically cancelled; `/api/v1/deploy` defaults to `cancel_previous=none`. To keep all queued webhook builds, disable the queued-deployment auto-cancel setting in `Advanced → Deployment` for each application **after the upgrade but before resuming webhook pushes** (the API field is `is_auto_cancel_queued_deployments_enabled`). Do not opt in to cancelling building deployments without reviewing its effects.

Coolify 4.7.x also tightens team/server/resource authorizations: deploy-only API tokens cannot create new previews or change images without write access to that resource, cloud provider token API is limited to team admins/owners, and some team credentials/S3 actions require team-wide write access. **Do not broaden CI tokens** to fix an unexpected `403`; first inspect the target resource grants. SSH and Git host keys are pinned on first connection; verify unexpected key-change alerts rather than disabling checking. Resend API clients must use `resend_from_address`/`resend_from_name` (previous values are migrated). Existing databases keep their image; new database defaults change. Scheduled tasks that keep failing can be disabled after 10 failures over more than 24 hours; database backups are not auto-disabled.

For that historical transition, the target Sentinel is **1.1.5**, while the reviewed origin is **1.1.3**. Coolify 4.7.3 discovers outdated Sentinels on heartbeat and dispatches a native update, so a healthy pre-upgrade 1.1.3 or already-updated 1.1.5 is accepted. Post-upgrade Solo VPS verifies exactly the 1.1.5 image and API version. If synchronization is delayed or fails, **preserve the transaction/checkpoint and inspect the Sentinel/Coolify logs**; do not delete the marker, downgrade the database, or rerun the upgrade blindly. Traefik remains 3.7.16 and needs no separate proxy image upgrade for this transition.

Use Solo VPS commands for this path. Coolify's **Update** button bypasses its checkpoint, reviewed artifacts and transaction/resume checks; that transition is outside this integration's qualified path.

## 5. Update Traefik when required by the release

The new checkout's `config/coolify-release.yml` defines the target image. Preflight checks the reviewed origin, proxy health, networks and published ports:

```bash
make proxy-upgrade-preflight
```

After it succeeds:

```bash
PROXY_UPGRADE_CONFIRM=I_HAVE_REVIEWED_THE_PROXY_UPGRADE_PLAN make proxy-upgrade
```

The command retains a checkpoint and changes only the image through native Coolify actions. Analytics settings, certificates and route configuration are preserved. Proxy recreation briefly interrupts incoming requests. This is a separate explicit operation; ordinary port reconciliation leaves its version intact.

Stop if the source image is outside the reviewed set. For interruption or rollback, follow [the Traefik procedure](../upgrades.md#traefik-reverse-proxy).

## 6. Verify the result

```bash
make verify
make audit
```

Open the Coolify dashboard and real applications; check `/healthz`, Sentinel **In Sync** and analytics delivery when enabled. Export the new checkpoints off-host. Retain old source and backups until the result is confirmed and your retention period ends.

The update is complete when versions match the selected release, checks pass and applications work. Returning to the old source directory does not undo Coolify migrations. Find Docker, Ubuntu and failed-transition recovery details in [the upgrade reference](../upgrades.md).

If verification fails, keep deployments paused. Record which component changed, retain the backups and use the matching recovery procedure before trying another update. [Upgrade recovery](../upgrades.md#rollback-and-recovery)

## Experimental Stable updates

The 4.7.10 → 4.7.11 update applied four database migrations on a guided Ubuntu 24.04 amd64 host without applications. In a separate private VM, the worker stopped after the switch. Solo VPS refused cancellation and resumed the same plan. The sample application's HTTPS file and PostgreSQL rows matched their original values. The VM used a private address adapter and a test CA. The lab restored the pre-update and migrated backups on separate guests running the corresponding Coolify versions. The 4.7.11 drill called the restore helper directly. Public routing and a full provider recovery remain unverified for this patch.

Stable in v2.4.1 supports guided Ubuntu 24.04, Ubuntu 26.04 and Debian 13 installations on amd64. The executor [matches the recorded system to the live OS](../setup.md#systems-22). If they differ, stop and check the host. Finish pending work with the original code.

If the plan returns `DEPLOYMENTS_ACTIVE`, let queued and running jobs finish. Pause new deployments and request a fresh plan. In a private Ubuntu 24.04 test, Stable stopped during a Coolify deployment. After it finished, the deployed Nginx container kept the same ID, image and HTTP response across the patch, reboot and platform replay.

### Try Stable on the VPS

Use a trusted, independently verified v2.4.1 checkout on the **guided amd64 VPS itself**. Keep the original wizard directory. Run as its administrator. Stable reads the protected installation history directly and needs no workstation registration. The wizard must have reached Dashboard ready with the 4.7.10 integration.

```bash
sudo bin/solo-vps update --channel stable --plan
```

The read-only plan shows the installed and target versions, new database migration count, image digest and plan ID. Agents can add `--json` or use `sudo bin/solo-vps versions --channel stable --json`. `CURRENT` means the host is current. `STABLE_PATCH` identifies an upstream patch outside Solo VPS release qualification. A refusal returns exit 2. Never treat a blocked query as an approval.

The [Coolify Updates page](https://coolify.io/docs/core/instance-management/update) and this command read the same Stable feed. Leave automatic upgrades disabled. **Avoid Upgrade now on a managed VPS.** The [upstream script](https://github.com/coollabsio/coolify/blob/v4.7.10/scripts/upgrade.sh) can replace Compose files and omit the Solo VPS loopback override. Solo VPS keeps the three checked files, verifies GitHub history and Docker Hub content, and recreates only the Coolify service. Existing recognized healthy Traefik and Sentinel images stay in place. A new minor version, changed installation files, an unknown image or a changed migration needs integration review.

**Experimental write path.** Run this experiment only on a disposable installation. Stop deployments, CI triggers and other maintainers for the entire window. Make and verify an independent [encrypted backup](coolify-backups.md), including the credentials needed for recovery. Record application health. The local checkpoint covers the panel database, source configuration and SSH material. Keep separate copies of proxy state, application data and uploads.

```bash
sudo bin/solo-vps update --channel stable
```

Review the release link and enter the displayed target version to approve this exact plan. An authorized agent can use `--approve-plan PLAN_ID` in place of the prompt. The worker repeats the checks, pulls by digest, verifies the image revision, inspects the database dump and preserves a protected transaction. The panel can be briefly unavailable. Success requires the new image, migrations, private ports, HTTPS and a fresh Sentinel report. Recheck application URLs separately and run `make verify-coolify` from the **Stable-aware checkout** as the administrator with the existing inventory. The original v0.3.0 verifier retains its older pins.

Repeat the plan after the update. Check the installed version. If no further eligible patch is available, expect `CURRENT` and zero new migrations. If a newer patch appears, review it as a separate update. Use `--json` only for read-only queries. Omit it when approving or resuming a plan.

After an interruption run the plan again. For `TRANSACTION_PENDING`, check the reported phase, protect the checkpoint under `/var/lib/solo-vps/checkpoints`, and use the same sources. Once the worker has stopped and the state is understood, resume forward with `sudo bin/solo-vps update --channel stable --resume PLAN_ID`. If the unused image was removed during the interruption, the worker can fetch the same digest and verify its identity again. A completed recreation proceeds to verification. With `RECONCILE_CONTAINER`, unknown ownership or a damaged checkpoint, stop for manual inspection. Preserve the checkpoint and all markers. Read the [limits of recovery](../upgrades.md#rollback-and-recovery) before deciding how to proceed. Changing a version string cannot undo a database migration.

**Cancel before switching.** If a pull failed and you want to abandon the plan, first read its ID and phase with `--plan`. Use the original checkout and the exact ID.

```bash
sudo bin/solo-vps update --channel stable --cancel-plan PLAN_ID
```

Cancellation is available only in `reserved`, `pulled` or `checkpoint` while the switch marker is absent. The worker must be gone and the original container, environment and managed version must still match. The command retains checkpoints. After `PLAN_CANCELLED`, request a fresh plan. If cancellation is refused, preserve the journal and inspect the reason. Once switching starts, use forward recovery. Never remove the lock or delete a container to unblock an update.

**Operating after Stable.** Use this checkout for subsequent Stable plans and verification. With a valid Stable receipt, `make platform` verifies Coolify and skips permission and proxy repairs. Review any drift manually. The original wizard is for first installation. Its `setup --check` can report `STATE_CHANGED` against its original pin. Keep its history. The standard [recovery targets](../disaster-recovery.md) use the Reviewed version. There is no automatic return to Reviewed. A 4.7.11 export needs a matching replacement. Keep the verified pre-update export and record the exact installed version. Avoid Reviewed upgrade, resume and restore commands on a Stable installation.

## Status after Stable

If the dashboard survived a cold move and Stable returns `RECOVERY_REQUIRED`, follow the [management recovery guide](../move.md#recover-management-after-a-cold-move). A verified recovered installation uses the same planner and worker. Stable accepts the matching Docker Hub Traefik 3.8.3 image for status and separately approved Stable patches on guided amd64 hosts. This does not authorize a proxy upgrade or change first-install pins.

In v2.4.1 [`solo-vps status --json`](status-and-logs.md) on a registered controller returns `"channel":"stable"` for a verified patch on a healthy host. For example, Coolify 4.7.11 can run with the known Traefik 3.8.2 and Sentinel 1.1.10 images. The default `versions` command compares the host with Reviewed and can still report `VERSION_DRIFT`. To check for another patch, run `sudo bin/solo-vps update --channel stable --plan` on the VPS. Keep the original registration and wizard directory.

## Traefik 3.8.2 or 3.8.3 on a new host

Coolify 4.7.10 can start Traefik 3.8.2 or 3.8.3 even though the reviewed upgrade manifest specifies 3.7.16. With an otherwise matching, healthy amd64 observation and the recognized image digest, `versions --json` includes `proxy_compatibility`. Exit 2, `VERSION_DRIFT` and `REVIEW_PROXY` mean that this running proxy has no verified transition. Leave it in place. Do not downgrade, pull a floating tag or edit the manifest to silence the check. Other identities and failed checks still require investigation.

### Sentinel on Coolify 4.7.10

A healthy Sentinel 1.1.10 appeared on the assisted installation after it passed with 1.1.5. The Ubuntu package update started later. On amd64, `make verify-coolify` and `make verify` accept this second image only with the expected Docker Hub identity, matching agent API version and exact configured HTTPS endpoint. Keep debug disabled. A Reviewed upgrade requires 1.1.5. On 1.1.10, `versions` may return `VERIFY_ONLY` in `sentinel_compatibility`. Stable checks the pinned 1.1.10 image and HTTPS endpoint separately. On a guided host, request `sudo bin/solo-vps update --channel stable --plan` and review all other requirements. Check the address and **In sync** in Coolify. Never replace an image based on a matching version string alone.

## Monitor dependencies and stage a reviewed release

Run `bin/solo-vps versions --watch --json` once per poll on a workstation. No registration is needed. It compares the qualified pins from the latest published Solo VPS manifest with the published Coolify, Traefik and Sentinel releases. `MAJOR`, `MINOR` and `PATCH` describe version numbers only. Keep the pins until qualification. Incomplete or older upstream information returns 2. The command never installs a timer.

The v2.4.1 CLI can prepare **one source checkout** after owner review. From the registered controller with live access, first run `bin/solo-vps versions`. Only when it offers a step, set `TAG` to the first proposed tag. Stop on warnings and check the recovery path. Review the following commands separately.

```bash
read -r -p 'First tag from the reviewed route: ' TAG
bin/solo-vps update --plan --tag "$TAG"
```

After reviewing and approving the plan, enter its full ID:

```bash
read -r -p 'Full approved plan ID: ' PLAN_ID
bin/solo-vps update --prepare "$PLAN_ID" --tag "$TAG"
```

Check the candidate separately:

```bash
bin/solo-vps update --progress --tag "$TAG" --json
```

Set `PLAN_ID` to the full ID from the preview only after approval. Preparation rechecks the installation, current host, supported transition and target commit under the controller lock. It creates a separate checkout and private marker next to the active source. It cannot activate the source or change the host. The JSON progress query reads local state and can verify a completed candidate against GitHub without SSH.

`NOT_STAGED` means there is no local candidate. `SOURCE_STAGED` means the source was verified. From the root of the registered checkout use `cd "../solo-vps-$TAG"` on the same controller. Skip `make source-update-prepare` for this candidate. Continue with the release-specific checks before any change. Keep the registered source. On `STAGING_INCOMPLETE`, `CANDIDATE_CONFLICT` or lost acknowledgement preserve both directories and the marker. Inspect with the owner before doing anything else. Preparation can reuse a fully verified candidate. It never overwrites a partial one.
