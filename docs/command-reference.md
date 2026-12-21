# Command reference

In v0.5.0, run `sudo bin/solo-vps update --channel stable --plan` on the guided Ubuntu 24.04 amd64 VPS. Add `--json` for a read-only report. Applying requires confirmation. For a pending plan, replace `--plan` with `--resume PLAN_ID` to continue or `--cancel-plan PLAN_ID` to abandon an untouched plan before switching. [Check the phase and recovery requirements](operations/updates.md) first.

**Launcher compatibility.** v0.3.0 predates Stable. Use a verified full v0.5.0 checkout for this experiment. If an older installer fetches v0.5.0 and the next Stable query reports `INCOMPLETE_CONTROLLER`, repeat `install --fetch` with the updated CLI and the same verified tag and commit. The updated installer switches to a complete bundle in a separate directory. Keep the original wizard checkout.

## Workflows in v0.5.0

After a cold move, use [`recover-management`](move.md#recover-management-after-a-cold-move) from a full root checkout. Begin with `--plan --json`. Use `--approve-plan PLAN_ID` only after review. Rollback accepts its own `--rollback ROLLBACK_ID`. The installed launcher does not include this recovery tool.

Run these commands from the reviewed v0.5.0 checkout.

| Task | First command | Result |
| --- | --- | --- |
| [Off-site backups](backups-restic.md) | `bin/solo-vps backup` | Interactive preview. Only `--run` with terminal confirmation can change the target. |
| [Move](move.md) | `bin/solo-vps move --plan` | Repairs or an ordered private rehearsal. |
| [Diagnosis](agents.md) | `bin/solo-vps diagnose` | Evidence and next step. Use `--brief` for a compact agent decision. |
| [Upstream changes](operations/updates.md) | `bin/solo-vps versions --watch` | One advisory poll, independent of the host. |
| [Staging](operations/updates.md) | `bin/solo-vps update --progress --tag "$TAG"` | Inspect a candidate after interruption. |

### Refresh the launcher

From a trusted v0.5.0 copy or compatible installed CLI, `bin/solo-vps install --fetch` resolves the latest published stable release and downloads it into temporary storage. To restrict the release, add `--tag "$CLI_TAG"` and optionally `--commit "$COMMIT"`. Omit `--fetch` to install directly from the verified checkout at that tag. A release without the compatible CLI files stops before switching the launcher. Check `~/.local/bin/solo-vps --help` after installation. Registration and server versions remain separate.

Solo VPS deliberately exposes a small normal lifecycle. Start there; use subsystem targets only for diagnostics, recovery, or a reviewed advanced operation.

> Run `make help` for the supported operator surface, `make help-ops` for operational commands, and `make help-all` only when you need the complete implementation catalog.

## Operator CLI

In a v0.5.0 checkout, add `--issue` to `setup`, `move`, `next`, `status`, `logs`, `versions` or `update --plan` for a [local Markdown draft](agents.md). This selects read-only mode and keeps the query's network requirements and exit code. Choose one output format. Combining it with `--json`, inventory creation or update approval is rejected.

For a new VPS, [guided installation](setup.md) runs from the full v0.5.0 source on the server. `bin/solo-vps setup` is interactive. `setup --check` and `setup --json` only inspect the local prerequisites and handoff state. They never dispatch a change. `install` only installs a launcher.

For an existing server, start with `bin/solo-vps next` on the registered Linux controller. Get one recommendation from current status and the last report without changing the server or contacting GitHub. Use `status` and `logs` for details. At exit 2 stop and review the reason with the owner.

The launcher and the registered server source can differ. The example below uses the v0.5.0 CLI with an existing v0.2.9 installation.

See [read-only JSON for agents](agents.md) for machine-readable queries.

Use [`bin/solo-vps versions`](operations/updates.md) to compare a registered installation with published Solo VPS and Coolify releases. Use `versions --from-tag v0.2.7` to inspect published transitions without a host, or `versions --offline` to inspect the local registration without network access. Append `--json` to any of these queries. This command never approves or runs a change.

Before changing servers, run [`bin/solo-vps move --init`](move.md) once on the workstation to create a private inventory. Read it with `bin/solo-vps move` or `bin/solo-vps move --json`. Both reports work offline without registration. Use `--inventory FILE` for a different inventory and `--kit FILE` when reading a specific recovery kit.

Install the CLI using Git and GitHub CLI. Verify the full commit against the official repository before running the installer. Set `ACTIVE_SOURCE` to the clean v0.2.9 checkout used by the existing controller. Run as its owner.

```bash
(
  set -eu
  umask 077
  CLI_TAG=v0.5.0
  read -r -p 'Absolute path to existing v0.2.9 checkout: ' ACTIVE_SOURCE
  repo=paracosm17/solo-vps
  test "$(gh api "repos/$repo/releases/tags/$CLI_TAG" --jq '.draft == false and .prerelease == false')" = true
  commit=$(gh api "repos/$repo/commits/$CLI_TAG" --jq .sha)
  tmp=$(mktemp -d)
  git clone --quiet --no-checkout --branch "$CLI_TAG" --depth 1 "https://github.com/$repo.git" "$tmp/source"
  test "$(git -C "$tmp/source" rev-parse "refs/tags/$CLI_TAG^{commit}")" = "$commit"
  git -C "$tmp/source" checkout --quiet --detach "$commit"
  "$tmp/source/bin/solo-vps" install --tag "$CLI_TAG" --commit "$commit"
  "$HOME/.local/bin/solo-vps" register --source "$ACTIVE_SOURCE" --tag v0.2.9
)
export PATH="$HOME/.local/bin:$PATH"
solo-vps next
solo-vps status
solo-vps logs
solo-vps update --plan
```

For a custom installation, pass `--config`, `--inventory`, `--playbook` (the ansible-playbook executable) and `--collections` during registration or export the corresponding Make overrides. Select a different installation with `SOLO_VPS_STATE_DIR` and use the same setting on subsequent calls. Resolve a conflict by selecting the intended source and state directory. See the [persistent layout](state-layout.md).

The CLI accepts a static YAML inventory with one host under `all.hosts`. `ansible_host` and `ansible_user` must match the configured host and managed administrator. The optional settings are `ansible_connection: ssh`, `ansible_port`, and a literal `ansible_ssh_private_key_file` path. The CLI passes an isolated copy of these settings to Ansible. With ordinary SSH host verification, the operator’s SSH configuration resolves aliases. The read-only target binding uses the alias from inventory even if SSH resolves it to another trusted host.

`status` and `logs` work offline from GitHub. Status separates the registered revision, managed installation marker and running container version. `UNKNOWN` indicates missing live evidence, `STALE` marks an observation older than five minutes, and `DRIFT` indicates conflicting versions. `logs` shows the latest completed Solo VPS report and its date. Planning requires access to GitHub. `update --plan --tag vX.Y.Z` selects an exact published release. An unreviewed transition, pending operation or proxy mismatch blocks the plan. Set `coolify.sentinel_url` in the private configuration before planning a Coolify version change. The existing Make planning command keeps its behavior.

After a successful [Stable patch check](operations/status-and-logs.md), `status --json` returns `"channel":"stable"` and exit 0. The `expected` fields retain the Reviewed pins. Solo VPS accepts the known Traefik 3.8.2 and 3.8.3 images in this case. Reviewed planning still requires the manifest pins.

`status` returns 2 if the proxy version or digest is unrecognized, a required observation is unavailable, or an operation is pending. If the plan shows `NO_OP`, run `solo-vps update --approve-plan <PLAN_ID>` with the same tag selection to confirm it. The CLI checks the current state again and writes the outcome to `logs`. In a terminal, `solo-vps update` prompts for the displayed ID. Source activation, platform changes and `solo-vps update --resume` are planned for a later build.

### Pin the SSH host key

To bind live observations and plan approval to a specific host key, obtain the server’s OpenSSH Ed25519 public host key and verify its `SHA256:` fingerprint through a trusted independent channel, such as the provider console. On the controller, set `ACTIVE_SOURCE` to the active v0.2.9 checkout, `HOST_KEY_FILE` to the public key file and `HOST_KEY_FINGERPRINT` to the independently verified fingerprint. For an existing registration, use the original source and controller inputs.

```bash
solo-vps register --source "$ACTIVE_SOURCE" --tag v0.2.9 \
  --host-public-key "$HOST_KEY_FILE" --confirm-host-key "$HOST_KEY_FINGERPRINT"
```

The pin uses the inventory address and port by default. Use `--connect-host ADDRESS` with a real IP address or DNS name when the inventory uses an SSH alias. Use `--connect-port N` to specify a different port. Pinned SSH connects directly and bypasses the controller’s user and system SSH configuration. OpenSSH can still use its default client keys, the operator’s SSH agent and the key path specified in inventory.

Run `solo-vps status` to verify the connection. Compute a fresh plan after enrolling the pin because approval now includes the key and endpoint. Registration accepts the same pin again, rejects a conflicting key or endpoint, and blocks new enrollment while a controller operation is pending. Changing an enrolled pin is planned.

## Update discovery

`make updates-check` queries public GitHub releases without installing anything. Use `UPDATE_COMPONENT=coolify` or `UPDATE_COMPONENT=solo-vps` to limit discovery. `make updates-plan` reports the source identity and reviewed Coolify target offline. Follow [upgrades](upgrades.md) to prepare an exact-tag source checkout or perform a separate platform upgrade.

## Normal lifecycle

| Command | Mutates state? | Purpose |
| --- | --- | --- |
| `make setup` | workstation/controller | Prepare prerequisites, persistent state, SSH identity, and pinned QA tooling |
| `make apply` | **yes — VPS** | Apply/resume the host baseline, verify it, and switch inventory to the managed admin |
| `make secure` | **yes — access-critical** | Activate SSH hardening after provider-recovery and fresh workstation-login proofs |
| `make platform` | **yes — VPS** | Install/verify the pinned Coolify platform |
| `make verify` | no | Run read-only local/remote verification and summarize platform state |

The intended order is:

```text
setup -> apply -> secure -> platform -> verify
```

For a first installation, use [Quick Start](quick-start.md) rather than this reference page.

## Setup and access helpers

### `make paths`

Shows the source checkout and persistent Solo VPS state paths. Useful before switching checkouts or debugging which config/inventory is active.

### `make controller-check`

Read-only check of first-run controller prerequisites.

### `make ssh-key`

Creates or reuses the default **controller** SSH key. It never substitutes for the human workstation recovery identity.

### `make init`

Initializes persistent config/inventory outside the Git checkout without overwriting existing operator state.

### `make human-admin-key-file`

Stores the human admin **public** key from an explicit `.pub` file.

### `make human-admin-key-stdin`

Stores the human admin **public** key from stdin. This is convenient when the project/controller runs on the VPS but the recovery identity belongs to your workstation.

```bash
SERVER_IP='YOUR_SERVER_IP'
BOOTSTRAP_USER='YOUR_BOOTSTRAP_USER'
cat ~/.ssh/id_ed25519.pub | ssh "${BOOTSTRAP_USER}@${SERVER_IP}" \
  'cd ~/solo-vps && make human-admin-key-stdin'
```

Do not send the private key.

### `make use-bootstrap` / `make use-admin`

Synchronize inventory to the bootstrap SSH identity or the managed admin identity. These are recovery/diagnostic helpers; the normal `make apply` path handles the handoff automatically.

## Diagnostics and verification

### `make doctor`

Runs platform-aware diagnostics and remote preflight. Use it when a lifecycle command refuses to proceed or before a risky subsystem change.

### `make preflight`

Read-only target compatibility and configuration checks.

### `make verify`

Read-only aggregate verification of the implemented baseline.

### `make audit`

Read-only security audit of implemented host controls and exposure.

### `make ops-status`

Bounded host/container status fallback.

### `make ops-logs`

Read-only recent logs for one explicitly selected container:

```bash
make ops-logs CONTAINER=<container-name> TAIL=100
```

Use Coolify or your observability UI for normal log work; this is a diagnostic fallback.

## Host subsystems

The normal install uses `make apply`, `make secure`, and `make platform`. These narrower targets are useful when you intentionally work on one subsystem:

| Apply target | Read-only verifier |
| --- | --- |
| `make firewall` | `make verify-firewall` |
| `make updates` | `make verify-updates` |
| `make docker` | `make verify-docker` |
| `make ssh-harden` | `make verify-ssh` |
| `make coolify` | `make verify-coolify` |

`make bootstrap` applies the current host bootstrap baseline but **does not activate SSH hardening** and **does not install Coolify**. It exists as a lower-level recovery/engineering surface; first-time users should prefer `make apply`.

## Backup commands

Before using these, configure off-site storage and credentials as described in [restic off-site backups](backups-restic.md).

| Command | Behavior |
| --- | --- |
| `make backup-readiness` | local/source-policy readiness; no storage contact |
| `make backup-tooling` | install pinned restic binary only |
| `make verify-backup-tooling` | verify restic tooling |
| `make backup-runtime` | install root-only runtime + timer units; does not automatically enable the timer |
| `make verify-backup-runtime` | verify runtime files/timer state |
| `make backup-repository-init` | **external write** — initialize a new empty encrypted repository |
| `make backup-repository-adopt` | read/check an existing repository before adoption |
| `make backup-status` | read-only repository/freshness summary |
| `make backup-check` | read-only integrity + freshness check |
| `make backup-now` | **external write** — create one off-site snapshot |
| `make backup` | run a configured backup and verify repository/freshness |
| `make backup-restore-test` | restore latest matching snapshot into a temporary test tree |
| `make backup-retention-plan` | read-only retention dry run |
| `make backup-retention-apply` | **destructive external write** — apply reviewed forget/prune policy |

Scheduling is opt-in:

```bash
make backup-schedule-enable
```

Weekly retention/prune also requires a separate reviewed path; do not enable destructive maintenance just because snapshots work.

## Database backup and restore

Coolify owns the PostgreSQL logical backup schedule for Coolify-managed databases. Solo VPS does not add a second dump scheduler.

Useful targets:

```bash
make database-backup-plan
make database-backup-configure
make database-backup-trigger
make database-backup-verify
```

A restore exercise is deliberately separate and destructive to the **disposable target database**:

```bash
make database-restore-inspect
make database-restore-exercise
```

Follow [PostgreSQL backups and restore exercise](database-backups.md) rather than invoking restore targets from memory.

## Recovery

### `make recover`

Prints the safety-gated lost-VPS recovery entry point. It does not mutate a host by itself.

Full-host recovery needs more than a restic snapshot: follow [Disaster recovery](disaster-recovery.md), including Coolify instance database and application database recovery inputs.

## Platform lifecycle and upgrades

### `make update`

Read-only review entry point for both the Solo VPS source contract and the Docker/Coolify lifecycle. It does **not** run `git pull` or blindly upgrade a host.

### `make source-update-plan`

Prints the reviewed-tag/new-checkout source update contract. The executable example and rollback boundary are in [Upgrade Solo VPS & Coolify](upgrades.md).

### `make platform-lifecycle-plan`

Displays the reviewed Docker/Coolify support window.

### `make coolify-upgrade-preflight`

Read-only preflight for the one supported previous → current Coolify transition.

### `make coolify-upgrade`

**Mutating, confirmation-gated** supported Coolify upgrade. Requires backup checks and exact acknowledgements.

### `make coolify-upgrade-resume`

Explicitly resumes a known interrupted supported upgrade. It never means “downgrade automatically.”

Read [Upgrade guide](upgrades.md) before either mutating upgrade target.

## External uptime

Render the provider-neutral monitor policy without creating anything:

```bash
make uptime-plan UPTIME_HEALTH_URL=https://app.example.com/healthz
```

After an actual external outage/recovery exercise, `make uptime-evidence` records a sanitized operator-attested summary outside tracked source. See [External uptime](operations/external-uptime.md).

## Optional retained logs

If you intentionally enable Grafana Cloud retained logs:

```bash
make observability-secrets-init
make observability-secrets-check
make observability-secrets-push
make verify-observability-credentials
make observability-runtime
make verify-observability-runtime
```

See [Chapter 3: retained logs](operations/observability.md) first. The core Quick Start does not require this module.

## Optional host metrics

If you intentionally enable the chapter-7 Grafana Cloud host metrics profile:

```bash
make metrics-secrets-init
make metrics-secrets-check
make metrics-secrets-push
make verify-metrics-credentials
make metrics-runtime
make verify-metrics-runtime
```

See [Chapter 7: VPS metrics](operations/metrics.md) for the complete credential, Grafana UI and alert test workflow.

## CI/CD transport

For the application GitHub Actions → Coolify path:

```bash
make plan-ci-deploy-transport
make ci-deploy-transport
make verify-ci-deploy-transport
```

These install a dedicated forwarding-only deployment identity; they are not part of `make bootstrap`. See [GitHub Actions + GHCR delivery](ci-ghcr.md).

## Documentation

### `make docs`

Creates/updates the isolated documentation environment and starts the local Material for MkDocs preview server.

### `make docs-build`

Builds the documentation with `mkdocs build --strict`. Use this before a documentation commit.

See [Documentation site](https://github.com/paracosm17/solo-vps/blob/main/docs/documentation-site.md) for manual setup and GitHub Pages publishing.

## Project validation

For normal local source validation:

```bash
make validate
```

When the pinned QA environment is installed:

```bash
make qa-check
make qa-static
```

Maintainers can discover the full validator/test catalog with:

```bash
make help-dev
make help-all
```

The complete internal target list is intentionally not duplicated here; `make help-all` is the executable source of truth and avoids documentation drift.
