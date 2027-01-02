# Install with the setup wizard

Use the first session to configure the operating system, administrator access and Docker. In the second session install Coolify, register the owner and verify the dashboard over HTTPS. The v2.4.0 wizard stores settings and host inventory outside the checkout.

**Test results.** Installation, reboot and recovery on a fresh VM passed on all three amd64 systems. A separate public Debian 13 VPS run verified DNS, HTTPS, sign-in after reboot and a zero-change `make platform` replay. [Measurements and limits](fit.md).

A new panel records CPU and RAM history by default. [Check the charts, pair a sensor and set up S3 backups](charts.md).

## Prepare

- Use a fresh Ubuntu 26.04 LTS, Ubuntu 24.04 LTS or Debian 13 (amd64) server with systemd, cgroup v2, 2 vCPU, 2 GiB RAM and **30 GiB free on /**. Leave extra space for packages and tools. Keep the provider recovery console available and allow TCP 22, 80 and 443.
- Use a public IPv4 assigned directly to this server, a dashboard name you control and one unproxied A record. The wizard checks the addresses resolved on the VPS. Hosts behind NAT, multiple addresses for this name, AAAA records and DNS proxies are outside this guided path.
- Use an existing workstation Ed25519 key or create one using [the administrator key instructions](quick-start.md#human-admin-key). Keep both key files on the workstation until the wizard asks for the public line. Reserve this setup window for one operator.
- On the VPS as root, place the **reviewed full source for v2.4.0** in an empty `/root/solo-vps`. Use a clean checkout from the official repository at the reviewed commit, or a reviewed source archive. Check the archive digest against your trusted copy before extraction. The launcher bundle alone lacks the roles and Makefile. The wizard checks local source continuity. It cannot establish the origin of an archive.

In the root SSH session, install the prerequisites. If the full source is already in `/root/solo-vps`, continue to step 1 after installing the packages. Otherwise, get it from the official repository.

```bash
apt-get update && apt-get install -y --no-install-recommends make git python3 python3-yaml sudo ca-certificates openssh-client iproute2
```

In the same session on the VPS:

```bash
git clone --branch v2.4.0 --single-branch https://github.com/smisla-net/solo-vps.git /root/solo-vps &&
git -C /root/solo-vps rev-parse HEAD
```

Compare the full commit SHA with the one in the [v2.4.0 release notes](https://github.com/smisla-net/solo-vps/releases/tag/v2.4.0). Keep the source owned by root and read-only to other users. Keep both project copies unchanged until verification finishes.

## 1. Prepare the server

**In the original root SSH session on the VPS**, run the first command.

```bash
/root/solo-vps/bin/solo-vps setup
```

1. Choose the server IPv4 and a new administrator name. Enter just the DNS name, such as `panel.example.com`. Set the A record shown by the wizard now. Hostname defaults to `solo-vps-01` and timezone to UTC.
2. Paste the single public line from your Ed25519 `.pub` file. Input is hidden. Compare the displayed fingerprint with the workstation key. Check the server and source, open the provider recovery console and type `INSTALL`.
3. Leave the root terminal open. Solo VPS prepares the controller, administrator, SSH keys, firewall, security updates and Docker, then verifies the baseline and prepares the administrator workspace.
4. **In a second workstation terminal**, copy the SSH command shown by the wizard. In that new session run `sudo -n id -u`. Keep the session open. Return to root only if the result was `0`. Confirm recovery access with `RECOVERY` and the independent login with `SECURE`. The wizard disables direct root and password login and verifies the SSH transition.

If you use a custom key name, add `-i ~/.ssh/my_key -o IdentitiesOnly=yes` just after `ssh` in **both** workstation commands. Replace `my_key` with the local private key filename corresponding to the public key you pasted. Keep the private key on the workstation.

## 2. Open the dashboard

**On your workstation**, use the new SSH command printed after hardening. It opens a fresh administrator shell and forwards the private dashboard ports. Keep this terminal open. Local ports 18000, 6001 and 6002 must be free.

**In that new administrator shell on the VPS**, run the second command. Passwordless sudo opens the original root-owned wizard. It checks the administrator copy and runs the platform and final checks as the administrator.

```bash
sudo -n /root/solo-vps/bin/solo-vps setup
```

[Coolify allows ten minutes](https://coolify.io/docs/start-with-self-hosted) to register the first owner after startup. The timer starts while the wizard is still checking the platform. If you need to step away, press Enter at the `COOLIFY` prompt and repeat this step when ready.

1. Type `COOLIFY`. In the browser, open [the private dashboard](http://127.0.0.1:18000) as soon as prompted. Create the owner, choose **Skip Setup** and check the existing server and proxy. Enter the password only in Coolify.
2. In the Coolify sidebar, open **Settings → Configuration → General**. Set **URL** to your full dashboard address, such as `https://coolify.example.com`, then select **Save** and sign in at that address in a new tab. The server’s separate **IP Address/Domain** field is its SSH address and stays `host.docker.internal`. If the server shows **Proxy changes not applied**, review the saved proxy settings and use **Restart proxy** before adding workloads. Wait for **Proxy Running**. A restart briefly interrupts routed traffic.
3. Open **Servers → your server → Sentinel → Configuration**. **In sync** can appear while Sentinel still uses an internal HTTP address. Check **Coolify URL** against the exact HTTPS instance URL, keep **Debug logging** disabled. If Sentinel is disabled, select **Enable Sentinel**. If needed, [sync Sentinel](https://coolify.io/docs/core/observability/monitoring/sentinel) after saving. An active agent labels this action **Restart**.
4. After **Sentinel In Sync**, type `VERIFY`. The wizard checks DNS, the TLS certificate and the dashboard health endpoint, then runs `verify-coolify`, `verify` and `audit`. Review any warnings in the private audit log.

**Dashboard ready** means these checks passed and you confirmed browser sign-in. Close the SSH tunnel. Open **New Resource** in Coolify or [set up application delivery](operations/first-app.md). [Backups and recovery](operations/after-basic-setup.md) remain separate.

**Before an update**, [compare the running versions](operations/updates.md) with the release manifest. A fresh Coolify installation may start a newer Traefik than the upgrade path supports. If the proxy image differs, keep the working proxy and wait for a reviewed transition.

## Pauses and failures

| Situation | Next action |
| --- | --- |
| You want to pause | Press Enter at a confirmation. Repeat the same command in the indicated account. A second run after installation checks the dashboard again. |
| `EXISTING_STATE` or `EXISTING_PLATFORM` | Keep the existing data. Review the host. For a supported existing release see [registration](command-reference.md). |
| `Setup window closed` | Follow the [first-registration steps](#setup-registration-window). |
| `DNS_PENDING`, `HTTPS_PENDING` or `CHECK_VERIFY_COOLIFY` | Check DNS, HTTPS and the Sentinel URL and sync. For `HTTPS_PENDING`, verify the full certificate chain and trust on the VPS even if a browser connects. Repeat the administrator command. The platform will stay installed. |
| `SOURCE_CHANGED`, `STATE_CHANGED` or a failed check | Preserve both copies. Review the original source, files and private log. Use the original account. A failed SSH check requires keeping a working session open. |
| `REVIEW_OPERATION` | Follow the procedure below. A service may still be running. |

**After an interrupted write**, use the same wizard command with `--check`. It reports the pending stage and a read-only service inspection command when the identity is intact. On the VPS, inspect the service, its journal and the last private log under `/var/lib/solo-vps/operation-guard/setup.log`. Do not paste raw logs or state into chat. [Agents](agents.md) can request `--json`.

A missing or stopped service alone cannot prove what happened. Leave the reservation, source and transaction markers intact. Avoid other writers, including direct Make recovery. There is no automatic adoption of an interrupted writer. If the result remains unknown, preserve the machine for diagnosis. For a disposable first attempt with no data to keep, start separately on a new clean target. For valuable data, stop and review the recovery plan with the operator before any replacement.

### The first-registration window closed {#setup-registration-window}

Keep the dashboard behind the SSH tunnel. If this is a new instance with no account, the platform stage succeeded and no operation is pending, restart the Coolify container. In the administrator session on the VPS, run:

```bash
sudo -n docker restart coolify
```

Reload [http://127.0.0.1:18000](http://127.0.0.1:18000) and register the owner immediately. If the owner account already exists, use the normal sign-in page. See [Coolify’s first-registration instructions](https://coolify.io/docs/start-with-self-hosted) for the registration time limit.

<a id="systems-22"></a>

## Systems and checks in 2.2

**Follow the instructions for the installed version.** The v2.1.1 setup ZIP supports Ubuntu 24.04 amd64 only. Use the [v2.4.0 skill](agents.md) for all three systems.

On a fresh machine the wizard verifies the release and codename. The skill also checks the native package architecture before changing DNS. Stable requires the recorded and running systems to match. Do not change distributions in place.

If the agent reports `FAILED_HOST_UNITS`, keep your current session open. Check `systemctl --failed`, then `systemctl status` and `journalctl -u` for each affected unit. On [one Debian 13 image](https://github.com/smisla-net/solo-vps/blob/v2.4.0/reviews/v2.2-provider.md) the provider script still requested a DSA key after OpenSSH 10 removed support. Do not clear the failed state just to continue. Ask the provider for a corrected image or diagnose the fault with an administrator. Verify the host fingerprint in the console, a new login and a clean systemd state before retrying.

`CHECK_LOGROTATE` can flag an error before the first daily timer runs. On one fresh image, two files defined different rules for `/var/log/btmp`. When `logrotate` is installed, the agent checks its policy before creating a DNS record and again before downloading the source. The wizard and `make bootstrap` check it before configuring a new platform. Run the following diagnostic as root.

```bash
/usr/sbin/logrotate --debug --state /dev/null /etc/logrotate.conf
```

This leaves logs and rotation state unchanged. Determine which rules came from the package and agree on a fix with the administrator. Keep one verified rule per log. Require exit code 0 before retrying. Solo VPS leaves provider rules intact.

Debian requires an active `trixie-security` repository. Daily unattended APT updates are limited to that source. Automatic reboot is disabled. Move application data and databases separately. For recovery use the same OS release and the same Coolify version.

If the initial Docker installation on Debian stops midway, keep console access. Before retrying run `sudo dpkg --audit` and inspect `/var/log/apt/history.log` and `/var/log/dpkg.log`. The role stops on a partial set of Docker CE, CLI, containerd, Buildx and Compose. For an empty lab, starting with a fresh machine is simplest. On a host with data, preserve the data and have the administrator review the package state. Keep the Solo VPS logs and registration files in place.
