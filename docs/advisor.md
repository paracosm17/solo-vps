# Choose an application host

Should you keep the current host, use an existing worker or plan for another server? Advisor compares one application at a time. It reports available resources, expected monthly cost and the reasons for excluding each destination. You make every decision about access, purchasing and migration separately.

## Try an offline comparison

Use a verified full checkout of Solo VPS v1.8.0. The installed launcher returns `FULL_SOURCE`. These examples use Bash and `jq`. The demo needs no credentials or network.

```bash
bin/solo-vps advisor demo --json | jq '{reason_code, outcome, recommended, possible_saving, authority}'
```

```json
{
  "reason_code": "SIMULATED",
  "outcome": "REVIEW_MOVE",
  "recommended": "apps",
  "possible_saving": 600,
  "authority": "NONE"
}
```

In this example, the owner pays €32 per month for the existing servers. The application will transfer 200 GiB. The current host has 50 GiB left in its allowance and charges €0.04 for each extra GiB. Moving to the worker could save €6 per month in transfer charges. The gateway (€4), controller (€16) and worker (€12) all stay on the bill. A proposed new host fits the model at €40 but has no measured availability.

## 1. Start a private round

Use a current [node registry](nodes.md) with one controller. Use neutral aliases. Preserve the exact file on the trusted workstation with mode 0600 under a private directory outside the checkout. Adapt `REGISTRY` to its location. Keep the results private. The hashes help detect a mix-up. They do not authenticate the inputs.

```bash
set -eu -o pipefail
umask 077
WORK=$(mktemp -d "$HOME"/solo-placement.XXXXXXXX)
STATE="$WORK/solo-advisor"
mkdir -m 700 "$STATE"
REGISTRY="$HOME/.local/share/solo-nodes/registry.json"
bin/solo-vps advisor prepare --registry "$REGISTRY" --json > "$WORK/prepare.json"
jq -e '.request' "$WORK/prepare.json" > "$STATE/request.json"
ROUND=$(jq -er '.round' "$STATE/request.json")
```

Start with a prepared checklist of roles, costs and application estimates. The round expires **15 minutes after preparation**. Use synchronized clocks and integer UTC Unix seconds on all machines. A new registry or an expired round requires new observations. Never adjust a timestamp to extend the window.

## 2. Measure the actual hosts

In a separate, pinned session on the controller host and each active application worker, set `ROUND` to the same value. Run this from a verified checkout as an unprivileged user.

Use Linux with systemd and the registered Ed25519 host key. Set `DATA_PARENT` and `DOCKER_ROOT` to the existing absolute directories that will contain the data and container storage. Declare each distinct location once, up to eight. Use `--single-filesystem` only after confirming that this estimate covers a single local ext4 or XFS filesystem. Include databases, uploads, images and new layers. For a single directory pass one `--storage-dir`. Links, missing locations, read-only paths, remote mounts and different devices block the sample. The collector cannot locate omitted volumes or account for quotas.

```bash
bin/solo-vps advisor sample --round "$ROUND" --seconds 30 --json \
  --single-filesystem --storage-dir "$DATA_PARENT" --storage-dir "$DOCKER_ROOT"
```

Each sample checks the boot, host key, CPU set and filesystem. Use 5 to 120 seconds. The report contains the lowest available memory and disk space seen, plus the least idle CPU over the intervals. One CPU is 1000 millicores. CPU wait and stolen time do not count as idle. Check the observation under representative load and budget for bursts. A short reading cannot predict peak capacity or the performance of a separate volume.

Return each JSON response through the trusted session. For example, to use the response in `$WORK/apps.json` from a worker called `apps`, extract only its sample. Repeat with the correct alias for each application host, including the controller.

```bash
jq -e 'select(.reason_code == "SAMPLED") | .sample' "$WORK/apps.json" > "$STATE/sample-apps.json"
```

Keep only `request.json` and the individual `sample-ALIAS.json` files inside `$STATE`. Use 0600. A misplaced sample, a changed registry, a missing counter or a mix of rounds can invalidate the comparison. Never sample an ingress for placement.

## 3. Establish eligibility

Choose one source for the entire `panel` object in the request.

- **Manual check** works with the API off. Keep the generated `panel.source`, `round` and `inventory` unchanged. Verify the local controller and the actual registered, usable, reachable workers in Coolify. Set `observed` to the check time and fill `states` with `CONTROLLER`, `REGISTERED`, `UNKNOWN`, `UNAVAILABLE`, `ABSENT` or `PENDING` as applicable.
- **COOLIFY** uses a separate live [nodes status](nodes.md) on the controller with the same registry and existing local API access. Transfer only the response's `advisor` object as the complete `panel` object. A pending registration cannot provide it. Never enable an API or copy a token for the calculation.

The live projection checks the active panel's `SSH_HOST_KEY_CHECKING=enforce` policy. Ordinary `nodes status` without a round does not provide this check. For owner evidence, verify the effective policy and SSH keys before reporting readiness. If unsure use `UNKNOWN`.

The optional panel read keeps the time of the first request. It compares membership and readiness flags again after the detail and SSH checks. If they changed, start a new observation. A snapshot can miss a change between checks.

```bash
bin/solo-vps nodes status --advisor-round "$ROUND" --state "$HOME/.local/share/solo-nodes"
```

For each actual application host, set `reviewed` to the time of the separate operational check. Mark `review` as `READY` only after checking controller status or [worker status](workers.md), backup coverage, workload compatibility, available storage, network access and absence of conflicting jobs. Other values are `UNKNOWN`, `PENDING`, `PAUSED`, `RETIRED`, `DRIFT` and `UNAVAILABLE`. A reporter can forge a file. The comparison relies on the owner's review.

## 4. Fill the scenario

Here is the demo's `policy`. Adapt the names to your registry. Keep the outer request and all original fields.

```json
{
  "current": "primary", "clusters": ["blue", "green"], "allow_controller": false,
  "workload": {"cpu_m": 400, "ram_mib": 768, "disk_mib": 4096},
  "resident_in_sample": {"cpu_m": 0, "ram_mib": 0, "disk_mib": 0},
  "growth": {"cpu_m": 100, "ram_mib": 256, "disk_mib": 512},
  "reserve": {"cpu_m": 200, "ram_mib": 512, "disk_mib": 1024},
  "probe": "https", "vantage": "client", "timeout_ms": 1500, "limit_ms": 180,
  "currency": "EUR", "budget": 6000, "transfer_gib": 200, "minimum_saving": 200
}
```

- Set `current` to this application's host or `null` for a new application. Put the demand at your reference peak in `workload`, then add projected `growth` and a separate `reserve` for uncertainty and concurrent activity. Use integer millicores and MiB. Workload and reserve values must be positive. New placements on the controller require `allow_controller`.
- Keep `resident_in_sample` at zero unless you have independent evidence of how much of **this** workload was already consuming each resource throughout the same sample. Give a conservative lower bound. This credit applies only on the current host and cannot exceed demand. The local sampler measures the whole host. It cannot attribute usage to an application. Contradictory figures return `SOURCE_CAPACITY_CONFLICT`.
- For example, with 400 millicores free, a peak of 450 and 100 already in use by the app, allow 350 more. Growth of 10 and a reserve of 100 would leave a deficit of 60. With no proof of existing usage, allow the full 450. Use representative readings. `STAY` cannot guarantee capacity when neighbours and the application peak at the same time.
- Use a single currency and integer minor units for a month. In each host row, set `fixed` to the cost independent of this application, including other known charges. For each possible destination, supply `included_gib` still available after other traffic and `overage` per extra GiB. Subtract background usage only, even for the current host. If the quota is 1000 GiB, other services use 700 and this application uses 200, enter 300. Entering 100 charges the 200 twice. Monthly totals at or above 2^53 minor units fail with `COST_RANGE`. A zero price means free. Use `null` for unknown. The simple rate model excludes tiers and currency conversion.
- Enter estimates by hand and verify each alias, currency and period. Advisor cannot detect two prices entered against the wrong aliases. If other services already exceed their allowance, set `included_gib` to 0 and include the existing overage in `fixed`. Account separately for changes in gateway traffic, taxes and cross-region charges. A missing rate on a ready candidate can stop the comparison even if it also lacks space.
- Fill each measured host's `timing` with `round`, `node` (alias), `started`, `observed`, `vantage`, `probe`, `timeout_ms` and `values`. Record the first start and final completion in Unix seconds. All reported series need a common time within this round. Collect 20 to 1000 comparable fresh HTTPS requests from the same vantage point within this round. Verify TLS, status and body. Use integer milliseconds, rounded up, and `null` for every failure or timeout. Advisor calculates the nearest-rank 95th percentile of successes. Any failure or a p95 above `limit_ms` excludes that path.
- A planned host may have a `forecast` with `total` and `available` in the same three resource units plus `p95_ms`. Its estimate adds the full new price to the existing fleet. Keep it `null` if unknown.

## 5. Compare and review

```bash
bin/solo-vps advisor compare --registry "$REGISTRY" --round "$ROUND" --state "$STATE" --json
```

`compare` reads local files only. It ranks eligible hosts by monthly cost, p95, largest minimum proportional resource margin and alias. The result keeps a viable current host on a price tie or when savings fall below `minimum_saving`. No recommendation grants permission to deploy.

| Result | Next step |
| --- | --- |
| `STAY` | Keep the current placement under these assumptions. |
| `REVIEW_MOVE` or `REVIEW_PLACEMENT` | Check the named destination, transfer risks and one-time costs. Prepare a separate plan. |
| `NO_FIT` | Read each exclusion. A planned host stays `NOT_PROVISIONED`. An ingress stays `INGRESS_ONLY`. |
| `REVIEW_EVIDENCE` or exit 2 | Treat the result as incomplete. Resolve missing prices, readiness or observations and repeat with a fresh round when needed. |

Save only necessary evidence in private storage. Remove the temporary working directory you created once the review ends.
