# Guided setup on Ubuntu 24.04

An assisted run of the [setup wizard](../docs/setup.md) reached **Dashboard ready** on a fresh Ubuntu 24.04 VPS. This is controlled integration evidence (V3) for [`2e51e4a`](https://github.com/paracosm17/solo-vps/commit/2e51e4a5161cedf95346b5fc3b7be19841f4c645). The source stayed unchanged throughout installation. The owner created the account and signed in. An agent operated the installer and dashboard.

## Verified on the host

- A separate checkout matched the revision and source digest. Read-only preflight returned `COLLECT_INPUTS`. The privileged setup and apply stages completed.
- A new workstation SSH connection using the chosen administrator key proved passwordless sudo before hardening. A second fresh connection confirmed access after hardening. The effective SSH policy disabled direct root, password and keyboard-interactive login.
- The administrator session installed Coolify 4.7.10. First registration used a loopback SSH tunnel. After applying the proxy configuration in Coolify, the proxy kept its image identity and published only TCP 80 and 443. The raw management ports stayed on loopback.
- A separate client verified TLS and received HTTP 200 for the login page and health endpoint. The owner signed in at the HTTPS address.
- **In sync** initially described a working internal HTTP connection. After saving the HTTPS address in Sentinel configuration, the running 1.1.5 agent matched the reviewed image, used the exact configured HTTPS endpoint and had debug disabled. Coolify confirmed a new report.
- The wizard passed `verify-coolify`, `verify` and `audit`, then exited 0. The final audit reported `ok=96 changed=0 unreachable=0 failed=0`. All seven host controls passed. A new administrator session read `OPEN_DASHBOARD`, no pending stage and a saved verification result of `OK`.

## Remaining work

Coolify started Traefik 3.8.2 on this fresh installation. Its image identity differs from the reviewed 3.7.16 [upgrade manifest](../config/coolify-release.yml). The [version check](../scripts/operator_versions.py) requires a matching proxy identity before recommending a managed transition. Keep the working proxy in place pending separate qualification. This run did not register a published release or exercise an upgrade.

The initial audit checked the configured update policy. See the follow-up below for package and restart evidence. Off-site backups, recovery, application delivery, production migration and idempotent reapplication were outside this walkthrough. The [release gates](../docs/release-process.md) for a disposable Ubuntu 26.04 target and separate lifecycle checks remain open.

## Maintenance follow-up

The original account and application platform stayed in place. Before Ubuntu maintenance, the running Sentinel had changed to 1.1.10. Its API, health, HTTPS endpoint and disabled debug mode were confirmed. The original 1.1.5-only check correctly stopped. Independent Docker Hub reads for `docker.io/coollabsio/sentinel:1.1.10` matched the live image.

| Public OCI object | SHA-256 |
| --- | --- |
| Index | `e65a3d3eed064f7431fd51695b69485fb2d1eddda514621f9178fd598654ac6c` |
| Linux amd64 manifest | `aa5dfae3b5ed1d920c5791f03de8c506d9c09590d3c08b799355dc82733dc3b2` |
| Linux amd64 configuration | `2029ffc61d13758f7879caa56b91f7eb1e06132165528d20e7077106bc7e6df4` |

Only the read-only amd64 checks for Coolify 4.7.10 accept this alternative with a configured matching HTTPS endpoint. Upgrade preflight still uses the original contract. An isolated copy of the installation revision with the candidate verification files passed aggregate verification. The host audit passed. All packages selected by unattended upgrades installed successfully.

The first reboot activated the security kernel. A new key login, HTTPS, the Docker version and the six platform containers were verified. The aggregate check then detected inactive UFW. The systemd unit was masked despite a persistent enable flag and correct saved rules. Only the intended SSH and web ports listened on wildcard addresses. With an independent SSH session open, the operator verified both rule sets, unmasked and enabled the packaged service and confirmed fresh access. With the additional boot checks, verification passed 166 tasks and audit passed 98, both with zero changes. The repair used the equivalent system commands directly. The updated Ansible activation tasks still need a clean installation replay.

A second controlled reboot confirmed automatic UFW startup, independent key access, no failed systemd units, the same Docker and platform images, a healthy proxy and the reviewed Sentinel endpoint. An external client verified TLS and HTTP 200 on both the login page and the health endpoint. Coolify reported `in_sync` after startup. Neither reboot affected an application workload.

| Read-only check after the second boot | OK | Changed | Unreachable | Failed |
| --- | ---: | ---: | ---: | ---: |
| `verify-ssh` | 41 | 0 | 0 | 0 |
| `verify-coolify` | 57 | 0 | 0 | 0 |
| `verify` | 166 | 0 | 0 | 0 |
| `audit` | 98 | 0 | 0 | 0 |

These results cover the existing installation and the updated verification files. They do not establish a clean replay of the release, a provider-backed restore or an application migration.
