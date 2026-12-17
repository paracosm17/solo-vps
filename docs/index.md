# Solo VPS

<p class="solo-home-intro" data-solo-home>Prepare one Ubuntu VPS with SSH, a firewall, Docker and Coolify. Manage your apps in the dashboard.</p>

## Start here

- [New server · Quick Start](quick-start.md)
- [Guided installation](setup.md)
- [Install with an agent](agents.md)
- [Check an existing server](operations/status-and-logs.md)
- [Catch up on missed updates](operations/updates.md)
- [Move while the server still works](move.md)
- [Recover a lost server](disaster-recovery.md)

In **v0.4.0** the wizard supports Ubuntu 26.04 LTS and 24.04 LTS. Private VM checks covered repeat runs and same-release recovery. The experimental [setup skill](agents.md) and [Coolify Stable](operations/updates.md) require Ubuntu 24.04 amd64.

For your first Solo VPS installation, follow Quick Start until the dashboard works over HTTPS and verification passes. You do not need to read the architecture or internal implementation first.

## Components

Solo VPS uses these components:

| Choice | Purpose |
| --- | --- |
| **Ubuntu 26.04 / 24.04 LTS + Ansible** | Server baseline for v0.4.0 |
| **SSH hardening + UFW + security updates** | A practical host-security baseline |
| **Docker + Coolify** | Containers plus a UI for deployments, domains, HTTPS, variables, databases and live logs |
| **GitHub Actions + GHCR** | Test, build and deploy applications from Git pushes |
| **SOPS + age** | Encrypted infrastructure and recovery secrets |
| **restic, external monitoring and Grafana Cloud** | Optional off-site recovery, outage alerts, retained logs and host metrics |

The setup runs on one VPS. Recovery has its own documented procedure.

## Installation path

The supported first-run path is intentionally small:

<div class="solo-command-path"><code>make setup</code><span>→</span><code>make apply</code><span>→</span><code>make secure</code><span>→</span><code>make platform</code><span>→</span><code>make verify</code></div>

The [Quick Start](quick-start.md) explains where each command runs, what it changes, and what successful output looks like.

## Responsibility boundaries

| Area | Owner |
| --- | --- |
| Ubuntu host baseline, SSH, firewall, Docker | **Solo VPS** |
| Application deployment and runtime configuration | **Coolify** |
| CI builds and image publishing | **GitHub Actions / GHCR** |
| Off-site storage and third-party accounts | **You** |
| Recovery procedure | **Solo VPS docs + your off-site credentials/backups** |

## Common tasks

**Choose a task:**

1. [Set up the VPS and Coolify](quick-start.md).
2. [Deploy an application and enable CI/CD](operations/first-app.md).
3. [Add retained logs](operations/observability.md) if you need them.
4. [Back up and restore PostgreSQL](operations/postgresql-backups.md) if you use a database.
5. [Set up external uptime monitoring](operations/external-uptime.md).
6. [Move backups off the VPS](operations/offsite-backups.md).
7. [Add VPS metrics](operations/metrics.md) if you want to watch resource use.

Choose chapters 3–7 to fit your application. [After basic setup](operations/after-basic-setup.md) explains their order and dependencies.

**Find a specific task:**

- Something fails before installation: [Preflight & doctor](preflight.md).
- Find deployments, variables or current logs: [Daily operations](operations/operator-ui.md).
- Check host status and bounded logs: [Status & logs](operations/status-and-logs.md).
- Handle an incident or planned maintenance: [Failures and maintenance](operations/incidents-and-maintenance.md).
- Replace a lost VPS: [Lost VPS recovery](disaster-recovery.md).
- An update is available: [Update Solo VPS, Coolify and Traefik](operations/updates.md), with [detailed component procedures](upgrades.md).
- Find an exact command or system boundary: [Command reference](command-reference.md) and [Architecture](architecture.md).
