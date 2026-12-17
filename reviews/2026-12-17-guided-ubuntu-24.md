# Guided setup on Ubuntu 24.04

An assisted run of the [development wizard](../docs/setup.md) reached **Dashboard ready** on a fresh Ubuntu 24.04 VPS. This is controlled integration evidence (V3) for [`2e51e4a`](https://github.com/paracosm17/solo-vps/commit/2e51e4a5161cedf95346b5fc3b7be19841f4c645). The source stayed unchanged throughout installation. The owner created the account and signed in. An agent operated the installer and dashboard.

## Verified on the host

- A separate checkout matched the revision and source digest. Read-only preflight returned `COLLECT_INPUTS`. The privileged setup and apply stages completed.
- A new workstation SSH connection using the chosen administrator key proved passwordless sudo before hardening. A second fresh connection confirmed access after hardening. The effective SSH policy disabled direct root, password and keyboard-interactive login.
- The administrator session installed Coolify 4.7.10. First registration used a loopback SSH tunnel. After applying the proxy configuration in Coolify, the proxy kept its image identity and published only TCP 80 and 443. The raw management ports stayed on loopback.
- A separate client verified TLS and received HTTP 200 for the login page and health endpoint. The owner signed in at the HTTPS address.
- **In sync** initially described a working internal HTTP connection. After saving the HTTPS address in Sentinel configuration, the running 1.1.5 agent matched the reviewed image, used the exact configured HTTPS endpoint and had debug disabled. Coolify confirmed a new report.
- The wizard passed `verify-coolify`, `verify` and `audit`, then exited 0. The final audit reported `ok=96 changed=0 unreachable=0 failed=0`. All seven host controls passed. A new administrator session read `OPEN_DASHBOARD`, no pending stage and a saved verification result of `OK`.

## Remaining work

Coolify started Traefik 3.8.2 on this fresh installation. Its image identity differs from the reviewed 3.7.16 [upgrade manifest](../config/coolify-release.yml). The [version check](../scripts/operator_versions.py) requires a matching proxy identity before recommending a managed transition. Keep the working proxy in place pending separate qualification. This run did not register a published release or exercise an upgrade.

The audit checks the configured update policy. Pending Ubuntu patches still need their own maintenance window. Off-site backups, recovery, application delivery, production migration and idempotent reapplication were outside this walkthrough. The [release gates](../docs/release-process.md) for a disposable Ubuntu 26.04 target and separate lifecycle checks remain open.
