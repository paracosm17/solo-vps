# Install and access Coolify

Follow [Quick Start](quick-start.md) for the complete installation, from a clean Ubuntu 24.04, Ubuntu 26.04 or Debian 13 VPS through the first HTTPS login. This page explains the Coolify stage, how to check it, and what to do if it stops partway.

## Prepare the host

Complete `make apply`, prove the workstation and provider recovery access paths, and finish [SSH hardening](ssh-hardening.md). Reconnect as the configured administrator. The standard first-install gate expects at least 2 vCPU, 2 GiB nominal RAM, 30 GiB free on the root filesystem, Docker Engine 29.x, and Compose 2.24.4 or later. Ports `8000/6001/6002` must be free, and the host must have no unrelated Coolify installation under `/data/coolify`.

For a separate read-only check before installation, run `make coolify-readiness` from the controller checkout. If it reports existing state, identify its origin before changing any files.

## Start the pinned release

From the active controller checkout, after reconnecting as the administrator on the same-VPS path, run:

```bash
make platform
```

Solo VPS starts the pinned `docker.io/coollabsio/coolify:{{ solo_vps_coolify_target }}` Compose model, generates first-install secrets and the local SSH identity, and records ownership after health and exposure checks pass. Solo VPS manages the host SSH, Docker and firewall. Coolify manages its runtime and application state under `/data/coolify`.

A successful fresh run reports healthy bootstrap with management ports bound to `127.0.0.1`. These are the web/API on `8000` and realtime ports `6001/6002`. Leave them private. The public Coolify Traefik proxy exposes TCP `80/443` for routing and certificates. TCP `8080` and UDP `443` are outside the supported public proxy profile.

## Sign in and verify

Use the workstation SSH tunnel in [Quick Start](quick-start.md) to open `http://127.0.0.1:18000`. Keep the tunnel open while creating the first account. On **Welcome to Coolify**, choose **Skip Setup**. Use the existing local server. Follow Quick Start and [Dashboard domain](operations/coolify-dashboard-domain.md) to set the HTTPS dashboard URL and configure Sentinel on that server. Keep Sentinel’s port `8888` private.

Wait for **Sentinel In Sync**, then run from the active controller checkout:

```bash
make verify-coolify
```

The check reads the managed marker, checks Coolify and Sentinel image identities and service health, confirms the Sentinel HTTPS configuration and local SSH integration, and verifies the private port publications and host integration. Confirm that the HTTPS dashboard opens independently of the workstation tunnel.

## Diagnose a stopped or repeated run

| What you observe | What to do |
| --- | --- |
| Local port forwarding fails | Keep the existing dashboard settings. Free the workstation port named by SSH and reopen the tunnel with `ExitOnForwardFailure=yes`. |
| Fresh-run check reports used ports or data | Identify the listener or existing installation first. Preserve `/data/coolify` while you establish which installer and revision created it. |
| A known first install stopped with `.solo-vps-installing` | Retry `make platform` with the original installation identity. The managed resume path preserves existing secrets and the local SSH key. |
| An older Solo VPS first install stopped without a marker | Review the [command reference](command-reference.md) for the explicit `make coolify-recover` procedure. It requires a known, reviewed interrupted install. |
| A managed runtime or local backup path reports `Permission denied` | Use the supported reconciliation via `make platform` then `make verify-coolify`. Preserve the exact error if it persists. Avoid recursive ownership or mode changes under `/data/coolify`. |
| An upgrade remains in progress | Inspect the original [update channel and phase](operations/updates.md). Use the Stable plan or Reviewed upgrade-resume procedure according to that channel. |

## Reconcile an existing installation

On an existing supported installation, `make platform` verifies the recorded release and can reconcile supported integration state. For older reviewed installs with extra proxy publications, this may recreate Traefik and briefly interrupt HTTP/HTTPS. If the saved model would change the image or drop additional application networks, reconciliation stops for review. Inspect the Coolify proxy configuration, then use its supported restart path and verify again.

Version changes use the [Upgrade guide](upgrades.md) and [current update procedure](operations/updates.md). The reviewed transition is `{{ solo_vps_coolify_origin }}` → `{{ solo_vps_coolify_target }}`. For an installed Stable patch, follow the registered Stable channel and its receipt.
