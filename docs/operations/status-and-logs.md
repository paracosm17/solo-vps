# Server status and logs

These standalone commands apply to **single**. On an enrolled [Mini](../mini.md) use `bin/solo-vps mini status --profile "$profile"`. Leave single-host writers disabled.

When Coolify or Grafana is unavailable, use these read-only checks from the active Linux controller checkout. This is a fallback, not the normal daily workflow. Use [Daily operator UI](operator-ui.md) for releases, live logs and application configuration.

## Find the next action

If needed, [register the installation](../command-reference.md#register) first. Run this command from the v2.2.0 checkout on the controller.

```bash
bin/solo-vps next
```

Read the current checks and recorded history. For `AUDIT_FAILED`, rerun the verification indicated in the response. For `OPERATION_UNRESOLVED`, preserve the journal and reservation while you identify the unfinished phase. See the [operator response guide](../agents.md). On v0.2.9 use the Make commands below.

## Check a Stable patch

On the registered controller, run:

```bash
solo-vps status --json
```

A verified Stable patch has `reason_code: OK`, `channel: stable` and an empty `drift` list. The observed Coolify patch can differ from the source baseline in `coolify.expected`. Check `source.tag` to identify the registered source. Updating the launcher preserves the registration. If you [recovered management after a move](../move.md#recover-management-after-a-cold-move), select the recovered registration first. For the state directory in that guide:

```bash
export SOLO_VPS_STATE_DIR="$HOME/.local/share/solo-vps/state-recovered"
```

On the guided Ubuntu 24.04, Ubuntu 26.04 or Debian 13 (amd64) path, the check compares the protected Stable record, installation history, manifest, marker and observed Coolify image, including digest and ID. It also checks the images and health of Traefik and Sentinel. On `VERSION_DRIFT`, compare the images and marker. On `CHECKS_INCOMPLETE`, check container health. For unfinished work, inspect the [recorded phase](updates.md). Use `make audit` for the security audit.

## Find a container and read recent output

Run on the controller with its managed administrator inventory:

```bash
make ops-status
```

The summary reports the host, containers, published ports and a one-time resource snapshot. Copy the exact name of the container you want to inspect:

```bash
read -r -p 'Container name from ops-status: ' CONTAINER
make ops-logs CONTAINER="$CONTAINER" TAIL=100
```

The log check accepts `TAIL` from 1 to 1000. Always review before sharing because logs can contain sensitive application data.

## Choose the next check

- Connection, inventory or host preflight failed. Run `make doctor`.
- A managed service appears unhealthy. Run `make verify`.
- A listener or publication looks unexpected. Run `make audit`.
- The container was replaced and you need older entries. Use [retained logs in Grafana](observability.md) if they were being collected.

If a new release triggered the incident, inspect its GitHub Actions run and Coolify deployment before starting another operation.
