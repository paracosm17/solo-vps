# Command reference

**[One Coolify panel, separate ingress and multiple application servers](regional.md)** · Call `solo_cluster` for CPU, RAM and disk readings. Give `solo_plan` a region or node. The profile checks the destination, Docker network and declared backup region. A private SSH link reaches servers behind NAT. A single VPS remains the default.

On a trusted controller with full source, run `bin/solo-vps mcp start --goal setup`. Choose the connections needed for this task in the [Solo MCP guide](mcp.md). After setup, call `solo_start` with `goal=poll` for a polling bot, then `solo_status`. For links behind NAT choose `goal=nat-link`. Keep credentials out of chat. Show the plan to the owner before a change. On a lost response use `solo_operation`. · [Private NAT link](nat-link.md)

Start with [`solo-vps agent`](orientation.md) to see the client version and operator guides. `--here` checks local guides. `--result -` accepts one supported JSON response on standard input. None of these modes opens SSH.

Use [`diagnose --brief --result -`](receipts.md) to interpret one supported response from standard input. Omitting `--result -` uses the registered controller and can contact a server.

[Compare placements](advisor.md) from a full checkout. `advisor demo` uses examples. `advisor prepare` and `advisor compare` read local files. `advisor sample` reads counters on one Linux host. Only `nodes status --advisor-round` contacts Coolify.

[Delegate a security update](delegation.md) with `autopilot maintenance` in the full checkout. An administrator prepares a request, imports an offline signature or revokes it. The agent can invoke only `status` and `run`.

In a full checkout, `rebuild inspect` checks a local encrypted generation. [Rebuild a host](rebuild.md) documents the live SSH plans for capture, return to the source, isolation and private restoration.

`maintenance` in the full checkout accepts `status`, `plan`, `apply`, `resume` and `cancel`. See [one component at a time](maintenance.md) for the separate admin and root workflows, package restrictions and decisions after an interruption.

From a verified full checkout on the controller, `bin/solo-vps migrate status --state "$m"` reads both [portable services](portable.md) over SSH. Keep public routing paused until private verification succeeds.

On the trusted provisioning controller, [worker operations](workers.md) use the dedicated host profile. `bin/solo-vps worker status --state "$w"` probes that host over SSH. Check the separate panel record with `nodes status`.

From the **full v2.4.0 source** on Linux, try `bin/solo-vps nodes demo` for the [server inventory](nodes.md). `nodes list` describes the owner's declaration. `nodes status` contacts Coolify through local Docker. A trusted operator keeps the token, Docker access and approval. `FULL_SOURCE` means the installed launcher lacks this experiment.

For externally operated ingress, [inspect the supplied owner snapshot](existing.md) first. Keep both controller registrations.

These standalone commands apply to **single**. On an enrolled [Mini](mini.md) use `bin/solo-vps mini status --profile "$profile"`. Leave single-host writers disabled.

For a new VPS, follow the [quick start](quick-start.md). For an existing installation, open the project on the Linux controller as the user who configured the server. Run `make paths` to see which files are active. Use `make help` for setup commands or `make help-ops` for maintenance.

Use **[Mini](mini.md)** for one application VPS and a separate HTTPS ingress on Ubuntu 24.04, Ubuntu 26.04 or Debian 13 (amd64). A trusted executor can run an approved plan. The default installation remains single.

```bash
bin/solo-vps inspect --json
bin/solo-vps autopilot --profile "$HOME/.config/solo-vps/mini.json"
```

From the full checkout, `sudo bin/solo-vps charts local` tests the panel’s built-in charts. For an independent node use [`charts init`, `plan`, `apply`, `status`, `check` and `restore`](charts.md#sensor). Each `apply` requires its own plan and an exclusive window.

<a id="workflows-in-v200"></a>

<a id="workflows-in-v210"></a>
<a id="workflows-in-v211"></a>
<a id="workflows-in-v220"></a>
<a id="workflows-in-v230"></a>

## Workflows in v2.4.0

Run these commands from the reviewed v2.4.0 checkout.

| Task | First command | Result |
| --- | --- | --- |
| [Server status](operations/status-and-logs.md) | `bin/solo-vps next` | One recommendation based on the host and last report. Requires registration. |
| [Off-site backups](backups-restic.md) | `bin/solo-vps backup` | Interactive preview. Only `--run` with terminal confirmation can change the target. |
| [Move](move.md) | `bin/solo-vps move --plan` | Repairs or an ordered private rehearsal. |
| [Diagnosis](agents.md) | `bin/solo-vps diagnose` | Evidence and next step. Use `--brief` for a compact agent decision. |
| [Upstream changes](operations/updates.md) | `bin/solo-vps versions --watch` | One advisory poll, independent of the host. |
| [Staging](operations/updates.md) | `bin/solo-vps update --progress --tag "$TAG"` | Inspect a candidate after interruption. |

### Refresh the launcher {#refresh-launcher}

From a full verified v2.4.0 checkout, `bin/solo-vps install --fetch` resolves the latest published stable release and downloads it into temporary storage. To restrict the release, add `--tag "$CLI_TAG"` and optionally `--commit "$COMMIT"`. Omit `--fetch` to install directly from the verified checkout at that tag. A release without the compatible CLI files stops before switching the launcher. Check `~/.local/bin/solo-vps --help` after installation. Registration and server versions remain separate.

<a id="github-owner"></a>

### GitHub ownership change

The official repository is [smisla-net/solo-vps](https://github.com/smisla-net/solo-vps), ID `1385408074`. New downloads from this branch require the `smisla-net` organization with ID `375163361`. Existing registrations and guides can retain the original name. Preserve them and the installed checkouts’ `origin` URLs. Finish pending operations with their original code.

A v2.1.0 client may reject the new address. To switch to the published v2.4.0 client, set `COMMIT` to the full 40-character commit SHA from trusted release evidence. An annotated tag has its own SHA. On a Linux controller with Git, Python and PyYAML, run the block in a private directory outside Git. The new path must be unused. Stop on error.

```bash
(
  set -eu
  umask 077
  test ! -e solo-vps-2.4.0 && test ! -L solo-vps-2.4.0 || exit 1
  git -c http.followRedirects=false clone --branch v2.4.0 --depth 1 \
    "https://github.com/smisla-net/solo-vps.git" solo-vps-2.4.0
  cd solo-vps-2.4.0
  head=$(git rev-parse HEAD)
  test "$head" = "${COMMIT:?}"
  dirty=$(git status --porcelain --untracked-files=all)
  test -z "$dirty"
  bin/solo-vps install --tag v2.4.0 --commit "$COMMIT"
)
```

Check `release` in the output of `~/.local/bin/solo-vps agent`. On a registered client `~/.local/bin/solo-vps versions --offline --json` should return `LOCAL_ONLY` with the original registered version.

**Rollback order.** If the registration changed, first use the full v2.4.0 checkout to select the preserved v2.1.0 sibling with its original `origin` URL. Approve a separate plan and check `maintenance status solo`, `status --json`, `next --json` and `diagnose --brief`. The v2.1.0 launcher rejects the new `origin` even offline. After the move use v2.4.0 for online release discovery and downloads.

To restore the v2.1.0 launcher, run `bin/solo-vps install --fetch --tag v2.1.0 --commit "${PREVIOUS:?}"` from the saved v2.4.0 checkout with the verified previous SHA.

If your previous release is **v2.1.1**, retain its checkout and full SHA before starting. To roll back, [select that directory](maintenance.md#select-source), check the registration and restore the launcher with `bin/solo-vps install --fetch --tag v2.1.1 --commit "${PREVIOUS:?}"` from the full v2.4.0 checkout. Check `versions --offline`. Host changes persist across a client rollback.

Keep existing `origin` URLs and registrations intact. [Selecting a registered source](maintenance.md#select-source) requires a separate plan from the full v2.4.0 checkout in either direction. For [observation](existing.md) retain the old profile and verify reader selection separately. A launcher update leaves the host, backups and agent privileges unchanged.

## Operator CLI

In a v2.4.0 checkout, add `--issue` to `setup`, `move`, `next`, `status`, `logs`, `versions` or `update --plan` for a [local Markdown draft](agents.md). This selects read-only mode and keeps the query's network requirements and exit code. Choose one output format. Combining it with `--json`, inventory creation or update approval is rejected.

For a new VPS, [guided installation](setup.md) runs from the full v2.4.0 source on the server. `bin/solo-vps setup` is interactive. `setup --check` and `setup --json` only inspect the local prerequisites and handoff state. They never dispatch a change. `install` only installs a launcher.

For an existing server, start with `bin/solo-vps next` on the registered Linux controller. Get one recommendation from current status and the last report without changing the server or contacting GitHub. Use `status` and `logs` for details. At exit 2 stop and review the reason with the owner.

See [read-only JSON for agents](agents.md) for machine-readable queries.

Use [`bin/solo-vps versions`](operations/updates.md) to compare a registered installation with published Solo VPS and Coolify releases. Use `versions --from-tag v0.2.7` to inspect published transitions without a host, or `versions --offline` to inspect the local registration without network access. Append `--json` to any of these queries. This command never approves or runs a change.

Before changing servers, run [`bin/solo-vps move --init`](move.md) once on the workstation to create a private inventory. Read it with `bin/solo-vps move` or `bin/solo-vps move --json`. Both reports work offline without registration. Use `--inventory FILE` for a different inventory and `--kit FILE` when reading a specific recovery kit.

### Register an existing installation {#register}

Use the existing Linux controller with a working configuration and Ansible inventory. As the installation owner, open a clean checkout of **the release managing this VPS**. Registration checks the repository, tag and commit against the published release on GitHub. A ZIP extraction without Git metadata cannot be registered.

This example assumes a verified v2.4.0 installation from the official repository. Check that `make paths` shows the intended configuration. If already registered, skip to `next`.

```bash
bin/solo-vps register --source "$PWD" --tag v2.4.0
```

After `Registered installation`, ask for one recommendation.

```bash
bin/solo-vps next
```

On exit 2, investigate the reason before proceeding. Use `bin/solo-vps status` for the live checks or `bin/solo-vps logs` for history. The launcher can be newer than the registered release. For example, if you installed a separate v2.4.0 launcher for a server managed by v0.2.9, use the **v0.2.9 source path and tag** when calling the installed `solo-vps register`.

For a custom installation, pass `--config`, `--inventory`, `--playbook` (the ansible-playbook executable) and `--collections` during registration or export the corresponding Make overrides. Select a different installation with `SOLO_VPS_STATE_DIR` and use the same setting on subsequent calls. Resolve a conflict by selecting the intended source and state directory. See the [persistent layout](state-layout.md).

The CLI accepts a static YAML inventory with one host under `all.hosts`. `ansible_host` and `ansible_user` must match the configured host and managed administrator. The optional settings are `ansible_connection: ssh`, `ansible_port`, and a literal `ansible_ssh_private_key_file` path. The CLI passes an isolated copy of these settings to Ansible. With ordinary SSH host verification, the operator’s SSH configuration resolves aliases. The read-only target binding uses the alias from inventory even if SSH resolves it to another trusted host.

`status` and `logs` work offline from GitHub. Status separates the registered revision, managed installation marker and running container version. `UNKNOWN` indicates missing live evidence, `STALE` marks an observation older than five minutes, and `DRIFT` indicates conflicting versions. `logs` shows the latest completed Solo VPS report and its date. Planning requires access to GitHub. `update --plan --tag vX.Y.Z` selects an exact published release. An unreviewed transition, pending operation or proxy mismatch blocks the plan. Set `coolify.sentinel_url` in the private configuration before planning a Coolify version change. The existing Make planning command keeps its behavior.

After a successful [Stable patch check](operations/status-and-logs.md), `status --json` returns `"channel":"stable"` and exit 0. The `expected` fields retain the Reviewed pins. Solo VPS accepts the known Traefik 3.8.2 and 3.8.3 images in this case. Reviewed planning still requires the manifest pins.

`status` returns 2 if the proxy version or digest is unrecognized, a required observation is unavailable, or an operation is pending. If the plan shows `NO_OP`, run `solo-vps update --approve-plan <PLAN_ID>` with the same tag selection to confirm it. The CLI checks the current state again and writes the outcome to `logs`. In a terminal, `solo-vps update` prompts for the displayed ID. The Reviewed channel does not activate source, apply platform changes or support `solo-vps update --resume`.

### Pin the SSH host key

To bind live observations and plan approval to a specific host key, obtain the server’s OpenSSH Ed25519 public host key and verify its `SHA256:` fingerprint through a trusted independent channel, such as the provider console. On the controller, set `ACTIVE_SOURCE` to the active v2.4.0 checkout, `HOST_KEY_FILE` to the public key file and `HOST_KEY_FINGERPRINT` to the independently verified fingerprint. For an existing registration, use the original source and controller inputs.

```bash
bin/solo-vps register --source "$ACTIVE_SOURCE" --tag v2.4.0 \
  --host-public-key "$HOST_KEY_FILE" --confirm-host-key "$HOST_KEY_FINGERPRINT"
```

The pin uses the inventory address and port by default. Use `--connect-host ADDRESS` with a real IP address or DNS name when the inventory uses an SSH alias. Use `--connect-port N` to specify a different port. Pinned SSH connects directly and bypasses the controller’s user and system SSH configuration. OpenSSH can still use its default client keys, the operator’s SSH agent and the key path specified in inventory.

Run `bin/solo-vps status` to verify the connection. Compute a fresh plan after enrolling the pin because approval now includes the key and endpoint. Registration accepts the same pin again, rejects a conflicting key or endpoint, and blocks new enrollment while a controller operation is pending. Changing an enrolled pin is planned.

## Update discovery

`make updates-check` queries public GitHub releases without installing anything. Use `UPDATE_COMPONENT=coolify` or `UPDATE_COMPONENT=solo-vps` to limit discovery. `make updates-plan` reports the source identity and reviewed Coolify target offline. Follow [upgrades](upgrades.md) to prepare an exact-tag source checkout or perform a separate platform upgrade.

### Experimental Stable channel

Apply a patch only on a disposable test server.

In v2.4.0, run `sudo bin/solo-vps update --channel stable --plan` on the guided [amd64](setup.md#systems-22) VPS. Add `--json` for a read-only report. Applying requires confirmation. For a pending plan, replace `--plan` with `--resume PLAN_ID` to continue or `--cancel-plan PLAN_ID` to abandon an untouched plan before switching. [Check the phase and recovery requirements](operations/updates.md) first.

**Upgrading the launcher from 0.x or 1.0.x.** Run the installer from the full verified v2.4.0 checkout on the controller. An older launcher can fetch a partial bundle. If status, inspect, fleet, Mini, Autopilot or Stable returns `INCOMPLETE_CONTROLLER`, use the same tag and commit below. The installer preserves the previous directory and switches to a complete v4 layout. Keep the original wizard checkout.

The installed launcher needs v4 for `fleet`. Use a verified full checkout for `custody collect` and live `reader` operations (`FULL_SOURCE`). Finish any pending Stable operation with the exact original code. For rollback, run the new installer with the previous verified tag and commit.

```bash
bin/solo-vps install --fetch --tag v2.4.0 --commit "$COMMIT"
~/.local/bin/solo-vps fleet demo
~/.local/bin/solo-vps custody check --help
```

### Management after a move

After a cold move, use [`recover-management`](move.md#recover-management-after-a-cold-move) from a full root checkout. Begin with `--plan --json`. Use `--approve-plan PLAN_ID` only after review. Rollback accepts its own `--rollback ROLLBACK_ID`. The installed launcher does not include this recovery tool.

## Normal lifecycle

Follow [Quick Start](quick-start.md) for the exact account and directory at each step. Stop at the first failure. This table is a checklist, not a script.

| Command | Where it makes changes | Result |
| --- | --- | --- |
| `make setup` | Controller | Prepares tools, local state and the controller key |
| `make apply` | VPS and controller | Applies or resumes host setup, verifies it and selects the administrator in the inventory |
| `make secure` | VPS, affects access | Restricts SSH after a new administrator login and a recovery console check |
| `make platform` | VPS | Installs and verifies the selected Coolify release |
| `make verify` | Read only | Checks the host and summarizes platform state |

## Setup and access helpers

| Command | When to use it |
| --- | --- |
| `make paths` | Identify the active source, config, inventory and state directories |
| `make controller-check` | Check local prerequisites before setup |
| `make ssh-key` | Create or reuse the controller key. Keep your own workstation key separate |
| `make init` | Create missing configuration and inventory outside Git, keeping existing files |
| `make human-admin-key-file` | Import your **public** administrator key from a specified `.pub` file |
| `make human-admin-key-stdin` | Read the same public key from standard input |
| `make use-bootstrap` / `make use-admin` | Select the initial account or the managed administrator for diagnostics. Normal setup handles this switch |

When the controller is on the VPS, use the [administrator key instructions](admin-access.md). Keep the private key on your workstation.

## Diagnostics and verification

Run these checks from the active controller.

| Question | Read-only command |
| --- | --- |
| Why did setup stop? | `make doctor` runs local diagnostics and remote preflight |
| Is the target compatible? | `make preflight` checks the system and configuration |
| Does the installation pass? | `make verify` runs the combined checks |
| Which security controls are active? | `make audit` inspects access and exposure |
| Which containers are running? | `make ops-status` shows names and resource use |

To inspect recent logs, copy a container name from `make ops-status`. In Bash on the controller, run the following and paste that name when prompted. `TAIL` accepts 1–1000 lines. Review sensitive output privately.

```bash
read -r -p 'Container name: ' CONTAINER
make ops-logs CONTAINER="$CONTAINER" TAIL=100
```

## Host subsystems

For a single component, start with the right-hand column. The left column can change the server. Read the relevant guide before using it.

| Change | Verify |
| --- | --- |
| [`make firewall`](firewall.md) | `make verify-firewall` |
| [`make updates`](automatic-updates.md) | `make verify-updates` |
| [`make docker`](docker-host.md) | `make verify-docker` |
| [`make ssh-harden`](ssh-hardening.md) | `make verify-ssh` |
| [`make coolify`](coolify-installation.md) | `make verify-coolify` |

`make bootstrap` configures the base host only. SSH hardening and Coolify installation are separate. Use `make apply` for a first installation.

## Backup commands

Configure storage and credentials in the [restic guide](backups-restic.md) first. A snapshot covers the selected files. Databases require separate dumps.

| Command | Effect |
| --- | --- |
| `make backup-readiness` | Checks local policy without connecting to storage |
| `make backup-tooling` / `make verify-backup-tooling` | Installs or checks the pinned restic binary |
| `make backup-runtime` / `make verify-backup-runtime` | Installs or checks root-only files and timer units. Scheduling stays off |
| `make backup-repository-init` | **Writes to storage.** Initializes a new encrypted repository |
| `make backup-repository-adopt` | Checks an existing repository before use |
| `make backup-status` / `make backup-check` | Shows snapshot age or checks integrity and freshness |
| `make backup-now` / `make backup` | Creates a snapshot. The second command also verifies the result |
| `make backup-restore-test` | Restores the latest matching snapshot into a temporary directory |
| `make backup-schedule-enable` | Enables the daily timer after a successful check |
| `make backup-retention-plan` | Previews which snapshots would be removed |
| `make backup-retention-apply` | **Deletes remote data.** Requires explicit confirmation of the reviewed policy |

## Database backup and restore

[Coolify manages the schedule](database-backups.md). Supply the database and storage identifiers from that guide. Each operation has a distinct purpose.

- `make database-backup-plan` previews the desired schedule offline. `make database-backup-adopt` records a matching existing schedule locally.
- `make database-backup-configure` changes the managed schedule. `make database-backup-trigger` starts a new backup. `make database-backup-verify` checks the last run.
- `make database-restore-inspect` examines a downloaded archive. **`make database-restore-exercise` writes to a disposable empty database.** Never select the live database.

## Recovery

`make recover` prints instructions only. [Recovery on a replacement VPS](disaster-recovery.md) requires the files, the Coolify instance database, each application database and their keys.

## Platform lifecycle and upgrades

[Check the supported transition](upgrades.md) before applying a change.

| Command | Effect |
| --- | --- |
| `make update` | Shows the source and platform plan without updating the host |
| `make source-update-plan` | Explains how to prepare a separate checkout at a reviewed tag |
| `make platform-lifecycle-plan` | Lists supported Docker and Coolify versions |
| `make coolify-upgrade-preflight` | Checks compatibility without applying an upgrade |
| `make coolify-upgrade` | Updates Coolify after backup checks and explicit approval |
| `make coolify-upgrade-resume` | Continues a known interrupted upgrade forward |

## Monitoring

- [Uptime](operations/external-uptime.md). `make uptime-plan UPTIME_HEALTH_URL=https://app.example.com/healthz` previews the monitor. `make uptime-evidence` records your test result after an outage and recovery exercise.
- [Log history](operations/observability.md). Prepare credentials with `make observability-secrets-init`, check them with `make observability-secrets-check` and transfer them with `make observability-secrets-push`. Run `make verify-observability-credentials` before `make observability-runtime`. Then run `make verify-observability-runtime`.
- [Host metrics](operations/metrics.md). Follow the same stages with `make metrics-secrets-init`, `make metrics-secrets-check`, `make metrics-secrets-push`, `make verify-metrics-credentials`, `make metrics-runtime` and `make verify-metrics-runtime`. Test the alert separately.

## CI/CD transport

[Connect GitHub Actions to Coolify](ci-ghcr.md) with a dedicated SSH account that can only forward traffic. `make plan-ci-deploy-transport` previews the policy. `make ci-deploy-transport` installs it after confirmation. Check the result with `make verify-ci-deploy-transport`.

## Documentation

On your workstation with Node.js 24, npm and Python, `make docs` starts a local preview. `make docs-build` builds COSS UI and runs `mkdocs build --strict` for all three languages. See [site development](https://github.com/smisla-net/solo-vps/blob/main/docs/documentation-site.md).

## Project validation

`make validate` runs local checks. With the pinned QA environment, use `make qa-check` and `make qa-static`. Find available checks with `make help-dev` or list all targets with `make help-all`.
