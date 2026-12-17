# Solo VPS Test Lab · 2026-12-17

## Scope

The operational baseline was [fa46839](https://github.com/paracosm17/solo-vps/commit/fa468398f7e79c9337102d3f54e1f5916c40b30e). The test harness and disposable proof changes were developed during these runs. Each guest had its own KVM disk overlay, cloud-init identity, network namespace, SSH keys and systemd. The controller checked the Ed25519 fingerprint against the VM serial console. All credentials and workloads were synthetic. No production hosts, DNS records or public ports were involved.

| Canonical amd64 cloud image | SHA-256 checked against the signed manifest |
| --- | --- |
| Ubuntu 26.04 | `3deac6366b7ab3a2f0c60e96292362ec707ea245c8a5d3cbdff02f5afaa6f1c0` |
| Ubuntu 24.04 | `ce8aacfc51dca2628edf87901336f21d0443bb9961d8523e727f33d76c2c77e2` |

## Clean host · V3

Separate clean guests on both releases passed bootstrap, a fresh workstation-key login, SSH hardening, another login, direct root denial, host verification and audit. The second bootstrap had zero changes, unreachable hosts and failures on each release. The [core runbook](../docs/disposable-clean-target.md) discards its temporary admin keys. The following scenarios use fresh overlays.

## Reviewed on Ubuntu 26.04 · V3

The [v0.2.8 controller](https://github.com/paracosm17/solo-vps/commit/777da8cbba93644cac5d541cddf1fde53db50e35) correctly refused Ubuntu 26.04. To install Coolify 4.7.8, a temporary copy of the current controller used that tag's integration manifest. The actual upgrade used the current 4.7.10 manifest.

1. Private TLS, Traefik 3.7.16, a new Sentinel 1.1.5 report, a synthetic owner and closed registration were observed. A separate container served a random file and a second container held 42 PostgreSQL rows. The controller checked the route and the panel over HTTPS with an ephemeral CA.
2. Preflight passed with 48 successful tasks and zero changes. A fresh control-plane checkpoint, application dump and file were encrypted outside the VM. Decryption reproduced the archive byte for byte.
3. The intentional evaluation interruption left a protected marker and valid checkpoint hashes. The original panel still ran 4.7.8. Forward resume reached 4.7.10 with five changes and no failures. Candidate verification, `verify-coolify`, `verify` and `audit` reported 63, 58, 167 and 98 successful tasks respectively. Each reported zero changes, unreachable hosts and failures.
4. The controller observed the HTTPS outage and return across a changed boot ID. The host key, TLS, fresh Sentinel report, exact ordered database rows and original file digest on disk and over HTTPS passed. Reapplying `make platform` produced zero changes. Repeat lifecycle preflight passed.

The first file-server fixture inherited a panel-specific Docker health check. Its independent HTTPS probe passed even though that check was inappropriate for the file server. Subsequent fixtures use their own container health check and retain the original workload IDs and file digest on the controller.

## Stable on Ubuntu 24.04 · V3

The guided guest fetched the unchanged operational baseline. Stock setup returned `ADDRESS` for the private interface. A guest-only adapter supplied that address to the setup stages and to the systemd worker. It never wrote an installation history or bypassed a version check. The operator key worked in a separate connection before and after hardening. Root login was denied. The setup stages reached `DASHBOARD_READY` with a synthetic owner, closed registration, Traefik 3.8.2 and a new Sentinel report. The proxy was already on 3.8.2. No proxy upgrade was exercised.

1. Live Stable metadata identified 4.7.10 → 4.7.11, four migrations, commit `e6e6f7a` and the expected OCI digest. The controller used the product's export function with a lab SSH command and system age. It verified the encrypted control plane independently of the application dump and file, then checked a byte-for-byte round trip of the combined backup. The plan ID was unchanged.
2. A deliberate process exit stopped the real worker after switching containers and before verification. The plan reported `TRANSACTION_PENDING` in `verifying`. Cancellation returned `CANCEL_UNSAFE`. Resume with the same plan reached `CURRENT` at 4.7.11. The active receipt recorded the new version and the pending marker cleared. The migrations table went from 531 to 535 rows, with one user and one team on both sides.
3. `verify-coolify`, `verify` and `audit` passed. A separate post-switch sample returned HTTP 200 for 100 panel and 100 application HTTPS requests. This window cannot establish downtime during the switch. The reboot probe observed a changed boot ID, HTTPS loss and recovery, the original SSH host key, fresh Sentinel data and the original application content.
4. A second verified export from 4.7.11 restored into a separate PostgreSQL container with networking disabled. User, team and migration counts matched. The temporary database was removed. A platform rerun reported zero changes and preserved the panel, database, Redis, proxy, Sentinel and workload container IDs. Stable still reported `CURRENT`.

The initial post-update backup probe treated the digest after the image tag as the version. A regression test now covers both plain tags and digest-qualified image references. The export and restore checks passed on retry.
