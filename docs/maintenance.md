# One maintenance step at a time

Start with `maintenance status`. Pick one change, check its effect on applications and decide again after verification. Plan for an interruption, including when Docker live restore is enabled.

Use verified full checkouts. The installed launcher returns `FULL_SOURCE`. Run the host commands below as root in a separate root-owned tree on the guided Ubuntu 24.04, Ubuntu 26.04 or Debian 13 (amd64) host. Keep the original checkout until every pending job has finished. The package profile excludes Mini, workers, recovered hosts and externally managed installations.

After maintenance check [chart history](charts.md), HTTPS access and the next backup. For an independent sensor, verify both `charts status` responses and `charts check`. The intermediate 4.7.11 release does not support card installation or verification with `charts plan`. Finish the active operation first.

## Inspect the host

```bash
bin/solo-vps maintenance status --json
bin/solo-vps maintenance plan docker --json
```

`HOST_INSPECTED` checks the panel, running engine, SSH configuration, a listener on port 22 and up to 256 running containers. Containers with a health check must be healthy. Test each application separately, including a real read and write. `NO_OP` applies only to the component and local index you selected.

The package workflow reads the system's authenticated APT indexes. It does not refresh them. `index_freshness` stays `UNKNOWN`. Manage index refresh separately, before making a plan. Use the system Python with `python3-apt` and the validated Deb822 sources for the distribution and Docker. Check `blocked`, `ubuntu_security_outside_profile` or `debian_security_outside_profile`, the proposed versions and `reboot_pending`.

A successful Debian 13 installation alone does not qualify the host for package updates through `maintenance`. The Deb822 profile uses only `debian.sources` and `docker.sources`. The two paragraphs in `debian.sources` list `trixie trixie-updates trixie-backports` first, then `trixie-security`. Each paragraph must have `Types`, `URIs`, `Suites`, `Components`, `Signed-By` in that order, the `main` component, an official mirror and the Debian archive keyring. The mirror can be specified directly or through a checked `mirror+file` list. On `APT_SOURCES`, compare the files with the [source checks](https://github.com/smisla-net/solo-vps/blob/v2.2.0/scripts/maintenance_packages.py). If the profile differs, keep the sources intact and maintain packages separately.

Debian 13 also accepts the exact `default.list`, `updates.list`, `security.list` and `docker.sources` layout on some cloud images. For the `stable`, `stable-updates` and `stable-security` aliases Solo VPS checks `InRelease` signatures, `trixie` suite codenames, `main/amd64` index hashes and sizes and their match to the APT cache. If `stable` changes release, planning stops. Keep the source checks intact. This `.list` layout requires `/usr/bin/gpgv` and Debian’s archive keyring. Minimal images with `debian.sources` may have only `sqv`. They use a separate Deb822 check.

- `docker` covers already installed Docker CE 29, its CLI and rootless extras, containerd 2, Compose 2 or 5 and Buildx 0. Changes stay in the same major series. A daemon restart can affect all workloads.
- `ubuntu` or `debian` covers [listed utilities and libraries](https://github.com/smisla-net/solo-vps/blob/v2.2.0/scripts/maintenance_packages.py) with a `noble-security` (24.04), `resolute-security` (26.04) or `trixie-security` (13) candidate. New dependencies, removals, holds and version conflicts need a separate review. Arrange kernel updates and any reboot yourself.
- `coolify` uses [Stable](upgrades.md). Review migrations and release compatibility. A pending Stable job must finish with its original checkout.

**Check `reconnect_if_stale` before approving Docker.** A daemon update can leave the running proxy and Sentinel attached to a retired socket. Approval includes at most one conditional restart of each of these two containers, by exact ID, proxy first. This may interrupt HTTPS. The terminal check compares active sockets, tests the dashboard over TLS and waits for a new Sentinel report. Test your own application routes separately. Another direct socket client, an unsupported mount or an altered workload requires operator review.

The check covers direct Docker bind mounts in running containers. Audit remote clients, volume drivers and other indirect access separately. OS updates also verify the two socket bindings. A stale mount keeps the reservation and requires operator review. An OS approval never authorizes a container restart by Solo VPS.

With existing portable slots, the only supported Stable target is 4.7.13. Solo VPS checks the local transfer state. Pause writers on both machines and make sure the entire transfer has finished.

Review the host's existing APT hooks. Their configuration and the standard dpkg invocation are bound to the plan. Keep the host and referenced programs trusted throughout the window.

## Approve just this plan

First test a separate restore and verify console access. Pause deployments, transfers, scheduled changes and other writers. Save the plan ID privately. Both flags below are your attestations. They do not perform a backup or stop external jobs.

```bash
bin/solo-vps maintenance apply docker --approve-plan "${DOCKER_PLAN:?}" \
  --exclusive --restore-tested --json
bin/solo-vps maintenance status --json
```

Reopen SSH independently, confirm `sudo`, check services, data and external routes, then remove the pause. For a different component, start over with `maintenance plan ubuntu`, `maintenance plan debian` or `maintenance plan coolify` and use that component's own ID. Never reuse a previous approval after drift.

## After losing a reply

Read `maintenance status` again for packages. For Coolify, repeat `maintenance plan coolify` and follow its Stable receipt. Let a live worker finish. A nonzero exit may describe committed effects. Inspect the phase and versions before attempting a retry.

If Stable reports `RATE_LIMIT`, pause requests until the provider quota resets. Run `maintenance plan coolify` again and inspect any pending job before approving a change. The version checks run again before an update, so an earlier plan can succeed while the next request hits the limit.

| Package receipt | Action with the original plan |
| --- | --- |
| `ARMED` + `BEFORE` | An administrator can review an ordinary job for `resume` or `cancel` with an intact reservation. For a [delegated job](delegation.md), compare both receipts and use `cancel` after checks. `resume` returns `OWNER_CANCEL_REQUIRED`. `INCOMPLETE_CLAIM` also permits only cancellation after checks. |
| `INSTALLING` + `BEFORE`, partial or unknown | `CHECK_PACKAGE_STATE`. Keep the reservation. Inspect APT, dpkg, the service unit and installed versions manually. Neither retry nor cancellation is safe. |
| `INSTALLING` or `VERIFIED` + `AFTER` with a reservation | `resume` rechecks the host without reinstalling. |
| `MAINTENANCE_PENDING` + `CANCELLED` | Use the original `resume` to finish releasing the reservation without invoking the installer. Repeating `cancel` returns `VERIFY_REQUIRED`. |
| `CHECK_GUARD_DIRECTORY` + `CANCELLED` | Cancellation is recorded. Review the temporary claim separately before attempting anything new. |

For `RECONCILE_DOCKER`, `resume` can still perform a previously approved reconnection. `restart_intents` lists recorded attempts, including attempts without a confirmed result. If a restart cannot be confirmed (`RECONNECT_UNCERTAIN`), retain the reservation. Check the current daemon, exact original ID, start time, socket and routes. The same plan will not submit that restart again. A new boot or a changed daemon after the first reconnection decision requires manual review.

```bash
bin/solo-vps maintenance resume docker --approve-plan "${DOCKER_PLAN:?}" \
  --exclusive --restore-tested --json
```

Even a crash between recording `INSTALLING` and invoking dpkg can leave `BEFORE`. Never clear a lock by hand. `VERIFIED_AFTER_INTERRUPTION` leaves the installer outcome unknown. `VERIFIED_AFTER_INSTALLER_ERROR` retains the failure and exits nonzero despite matching versions. Preserve the latest receipt and investigate the logs before continuing. A package downgrade is outside this workflow.

<a id="select-source"></a>

## Select the Solo VPS source as administrator

Use the administrator's original account and ordinary `state/cli` registration with a verified SSH pin. Keep the configuration, inventory and Ansible dependencies outside both source directories. Prepare a clean sibling checkout of the desired official tag. The selector checks GitHub, the registered host and both manifests. The current maintenance tool performs both observations. A full audit is separate.

Run the selector below from a verified full checkout of v2.2.0. It must recognize both the current and requested tags. Older selectors may reject the new tag with `SELECT_RELEASE`. Use the same selector to plan a return to the prior checkout.

```bash
bin/solo-vps maintenance status solo
bin/solo-vps maintenance plan solo --checkout "${STAGED:?}" --tag v2.2.0
bin/solo-vps maintenance apply solo --checkout "$STAGED" --tag v2.2.0 \
  --approve-plan "${SOLO_PLAN:?}" --exclusive --restore-tested
"$STAGED/bin/solo-vps" status --json
```

`SOURCE_SELECTED` changes only the source and release in the registration. The installed launcher, root checkout, SSH identity and host services are unchanged. Use `maintenance status solo` after a lost reply or `SELECTED_RECHECK`. To return, plan and approve the prior sibling tag. This release accepts matching v1.2.0–v1.9.0 (.0), v2.0.0, v2.1.0, v2.1.1, v2.2.0 registrations and manifests. Finish active work before switching. [Existing observers](existing.md) keep their own reader procedure.

After each selection, including a return to the original checkout, check `status --json`, `next --json` and `diagnose --brief` from the full v2.2.0 checkout. The last two combine a current host observation with private history. A successful initial registration may still refer to the earlier commit. The v2.2.0 reader recognizes it by the original operation, time and exact registration fields. These fields show local consistency. The report alone cannot establish the historical commit or who selected a version. The reader checks the current source independently. Older readers may report `REPORT_UNCLEAR` here. If the v2.2.0 reader also stops, preserve the report, check `logs --json` privately and resolve the discrepancy before any further change.
