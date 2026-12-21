# Host diagnostic fallback: status and logs

Use these commands when Coolify or your normal observability UI is unavailable and you need a bounded, read-only host view.

## What needs attention now

In the v0.5.0 checkout on your [registered Linux controller](../command-reference.md), run `bin/solo-vps next`. Read current checks and history separately. For `AUDIT_FAILED`, repeat verification only. For `OPERATION_UNRESOLVED`, preserve the journal and reservation until the operation is reconciled. See [other responses](../agents.md). For v0.2.9 use the Make commands below.

## Check an installed Stable patch

For a [recovered panel](../move.md#recover-management-after-a-cold-move) select the new controller with `export SOLO_VPS_STATE_DIR="$HOME/.local/share/solo-vps/state-recovered"` in each session. The new local registration replaces the wizard history for this check.

Run `solo-vps status --json` on the registered controller. A verified patch returns `reason_code` of `OK`, `channel` of `stable` and an empty `drift` list. For example, `coolify.observed` can be `4.7.11` while `coolify.expected` remains `4.7.10`. The `source.tag` field identifies the registered source. Updating the launcher preserves this registration.

On a guided Ubuntu 24.04 amd64 installation the check compares the protected Stable record, install history, manifest, managed marker and running Coolify image, including its digest and ID. It checks the health and known images of Traefik and Sentinel separately. For `VERSION_DRIFT`, investigate the images and marker. For `CHECKS_INCOMPLETE`, check container health. For unfinished work, inspect the [recorded phase](updates.md) first. The `next` command also considers the previous report. This check excludes audit.

## Quick host status

**Where: VPS/controller as the managed administrator**

```bash
make ops-status
```

This reports a concise host/container summary without changing desired state. The normal daily UI remains GitHub Actions for CI and Coolify for deployments, runtime logs, secrets and terminals.

## One container's recent logs

Choose one container explicitly:

```bash
make ops-logs CONTAINER=<container> TAIL=100
```

Use a bounded tail for diagnosis. This path is **read-only** and is a **fallback**, not the normal daily application-operations interface. Always **review before sharing** output because application logs can contain sensitive data.

## If the host view is not enough

Run the broader read-only checks:

```bash
make doctor
make verify
make audit
```

Then return to the owning UI:

- GitHub Actions for CI failure details;
- Coolify for deployment/application runtime state;
- Grafana for historical observability when enabled.

## Related

- [Daily operator UI](operator-ui.md)
- [Professional observability](observability.md)
- [Command reference](../command-reference.md)
