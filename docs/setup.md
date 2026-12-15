# Guided installation

The development wizard sets up one fresh VPS in two terminal sessions. The first configures Ubuntu, access and Docker. The second installs Coolify when you are ready to open the browser. The wizard asks for the public key once and fills in the external configuration and inventory.

**Development status.** The wizard has source and simulated workflow tests. A fresh VPS replay with real SSH and browser onboarding is pending. For the published v0.2.9 on Ubuntu 24.04 follow [Quick Start](quick-start.md). Choose one route before starting.

## Prepare

- Use a fresh Ubuntu 26.04 or 24.04 LTS server with systemd, cgroup v2, 2 vCPU, 2 GiB RAM and **30 GiB free on /**. Leave extra space for packages and tools. Keep the provider recovery console available and allow TCP 22, 80 and 443.
- Use a public IPv4 assigned directly to this server, a dashboard name you control and one unproxied A record. The wizard checks the addresses resolved on the VPS. Hosts behind NAT, multiple addresses for this name, AAAA records and DNS proxies are outside this guided path.
- Prepare the workstation Ed25519 public key as shown in [Quick Start](quick-start.md). Keep its private key on the workstation. Reserve this setup window for one operator.
- On the VPS as root, place the **reviewed full development source** in an empty `/root/solo-vps`. Use a clean checkout from the official repository at the reviewed commit, or a reviewed source archive. Check the archive digest against your trusted copy before extraction. The launcher bundle alone lacks the roles and Makefile. The wizard checks local source continuity. It cannot establish the origin of an archive.

Install the launcher prerequisites on the VPS as root if necessary. For a ZIP extraction, restore the executable bit on the launcher.

```bash
apt-get update && apt-get install -y --no-install-recommends make git python3 python3-yaml sudo ca-certificates openssh-client iproute2
chmod u+x /root/solo-vps/bin/solo-vps
```

Keep the source owned by root and read-only to other users. Keep both project copies unchanged until verification finishes.

## 1. Prepare the server

**In the original root SSH session on the VPS**, run the first command.

```bash
/root/solo-vps/bin/solo-vps setup
```

1. Choose the server IPv4 and a new administrator name. Enter just the DNS name, such as `panel.example.com`. Set the A record shown by the wizard now. Hostname defaults to `solo-vps-01` and timezone to UTC.
2. Paste the single public line from `id_ed25519.pub`. Input is hidden. Compare the displayed fingerprint with the workstation key. Check the server and source, open the provider recovery console and type `INSTALL`.
3. Leave the root terminal open. Solo VPS prepares the controller, administrator, SSH keys, firewall, security updates and Docker, then verifies the baseline and prepares the administrator workspace.
4. **In a second workstation terminal**, copy the SSH command shown by the wizard. In that new session run `sudo -n id -u`. Keep the session open. Return to root only if the result was `0`. Confirm recovery access with `RECOVERY` and the independent login with `SECURE`. The wizard disables direct root and password login and verifies the SSH transition.

## 2. Open the dashboard

**On your workstation**, use the new SSH command printed after hardening. It opens a fresh administrator shell and forwards the private dashboard ports. Keep this terminal open. Local ports 18000, 6001 and 6002 must be free.

**In that new administrator shell on the VPS**, run the second command. Passwordless sudo opens the original root-owned wizard. It checks the administrator copy and runs the platform and final checks as the administrator.

```bash
sudo -n /root/solo-vps/bin/solo-vps setup
```

1. Type `COOLIFY` only when ready to register. In the browser, open [the private dashboard](http://127.0.0.1:18000) as soon as prompted. Create the owner, choose **Skip Setup** and check the existing server and proxy. Enter the password only in Coolify.
2. Follow the prompts to set the [instance URL](operations/coolify-dashboard-domain.md). Sign in over HTTPS. Set **Sentinel → Configuration → Coolify URL** to the same URL, keep debug off, save, enable and sync.
3. After **Sentinel In Sync**, type `VERIFY`. The wizard checks DNS, the TLS certificate and the dashboard health endpoint, then runs `verify-coolify`, `verify` and `audit`. Review any warnings in the private audit log.

**Dashboard ready** means these checks passed and you confirmed browser sign-in. Close the SSH tunnel. Open **New Resource** in Coolify or [set up application delivery](operations/first-app.md). [Backups and recovery](operations/after-basic-setup.md) remain separate.

## Pauses and failures

| Situation | Next action |
| --- | --- |
| You want to pause | Press Enter at a confirmation. Repeat the same command in the indicated account. A second run after installation checks the dashboard again. |
| `EXISTING_STATE` or `EXISTING_PLATFORM` | Keep the existing data. Review the host. For a supported existing release see [registration](command-reference.md). |
| `Setup window closed` | Keep the tunnel private. [Coolify documents a short registration window](https://coolify.io/docs/start-with-self-hosted). Only on a new instance with **no account**, after a successful platform stage and with no pending operation, the upstream remedy is to restart the Coolify container on the VPS and reload the page. The wizard never restarts it automatically. |
| `DNS_PENDING`, `HTTPS_PENDING` or `CHECK_VERIFY_COOLIFY` | Check DNS, HTTPS and the Sentinel URL and sync. Repeat the administrator command. The platform will stay installed. |
| `SOURCE_CHANGED`, `STATE_CHANGED` or a failed check | Preserve both copies. Review the original source, files and private log. Use the original account. A failed SSH check requires keeping a working session open. |
| `REVIEW_OPERATION` | Follow the procedure below. A service may still be running. |

**After an interrupted write**, use the same wizard command with `--check`. It reports the pending stage and a read-only service inspection command when the identity is intact. On the VPS, inspect the service, its journal and the last private log under `/var/lib/solo-vps/operation-guard/setup.log`. Do not paste raw logs or state into chat. [Agents](agents.md) can request `--json`.

A missing or stopped service alone cannot prove what happened. Leave the reservation, source and transaction markers intact. Avoid other writers, including direct Make recovery. There is no automatic adoption of an interrupted writer. If the result remains unknown, preserve the machine for diagnosis. For a disposable first attempt with no data to keep, start separately on a new clean target. For valuable data, stop and review the recovery plan with the operator before any replacement.
