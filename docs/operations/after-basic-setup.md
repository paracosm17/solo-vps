# After the first installation

Once you can sign in to Coolify over HTTPS, you can add a prebuilt service or [deploy from GitHub](first-app.md). Before storing real data, identify what would disappear with the server. Start with that row in the table.

## Choose by risk

| Situation | Action | How to verify |
| --- | --- | --- |
| You need to ship a change | [Follow the deployment](operator-ui.md) | Check the deployed version, response and live logs |
| Reports arrive after containers have been replaced | [3. Retain logs](observability.md) | Search for the same request marker after a deployment |
| PostgreSQL holds user data | [4. Rehearse a restore](postgresql-backups.md) | Compare test records in a separate, empty database |
| An outage could go unnoticed | [5. Monitor a public health endpoint](external-uptime.md) | Receive DOWN and UP for a disposable endpoint |
| A failed disk would destroy the only copy | [6. Store backups off-site](offsite-backups.md) | Retrieve a database dump, a panel export and a restic snapshot without the original VPS |
| Disk space or memory runs low | [7. Collect VPS metrics](metrics.md) | Check CPU, memory and disk charts and test the disk alert through to recovery |

The numbers identify tutorials. The tasks are optional and independent of the initial installation. If an incident is already in progress, use [the incident checklist](incidents-and-maintenance.md) first.

## How much data could you lose?

A backup restored today may contain last week’s data. Count hours from when the data was captured. Use the newest **consistent** set of database records, uploads and panel state you actually restored in isolation. For example, if a database dump is two hours old but the corresponding uploads are twelve hours old, a two-hour recovery target has yet to be proven.

<div data-solo-planner="recovery"></div>

This worksheet only uses your answers in this tab. It cannot inspect the VPS or authorize a move. With or without JavaScript, compare the tested age with your limit and check the following.

1. **Access.** From a separate workstation, open the private [B2](offsite-backups.md) or [R2](../backup-storage-cloudflare-r2.md) storage. Confirm that the endpoint, paths and decryption keys are available without the original host.
2. **Content.** Restore to an isolated directory and test database. Open a record with an attachment and compare its contents. Add any missing application volumes to the [move inventory](../move.md).
3. **Alerts.** Use a test service and record when the external monitor reports both failure and recovery. Leave the live application running.

## Where should history live?

Grafana Alloy uses some host resources and upload bandwidth. With Grafana Cloud, check the retention period and confirm you can find older records from another machine. Keep a separate uptime monitor so you still get notified when the entire VPS goes down.

Running history storage on the same VPS is outside the supported setup. At 200 MiB a day, 14 days of logs already take 2,800 MiB before indexing and temporary files. Losing the disk also removes that history. If comparing costs, include [Loki retention](https://grafana.com/docs/loki/latest/operations/storage/retention/) and [Prometheus disk limits](https://prometheus.io/docs/prometheus/latest/storage/).
