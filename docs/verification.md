# Verify the managed platform

Run from the active controller checkout after setup, a platform change, or recovery:

```bash
make verify
```

Verification starts with local controller and target preflight. It checks the base system, administrator, firewall, security updates and Docker. It then checks the completed managed SSH and Coolify phases and prints a platform summary. On a new installation, complete HTTPS and Sentinel onboarding before expecting the final Coolify checks to pass.

## Narrow down a failure

| Suspected area | Read-only check |
| --- | --- |
| Controller, inventory, privilege or connection | `make doctor` |
| Hardened OpenSSH policy | `make verify-ssh` |
| UFW rules, listeners and persistent activation | `make verify-firewall` |
| APT timers and unattended update policy | `make verify-updates` |
| Docker host packages, version and configuration | `make verify-docker` |
| Coolify integration, health and private ports | `make verify-coolify` |
| Security controls and exposure | `make audit` |

Start with the first failing task. Compare the target address, login and active state reported by `make paths` before investigating a configuration mismatch. Follow the relevant [command reference](command-reference.md) or recovery guide if a managed operation is unfinished.

## Verify what users depend on

Open the public dashboard and application from outside the server. Check the application’s documented health endpoint and confirm that the expected version is serving traffic. Check [external uptime alerts](operations/external-uptime.md) and [backup and restore](backups-restic.md) independently if configured. Host verification shows managed state. Those checks establish whether external requests, alerts, and recovery actually work.
