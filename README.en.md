<h1 align="center">
  <a href="https://smisla.net/"><img src="docs/assets/brand/solo-vps-banner.en.svg" width="100%" alt="Solo VPS · Debian, Ubuntu and Coolify"></a>
</h1>

<p align="center">
  <a href="https://smisla.net/"><img src="docs/assets/brand/smisla-mark.svg" width="22" height="22" align="top" alt="">&nbsp;<strong>smisla.net</strong></a><br>
  <a href="README.md">Русский</a> &nbsp;·&nbsp; <strong>English</strong> &nbsp;·&nbsp; <a href="README.zh-CN.md">简体中文</a>
</p>

<p align="center"><strong>From a fresh VPS to Coolify over HTTPS. Deploy apps, plan updates and rehearse recovery.</strong></p>

<p align="center">
  <a href="https://github.com/smisla-net/solo-vps/actions/workflows/repository-ci.yml"><img src="https://github.com/smisla-net/solo-vps/actions/workflows/repository-ci.yml/badge.svg?branch=main" alt="Repository CI"></a>
  <a href="https://docs.solo-vps.smisla.net/en/"><img src="https://img.shields.io/badge/docs-RU%20%2F%20EN%20%2F%20ZH-3273dc" alt="Documentation in English, Russian and Simplified Chinese"></a>
  <a href="config/coolify-release.yml"><img src="https://img.shields.io/badge/Coolify-4.7.10-6366f1?logo=docker&amp;logoColor=white" alt="Coolify 4.7.10"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache--2.0-455a64" alt="Apache-2.0 license"></a>
</p>

<p align="center">
  <a href="https://docs.solo-vps.smisla.net/quick-start/"><strong>🚀&nbsp;Get&nbsp;started</strong></a><br>
  <a href="https://docs.solo-vps.smisla.net/en/">📚&nbsp;Documentation</a> ·
  <a href="https://github.com/smisla-net/solo-vps/issues">🐞&nbsp;Report&nbsp;a&nbsp;bug</a>
</p>

Solo VPS sets up SSH, a firewall, Docker and Coolify on your server. Deploy from GitHub Actions or a prebuilt image. If an operation stops, an agent can read the saved result, explain what happened and suggest the next step offline.

**[Is Solo VPS a good fit?](docs/fit.md)** · [Machine-readable facts](docs/solo-vps.json) · [Apache-2.0 license](LICENSE)

**[Solo VPS v2.4.0](releases/v2.4.0.md)** · [Update the client across the GitHub move](docs/command-reference.md#github-owner) · [CPU and RAM charts](docs/charts.md) · [Show an agent what each server does](docs/orientation.md)

**[One Coolify panel, separate ingress and multiple application servers](docs/regional.md)** · Regional placement is experimental. Call `solo_cluster` for CPU, RAM and disk readings. Give `solo_plan` a region or node. The profile checks the destination, Docker network and declared backup region. A private SSH link reaches servers behind NAT. A single VPS remains the default. [Checks and limits](reviews/v2.4-acceptance.md).

**“Run my bot.”** [Solo MCP](docs/mcp.md) lets an agent check Coolify, select one project and show exactly which image will run where. The owner signs the plan. After launch the agent checks the job and running container. A polling bot needs no public hostname or inbound port. [Connect across NAT](docs/nat-link.md) · [What we tested](reviews/v2.3-acceptance.md)

New panels sample every 10 seconds and retain 7 days of history. Older samples were a minute apart in our [Debian test](reviews/v2.2-provider.md). For a node without Docker, pin a service in Coolify with a protected page and charts in Logs. For backups, connect your own S3 storage and test a [restore](docs/charts.md#restore).

### 🧪 Try it without a server

Open the project directory on Linux. You’ll need system Python 3.12 or later and `python3-yaml`. The demo uses sample data and runs without credentials or a VPS.

```bash
bin/solo-vps mcp start --goal poll
bin/solo-vps agent --task worker
bin/solo-vps nodes demo | bin/solo-vps agent --result -
```

**What the demo shows**

In this example, Solo VPS finds a controller, a worker, an ingress and a planned machine across two groups. The agent flags the data as simulated and leaves live availability unknown.

<p align="center">
  <img src="docs/assets/brand/fleet-en.svg" width="100%" alt="Coolify manages primary, apps and future. The front gateway is recorded only in Solo VPS.">
</p>

After the second worker joins, three servers appear in Coolify. The gateway keeps its traffic role.

### 📊 What we measured

**20 min 58 s to a dashboard over public HTTPS** on a [fresh Debian 13 VPS](reviews/v2.2-provider.md) with 2 vCPU and 4 GiB RAM. DNS preparation and the repair of a host key generator in the provider image were separate. We signed in again after reboot. Repeating `make platform` left all six containers running without a restart. We transferred commit `2966ce9` over SSH. The timing excludes downloading a release from GitHub.

A separate comparison verified **5,400 HTTPS responses**. Each OS ran on one VM with 4 vCPUs, 3 GiB RAM and the same images for eight containers. The table shows medians across three two-minute windows at five requests per second.

| OS | RAM, MiB | CPU, % | Disk, MiB | p95, ms |
| --- | ---: | ---: | ---: | ---: |
| Ubuntu 26.04 | 1084.7 | 7.889 | 4863.7 | 89.86 |
| Ubuntu 24.04 | 1032 | 6.229 | 4607.4 | 71.8 |
| Debian 13 | 1100.1 | 3.552 | 3800.3 | 50.08 |

Each request verified 32 bytes over a new TLS connection without a database query. RAM and disk cover the whole VM. Physical host load varied. [Method, data and command to reproduce the table](reviews/v2.2-acceptance.md).

### 🧭 Choose your next step

| Your next step | Where to start |
| --- | --- |
| Work on an existing installation | Download the [operator skill](https://github.com/smisla-net/solo-vps/releases/download/v2.4.0/solo-vps-operator.zip) and [check its contents](docs/orientation.md). Give the agent one approved response. Keep SSH and Docker access separate. |
| Add capacity | Check the [registry](docs/nodes.md), [prepare a worker](docs/workers.md) and [compare hosts](docs/advisor.md). |
| Move an application | Review [Portable requirements](docs/portable.md), including the database, files, single writer and downtime. |
| Authorize maintenance | [Plan one change](docs/maintenance.md), then [sign one eligible security transaction](docs/delegation.md) if an agent will run it. |
| Prepare for a failure | Choose the [recovery procedure](docs/disaster-recovery.md) for your profile. A [private rebuild](docs/rebuild.md) keeps the replacement isolated. |

## Features

- **Prepare the server.** Create an administrator, test key-based login and then restrict SSH. Ansible configures the firewall, security updates and Docker.
- **Ship a release.** Run tests and build an image outside the VPS. Use Coolify to manage domains, runtime variables, databases and live logs.
- **Check a change.** Inspect host status, compare versions and read the last operation report before taking the next step.
- **Practise recovery.** Restore PostgreSQL into an empty test database, check uploaded files and rehearse a move while the original VPS is still available.

## How it works

<p align="center">
  <img src="docs/assets/brand/delivery-flow.en.svg" width="100%" alt="GitHub Actions builds an image, GHCR stores it and Coolify deploys it">
</p>

Start with **one application VPS**. Solo VPS configures it and Coolify runs your applications. If you need a second deployment host, follow the [worker guide](docs/workers.md) to connect it to the same panel. With automatic delivery enabled, a push to the application's `main` branch starts the workflow above. Backups and monitoring are optional. Before accepting important data, keep independent recovery credentials and test your backups.

## Quick Start

| Prepare | Requirements |
| --- | --- |
| VPS | Fresh **Ubuntu 26.04 LTS** (recommended), **Ubuntu 24.04 LTS** or **Debian 13** on amd64. Public IPv4. At least **2 vCPU, 2 GiB RAM and 30 GiB free disk**. Reserve additional capacity for your workloads |
| Access | Initial root SSH login, provider's recovery console and incoming TCP ports 22, 80 and 443 |
| Workstation | Windows PowerShell or Linux/WSL with SSH and SCP |
| Domain | Permission to update DNS records |

Choose **one** installation path. [v2.4.0](releases/v2.4.0.md) supports all three methods on the systems listed above.

- **[Set up the VPS and Coolify](https://docs.solo-vps.smisla.net/quick-start/)** to work through the commands yourself. The guide includes the configuration and administrator-login check between stages.
- **[Use the wizard](docs/setup.md)** for prompts in two SSH sessions. Keep the provider console available. Register the first owner in your browser.
- **[Install with an agent](docs/agents.md)** on Linux or WSL. Verify the [v2.4.0 skill ZIP](https://github.com/smisla-net/solo-vps/releases/download/v2.4.0/solo-vps-setup.zip), prepare a private file on your workstation and share only its path.

For agent-managed package updates or server recovery with `rebuild`, choose the wizard or setup skill. Both record the guided history these operations require. The manual Make path does not create that history.

The manual route runs Make and Ansible on the VPS in this order. Follow the guide for account switches and checks between commands.

```text
make setup → make apply → make secure → make platform → make verify
```

**Base setup ends at the verified Coolify dashboard.** Add a service directly or [Deploy an application and enable CI/CD](https://docs.solo-vps.smisla.net/operations/first-app/) with GitHub Actions and GHCR. Deployment rollback restores an image. It does not undo database migrations or data changes.

### Maintenance and experimental features

On a registered Linux controller, run `bin/solo-vps next` from a verified v2.4.0 checkout. This reads the current state and last report. For an interrupted operation, preserve the journal and [inspect the reason](docs/agents.md) before retrying.

The default **Reviewed** channel installs [Coolify 4.7.10](config/coolify-release.yml). The experimental **setup skill and Coolify Stable are available on all three amd64 systems**. Use Stable only on disposable hosts. [Private VM tests](reviews/v2.2-acceptance.md) covered 4.7.10 → 4.7.11 → 4.7.13 with recovery between upgrades.

For an existing installation, check the [profile limits](docs/setup.md#systems-22). Finish pending operations with their original version. If you have moved a working panel, check the [management recovery prerequisites](docs/move.md#recover-management-after-a-cold-move).

For a quick tour, use the [offline demo](experiments/topology/README.md) with sample data. To operate a deployment, start with the [Mini requirements](https://docs.solo-vps.smisla.net/mini/).

## Documentation

| Task | Guide |
| --- | --- |
| Manage deployments, variables and live logs | [Daily operations](https://docs.solo-vps.smisla.net/operations/operator-ui/) |
| Plan the next setup steps | [After basic setup](https://docs.solo-vps.smisla.net/operations/after-basic-setup/) |
| Back up a database or the server | [PostgreSQL](https://docs.solo-vps.smisla.net/operations/postgresql-backups/) · [Off-site backups](https://docs.solo-vps.smisla.net/operations/offsite-backups/) |
| Check what would survive a move | [Offline move inventory](docs/move.md) (preview) |
| Check existing infrastructure | [Observe existing hosts](docs/existing.md) |
| Compare installed, reviewed and upstream versions | [Catch up after missed releases](docs/operations/updates.md) (v2.4.0 CLI) |
| Add alerts, log history or metrics | [Uptime](https://docs.solo-vps.smisla.net/operations/external-uptime/) · [Logs](https://docs.solo-vps.smisla.net/operations/observability/) · [Metrics](https://docs.solo-vps.smisla.net/operations/metrics/) |
| Update or recover an installation | [How to update](https://docs.solo-vps.smisla.net/operations/updates/) · [Lost VPS recovery](https://docs.solo-vps.smisla.net/disaster-recovery/) |
| Look up a command | [Command reference](https://docs.solo-vps.smisla.net/command-reference/) |

The [detailed upgrade reference](https://docs.solo-vps.smisla.net/upgrades/) covers component checks and recovery boundaries.

## Repository map

Start in [`bin/solo-vps`](bin/solo-vps) for the CLI. `scripts/` implements the workflows, `ansible/` configures hosts and `config/` holds examples and version pins. `docs/` contains user guides, `tests/` the automated checks and `reviews/` the results from each release.

To check the documentation from a clean checkout with Make and Python, run `make validate-readme-contract`. For the wider source suite, follow the [contributor instructions](CONTRIBUTING.md).

## Contributing and support

Bug reports, documentation corrections and focused improvements are welcome. Start with [`CONTRIBUTING.md`](CONTRIBUTING.md). Report security issues privately using the process in [`SECURITY.md`](SECURITY.md).

[Build the documentation locally](docs/documentation-site.md).

<details>
<summary>🛠️ Project design and development</summary>

- [Architecture](docs/architecture.md) and [product boundaries](PROJECT_PASSPORT.md).
- [Roadmap and validation evidence](ROADMAP.md).
- [Changelog](CHANGELOG.md) and [release process](docs/release-process.md).
- [Documentation writing guide](.github/DOCUMENTATION.md).

</details>

## License

Use Solo VPS for your own projects or for clients, charge for setup and keep your own changes private. When redistributing, include [Apache-2.0](LICENSE), retain applicable notices and mark the files you changed. Third-party components keep their own terms.

An [additional grant](LICENSES/Solo-VPS-grant.md) covers the author’s changes in `v1.7.0` through `v2.1.1` from 1 January 2027. [How the license works](docs/license-choice.md) · [License copy](LICENSES/Apache-2.0.txt)
