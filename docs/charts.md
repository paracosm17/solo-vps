# CPU and RAM in Coolify

On a new Solo VPS v2.4.1 host, open **Servers → your server → Metrics**. After setting up HTTPS, give Sentinel a few minutes to collect the first samples. It stores a sample every 10 seconds and keeps 7 days of history by default. For a server without Docker, add a separate [chart card](#sensor) to the Coolify dashboard.

After 39 hours on the [public test VPS](https://github.com/smisla-net/solo-vps/blob/v2.4.1/reviews/v2.2-provider.md), the 923 older pairs were about a minute apart and the 8,729 recent pairs about 10 seconds apart. Exports preserve the actual points. To investigate short CPU or memory peaks, save recent data before the interval increases.

| What to check | Where to look |
| --- | --- |
| Panel host | Built-in Sentinel charts and `charts local` |
| Independent server | Starred service on the dashboard → **Links** or **Logs** |
| Off-site copy | [Restic and S3](#backup), then a [test restore](#restore) |

<a id="local"></a>

## Check the panel host

Solo VPS enables history on first installation only while the panel has no owner and the settings match the defaults. Complete [panel setup](setup.md), verify access to the provider console and sign in to Coolify. The `charts` commands require the reviewed full source, system Python 3.12+ and PyYAML. The compact client returns `FULL_SOURCE`. Run privileged commands on the VPS from a checkout writable only by root.

```bash
sudo bin/solo-vps charts local
```

`LOCAL_CHARTS` means new samples appeared between two reads 25 seconds apart. The CLI compared recent Coolify pairs with a separate SQLite export. `HISTORY_DISABLED` means history is off. For `CHECK_CUSTOM_SETTINGS` review the interval and retention. For `WAIT_FOR_SAMPLES` check clocks, TLS, the latest report and Sentinel's path to the panel. Keep access controls in place. If reports reach a sign-in page, provide a trusted internal route to the correct HTTPS name first.

**Existing host.** Updating the CLI preserves the owner's choice. Verify a panel backup, current delivery and schedules first. To enable history, use the server's Sentinel settings in Coolify during a separate change window. Saving may restart Sentinel. Wait for new points and repeat the check. For an older backup profile also enable the archives below.

<a id="sensor"></a>

## A server without Docker

Experimental profile. The panel host must have completed [guided setup](setup.md) and `verify`. Use local Coolify 4.7.10 or verified Stable 4.7.13 with one owner and one local destination in team 0. Install one sensor on an independent machine without Docker, Solo VPS, Mini or a worker registration. Both machines use Ubuntu 26.04, Ubuntu 24.04 or Debian 13 on amd64 with systemd. The sensor needs outbound HTTPS, DNS and accurate time. The panel receives no SSH access to this machine.

**Before approval.** A new project and service change the panel inventory. Check your backups, wait for an empty queue and reserve both machines. The extra service falls outside [`rebuild capture`](rebuild.md). If an external observer is in use, arrange a separate review of the new inventory. Never accept drift automatically. Reserve an unused DNS name resolving only to the panel host's registered address. Check certificate issuance, conflicts and port 443. Keep any existing Access policy for the panel. Use a separate hostname for the charts. This profile requires direct HTTPS without an intermediate sign-in page.

### 1. Prepare a pair on the owner's workstation

From the reviewed v2.4.1 checkout on Linux, replace `edge` with the node alias and `charts.example.org` with your domain. Use a new directory outside Git for each pair.

```bash
umask 077
PAIR="$HOME/edge-monitor/solo-charts"
mkdir -m 700 -- "$HOME/edge-monitor" &&
mkdir -m 700 -- "$PAIR" &&
bin/solo-vps charts init --state "$PAIR" --node edge --site charts.example.org
```

After `PAIR_CREATED`, keep an encrypted owner copy of the whole directory. Over a verified channel send **only** `viewer.json` to the Coolify host and **only** `sensor.json` to the independent host. Place each file in a new `/root/solo-charts` on its host. Use root ownership, `0700` for the directory and `0600` for the file. Keep `reader-password` on the owner's workstation for browser access. Never put any of the three files in a chat, Git or logs.

### 2. Install one role at a time

First set `ROLE=viewer` on the panel host. Review `CREATE_VIEWER`. It creates project `solo-charts-edge` and one Coolify service named `edge (CPU RAM)`, assigns the domain and stars the owner's card. It publishes a protected HTTPS endpoint. The container receives no Docker socket, SSH key or cloud credentials. After `VIEWER_READY` repeat the steps on the other machine with `ROLE=sensor`. Expect `INSTALL_SENSOR` and then `SENSOR_READY`.

```bash
sudo bin/solo-vps charts plan --state /root/solo-charts --role "${ROLE:?}"
```

Verify the host and action. Only the owner with an exclusive change window should supply the full `plan_id` from that plan. Each role has its own plan. Stop at `NO_OP`.

```bash
read -r PLAN
sudo bin/solo-vps charts apply --state /root/solo-charts --role "${ROLE:?}" \
  --exclusive --approve-plan "${PLAN:?}"
```

### 3. Check the whole path

Run `status` on each machine with its own role. Wait for `SENDING` on the sensor and `RECEIVING` on the panel. The first response confirms delivery of a new point from the current process. Repeat `plan` and expect `NO_OP`.

```bash
sudo bin/solo-vps charts status --state /root/solo-charts --role "${ROLE:?}"
```

Run this check on the owner's workstation. `CHARTS_VERIFIED` confirms TLS, denial without a password, matching page assets and advancing data over 40 seconds. `offsite=UNCHECKED` means you still need a separate backup check.

```bash
bin/solo-vps charts check --state "${PAIR:?}"
```

Open **Dashboard → edge (CPU RAM) → Links**. Enter `owner` and the password from `reader-password` only on the verified HTTPS origin. Select an hour, a day or a week. With auto-refresh on, the visible page requests updates every 30 seconds. **Logs** prints a one-hour trend once a minute. Each of its 20 positions shows peak CPU and the last RAM sample over three minutes. Coolify permissions control access to Logs.

The sensor samples `/proc` every 10 seconds. CPU excludes idle and I/O wait. RAM uses `1 − MemAvailable / MemTotal`. Gaps stay visible. After an interruption the sensor delivers recent data first and backfills available history from the last 7 days. Requests use HTTPS and a separate HMAC-SHA256 signature. The sensor needs no inbound ports.

<a id="backup"></a>

## Back up to Yandex or another S3 service

On a new installation the managed Restic profile automatically includes charts when you configure backups. The panel host supplies the data. The local export is a separate SQLite file containing only `cpu_usage` and `memory_usage`. Each registered viewer contributes a separate `<node>.json` covering the last 7 days. Samples still queued at the sensor will miss that snapshot. Plan [separate recovery checks](operations/offsite-backups.md) for projects, databases, user files and keys.

Create a private bucket and provision access using the [Yandex guide](https://yandex.cloud/en/docs/storage/tools/aws-cli). Check fees and limits first. Set the actual bucket name and chosen prefix in the controller configuration. The example uses `ru-central1`. For an existing repository preserve the exact settings and the original `server.hostname`.

```yaml
backup:
  repository:
    endpoint: https://storage.yandexcloud.net
    bucket: replace-with-your-private-bucket
    prefix: solo-vps
    region: ru-central1
```

Follow the [Restic procedure](backups-restic.md) to prepare credentials and deliver them to the panel host. Keep them out of YAML, the sensor directory and command arguments. Store the Restic password independently. The owner controls bucket creation, DNS, access and costs.

**When upgrading**, a v1 backup profile retains its old path set. To opt into the separate archives, first verify `charts local` and add `metrics_history: true` to the existing `coolify` section. To opt out on a new installation set it to `false` before installing the panel. Profile v2 excludes the live Sentinel directory even with `false`. The flag does not disable charts that are already running.

**First schedule.** As the configured administrator on the panel VPS, preview and run the wizard. Use `new` only for a new empty repository. For an initialized repository use `existing` in both commands. The wizard takes a snapshot, tests recovery and enables the daily timer after verification. It runs around 03:15 server time with up to 30 minutes of randomized delay.

```bash
bin/solo-vps backup --repository new --schedule daily --json
bin/solo-vps backup --repository new --schedule daily --run
```

**If a timer is already enabled**, never initialize again. Preserve the old configuration and a verified snapshot. Reserve an idle window, check `make paths` and review the upgrade. On an ordinary managed host, after approval update the installed helper using `make backup-runtime` and `make verify-backup-runtime`. Run `make backup-now`, `make backup-status`, `make backup-check` and `make backup-restore-test`. Stop at any failure. Check the original schedule and respect any locks.

`CORE_SAVED_CHARTS_MISSING` means the core files were saved but some charts were missing. Check `LOCAL`, `SENSOR`, `SENSOR_SET` or `PROJECTION`, logs and free space. For `CHART_BACKUP_BUSY` let the current operation finish. Verify the timer and next snapshot. Preserve earlier copies. With history on, any managed pruning requires a complete fresh snapshot and a successful chart readback. If a previously archived alias is missing, inspect the registry and history directory. The wizard leaves pruning off.


<a id="restore"></a>

## Restore history

On the panel host or in isolation with the verified runtime and access to the same repository, find a complete copy for the intended host. Check the time, `local=true` for the panel, names in `sensors` and the full 64-character ID. Listing a snapshot alone does not verify its data. Do not simply take the last row.

```bash
sudo /usr/local/libexec/solo-vps/restic-runtime chart-list
```

If `/var/tmp/solo-vps-disaster-recovery` does not exist, create it with the following command. Otherwise first confirm it is a real `root:root` directory with mode `0700` and no symlinks. Stop on any mismatch.

```bash
sudo mkdir -m 700 -- /var/tmp/solo-vps-disaster-recovery
```

Enter the full ID after `read`. Use a new directory name for each check. The command retrieves only the chart files with `--no-cache --verify`, then checks structure and values. Expect `production_paths_modified: false`. On failure preserve the result for inspection and stop.

```bash
read -r SNAPSHOT
target=/var/tmp/solo-vps-disaster-recovery/charts-trial
sudo mkdir -m 700 -- "$target" &&
  sudo /usr/local/libexec/solo-vps/restic-runtime restore-charts \
    --snapshot "${SNAPSHOT:?}" --target "$target"
```

Look under `run/solo-vps-charts/capture-…/` inside that directory for the panel's `host.sqlite` and one JSON file per sensor. Compare counts and times with an independent observation of the same period. For the `edge` sensor example, reconstruct a separate SQLite database next to a copy of its verified JSON file.

```bash
sudo mkdir -m 700 -- "${target:?}/solo-charts" &&
  sudo sh -ec 'set -- "$1"/run/solo-vps-charts/capture-*/edge.json "$1/solo-charts/edge.json"
    test "$#" -eq 2 && install -m 600 -- "$1" "$2"' sh "$target" &&
  sudo bin/solo-vps charts restore --state "$target/solo-charts"
```

`HISTORY_RESTORED` with `live_replaced=false` confirms all points read back from the new `history.sqlite` match the archive. Leave live Sentinel and viewer files in place. For the whole panel follow the separate [recovery plan](disaster-recovery.md). After checking, remove only your own temporary copies in line with your retention rules.

<a id="interrupted"></a>

## If setup stops partway

Keep the original kit and logs. Check ownership, version, Coolify state, actual DNS and TLS, all containers and the queue, then repeat `charts plan` with the original role. Keep exclusive control of changes during this check. Treat any mismatch as an unknown outcome. Do not resubmit creation or start requests.

- `NO_OP`. Confirm both roles and `charts check`, then verify the next backup.
- `RECORD_VIEWER`. After a lost reply, verify the project, UUID, image, network, volume, URL and permissions in Coolify. If the service is running and matches exactly, approve the **new** plan with the usual `apply` command under [sensor setup](#sensor). `VIEWER_RECORDED` repairs the receipt without a second start.
- `HOLD_UNUSED_SLOT`. Only after independently confirming that no project, service, data, container (including stopped ones), job or request is present or in flight, approve this **new** `viewer` plan with the additional `--confirm-absent` flag. `SLOT_HELD` preserves the unused installation under `/opt/solo-vps-chart-holds/` and bars reuse of its key. Protect that directory. Create a new pair in a separate directory for the next attempt.
- `INSPECT_DISPATCH`, `INSPECT_INSTALL`, `SERVICE_DRIFT` or `CHECK_PANEL`. Stop. Look for a partially created project, services and jobs. Retain evidence for inspection. Never delete the journal to get a clean plan.
- `INSPECT_UNIT`, `SENSOR_FILES`, `CHECK_COLLECTOR` or `SERVICE_DRIFT` on the sensor. Never start a service from incomplete files. Inspect `/opt/solo-vps-sensor/private/intent`, the kit, source package, `systemctl show solo-vps-sensor.service` and installation log. Keep the key and full profile private. If writing stopped before startup, ordinary `apply` leaves the machine for manual inspection. If you cannot verify the state, first isolate this pair, preserve its data and prepare a new sensor on a clean machine.

**To stop sending**, check the host, service name and unit file on the sensor and run `sudo systemctl disable --now solo-vps-sensor.service`. To take the page offline, match the project and UUID against `/opt/solo-vps-charts/edge/receipt/created` on the panel host and stop only this service in Coolify. If credentials leak, immediately restrict access to the page, preserve backups and revoke access. Check state and use a new pair before reconnecting. There is no automatic removal or rotation.
