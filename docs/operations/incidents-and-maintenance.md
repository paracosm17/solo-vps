# Handle application incidents and planned maintenance

Start with the last known working state. Record the time, the affected application or host, the most recent deployment or configuration change, and the first error. Check the public application health URL from outside the VPS and look for an in-progress operation before attempting a fix.

## Choose the place to investigate

| What you see | Where to start |
| --- | --- |
| A pull request check is red | In GitHub, open the failed PR check and read its first failed step. Fix the branch and wait for green checks before merging. |
| A `main` run fails during tests, migration preflight, publishing, or digest verification | In GitHub Actions, identify the failed job. Check that the previous version still responds publicly. The candidate has not reached **Deploy immutable image to Coolify**. |
| **Deploy immutable image to Coolify** failed | Check the helper result and Coolify **Deployments** before making another deployment. |
| Health checks fail with no new release | Check the public URL, Coolify application **Logs**, and available external history. If SSH is also unreachable, use the provider console. |
| Coolify is unavailable while SSH is working | Use [host status and container logs](status-and-logs.md), then check the managed platform. |

## A deployment failed or stopped responding

In GitHub Actions, open the failed deployment job. In Coolify, open **Application → Deployments** for the same release.

- `DEPLOY_FAILED_ROLLBACK_OK`: the helper restored the prior immutable image and verified it healthy. Confirm the previous release at the public application URL and check `/healthz`. CI stays red for the failed candidate.
- `DEPLOY_FAILED_ROLLBACK_FAILED`: preserve the deployment error and check the running application and exact image. When Coolify shows that the previous operation has finished, follow the [failed-deployment recovery reference](deployment-rollback.md) using the known-good digest printed by CI.
- Timeout or unknown result: wait for an authoritative final state in Coolify. The original deployment may still be running. Keep additional deployments paused while its outcome is unknown.

Image rollback restores the container image. Check database migrations, data changes and side effects through their own recovery plans. Fix the failed candidate in a new PR once the working service is confirmed.

## The application is down without a new release

1. Open the public `/healthz` URL. If configured, compare it with UptimeRobot’s current status.
2. In Coolify, inspect the application status, recent **Deployments** and **Logs**. If it is stopped and there is no active deployment, select **Start** and check `/healthz` again.
3. If the failure began after editing **Environment Variables**, restore the previous value, using your secret store for sensitive values. Select **Save** and redeploy after any active deployment completes. Wait for **Running (healthy)** and check the affected application behavior.
4. In Grafana, use **Drilldown → Logs** for the incident window and **Drilldown → Metrics** for CPU, memory and free disk on `/`.

When those checks point to the host, run from the controller:

```bash
make ops-status
make verify
make audit
```

In audit output, `UNAVAILABLE` marks an evidence boundary. Use `make verify-coolify` for Coolify runtime and `make backup-status` for a configured off-site repository. Workstation-only SOPS tooling can appear unconfigured on the VPS. If SSH is unavailable, open the provider console and investigate the host state before changing access rules.

## Restart a collector or check backup status

If the application still responds and only Grafana data stopped, diagnose the corresponding collector on the VPS in `~/solo-vps`.

For retained logs:

```bash
sudo systemctl restart solo-vps-alloy.service
make verify-observability-runtime
```

Make a fresh application request and find the new record in Grafana.

For metrics:

```bash
sudo systemctl restart solo-vps-metrics.service
make verify-metrics-runtime
```

Wait for a fresh sample and use **Refresh** in Metrics Drilldown.

For off-site backups, start with `make backup-status`. When a new snapshot is needed, `make backup` writes to the configured repository and checks it. Use [Off-site backups](offsite-backups.md) for repository and restore checks.

## Replace the CI deployment token

If you used the 30-day token in [chapter 2](first-app.md), rotate it before expiry.

1. In Coolify, open **Keys & Tokens → API Tokens**. Create a replacement with `read`, `write` and `deploy` permissions. Leave `root` and `read:sensitive` off. Save the new value in your password manager.
2. In GitHub, open **Settings → Environments → production → Environment secrets** and update `COOLIFY_API_TOKEN`.
3. Verify the next ordinary release, then revoke the previous token. If a token was exposed, revoke it immediately and update the GitHub secret with a new token.

## Prepare for a planned reboot

Ubuntu security updates run through `unattended-upgrades`. Keep Coolify’s own **Automatic security updates** switch off under this policy. If Ubuntu requests a reboot, choose a window when the provider console is available and you can verify the host afterward.

On the VPS, inspect whether UFW can restart on boot:

```bash
systemctl show ufw.service -p LoadState -p UnitFileState -p ActiveState
```

Expect `loaded`, `enabled` and `active`. If UFW is masked, keep a working SSH session and the provider console open. Check the saved IPv4/IPv6 rules and TCP `22` before restoring activation. Repeat the fresh-login check after repair and after reboot.

For a held package, inspect the dependency plan and available space first. For example, this simulates upgrading `linux-firmware`:

```bash
sudo apt-get -s --no-remove install --only-upgrade linux-firmware
```

Review planned additions and service restarts. If a previous package transaction failed, use `sudo dpkg --audit` to check its state.

### Before reboot

1. Confirm that GitHub and Coolify have no active deployment.
2. Check `/healthz` from outside the VPS.
3. From the controller, run `make verify` and `make audit`. If off-site backup is configured, check `make backup-status` and confirm the latest required PostgreSQL backup completed.
4. During the window, run `sudo reboot` on the VPS. Your SSH session will disconnect.

### After reboot

1. Reconnect as the configured administrator and run `make verify` and `make audit` in the active checkout.
2. For the optional collectors you enabled, use `make verify-observability-runtime` and `make verify-metrics-runtime` and confirm fresh data in Grafana.
3. If off-site backup is configured, run `make backup-status` and check its timer with `systemctl list-timers solo-vps-backup.timer --no-pager`.
4. Recheck the external health URL and ensure the uptime monitor is **Up**. Resume the monitor if you paused it.

!!! note "Rehearse on a disposable VPS"
    Use this checklist on production when a reboot is needed. Use a disposable VPS for a maintenance rehearsal.

## Check component versions before upgrading

From the controller, `make update` shows the available lifecycle actions. Use [Update Solo VPS, Coolify and Traefik](updates.md) to choose the registered channel and [the upgrade guide](../upgrades.md) for component prerequisites. If the VPS must be rebuilt, follow [lost-VPS recovery](../disaster-recovery.md).
