<h1 align="center">
  <a href="https://smisla.net/"><img src="docs/assets/brand/solo-vps-banner.en.svg" width="100%" alt="Solo VPS · Ubuntu and Coolify"></a>
</h1>

<p align="center">
  <a href="https://smisla.net/"><img src="docs/assets/brand/smisla-mark.svg" width="22" height="22" align="top" alt="">&nbsp;<strong>smisla.net</strong></a><br>
  <a href="README.md">Русский</a> &nbsp;·&nbsp; <strong>English</strong> &nbsp;·&nbsp; <a href="README.zh-CN.md">简体中文</a>
</p>

<p align="center"><strong>Set up an Ubuntu server and launch your first app in Coolify.</strong></p>

<p align="center">
  <a href="https://github.com/smisla-net/solo-vps/actions/workflows/repository-ci.yml"><img src="https://github.com/smisla-net/solo-vps/actions/workflows/repository-ci.yml/badge.svg?branch=main" alt="Repository CI"></a>
  <a href="https://docs.solo-vps.smisla.net/en/"><img src="https://img.shields.io/badge/docs-RU%20%2F%20EN%20%2F%20ZH-3273dc" alt="Documentation in English, Russian and Simplified Chinese"></a>
  <a href="https://docs.solo-vps.smisla.net/quick-start/"><img src="https://img.shields.io/badge/Ubuntu-26.04%20%7C%2024.04%20LTS-E95420?logo=ubuntu&amp;logoColor=white" alt="Ubuntu 26.04 LTS / Ubuntu 24.04 LTS"></a>
  <a href="config/coolify-release.yml"><img src="https://img.shields.io/badge/Coolify-4.7.10-6366f1?logo=docker&amp;logoColor=white" alt="Coolify 4.7.10"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-Personal%20%2B%20Apache--2.0-455a64" alt="Personal + Apache-2.0 license"></a>
</p>

<p align="center">
  <a href="https://docs.solo-vps.smisla.net/quick-start/"><strong>🚀&nbsp;Get&nbsp;started</strong></a><br>
  <a href="https://docs.solo-vps.smisla.net/en/">📚&nbsp;Documentation</a> ·
  <a href="https://github.com/smisla-net/solo-vps/issues">🐞&nbsp;Report&nbsp;a&nbsp;bug</a>
</p>

Use the HTTPS dashboard to run a ready-made service, deploy a Docker image or connect a GitHub Actions build.

**[Solo VPS v2.1.1](releases/v2.1.1.md)** · [Update the client across the GitHub move](docs/command-reference.md#github-owner) · [CPU and RAM charts](docs/charts.md) · [Show an agent what each server does](docs/orientation.md)

New panels keep 7 days of history at 10-second intervals. For a node without Docker, pin a service in Coolify with a protected page and charts in Logs. For backups, connect your own S3 storage and test a [restore](docs/charts.md#restore).

### 🧪 Try it without a server

Open the project directory on Linux. You’ll need system Python 3.12 or later and `python3-yaml`. The demo uses sample data and runs without credentials or a VPS.

```bash
bin/solo-vps agent --task worker
bin/solo-vps nodes demo | bin/solo-vps agent --result -
```

**What the demo shows**

In this example, Solo VPS finds a controller, a worker, an ingress and a planned machine across two groups. The agent flags the data as simulated and leaves live availability unknown.

<p align="center">
  <img src="docs/assets/brand/fleet-en.svg" width="100%" alt="Coolify manages primary, apps and future. The front gateway is recorded only in Solo VPS.">
</p>

After the second worker joins, three servers appear in Coolify. The gateway keeps its traffic role.

### 🧭 Choose your next step

| Your next step | Where to start |
| --- | --- |
| Work on an existing installation | Download the [operator skill](https://github.com/smisla-net/solo-vps/releases/download/v2.1.1/solo-vps-operator.zip) and [check its contents](docs/orientation.md). Give the agent one approved response. Keep SSH and Docker access separate. |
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
| VPS | Fresh **Ubuntu 26.04 LTS** (recommended) or **Ubuntu 24.04 LTS** with at least **2 vCPU, 2 GiB RAM and 30 GiB free disk**. Reserve additional capacity for your workloads |
| Access | Initial root SSH login, provider's recovery console and incoming TCP ports 22, 80 and 443 |
| Workstation | Windows PowerShell or Linux/WSL with SSH and SCP |
| Domain | Permission to update DNS records |

Choose **one** installation path. Both the manual guide and wizard in [v2.1.1](releases/v2.1.1.md) support both Ubuntu releases.

- **[Set up the VPS and Coolify](https://docs.solo-vps.smisla.net/quick-start/)** to work through the commands yourself. The guide includes the configuration and administrator-login check between stages.
- **[Use the wizard](docs/setup.md)** for prompts in two SSH sessions. Keep the provider console available. Register the first owner in your browser.

The manual route runs Make and Ansible on the VPS in this order. Follow the guide for account switches and checks between commands.

```text
make setup → make apply → make secure → make platform → make verify
```

**Base setup ends at the verified Coolify dashboard.** Add a service directly or [Deploy an application and enable CI/CD](https://docs.solo-vps.smisla.net/operations/first-app/) with GitHub Actions and GHCR. Deployment rollback restores an image. It does not undo database migrations or data changes.

### Maintenance and experimental features

On a registered Linux controller, run `bin/solo-vps next` from a verified v2.1.1 checkout. This reads the current state and last report. For an interrupted operation, preserve the journal and [inspect the reason](docs/agents.md) before retrying.

The default **Reviewed** channel installs [Coolify 4.7.10](config/coolify-release.yml). The experimental **setup skill and Coolify Stable require Ubuntu 24.04 amd64**. Use Stable only on disposable hosts. [Private VM tests](reviews/2026-12-17-solo-vps-test-lab.md) covered the 4.7.10 → 4.7.11 patch. After a cold move of a working 4.7.11 panel, check the [management recovery prerequisites](docs/move.md#recover-management-after-a-cold-move).

**In development.** The [2.2 branch](docs/setup.md#systems-22) passed agent setup, Coolify updates and recovery on private amd64 VMs running Ubuntu 24.04, Ubuntu 26.04 and Debian 13. Separate workers were tested on both Ubuntu releases. [Results and resource comparison](reviews/v2.2-acceptance.md). Follow the requirements for the release installed on your server.

For a new test VPS, [download the v2.1.1 skill](https://github.com/smisla-net/solo-vps/releases/download/v2.1.1/solo-vps-setup.zip), [verify it and prepare a private file](docs/agents.md). Share only the file path with the agent. A full `--apply` with public DNS remains unverified.

For a quick tour, use the [offline demo](experiments/topology/README.md) with sample data. To operate a deployment, start with the [Mini requirements](https://docs.solo-vps.smisla.net/mini/).

## Documentation

| Task | Guide |
| --- | --- |
| Manage deployments, variables and live logs | [Daily operations](https://docs.solo-vps.smisla.net/operations/operator-ui/) |
| Plan the next setup steps | [After basic setup](https://docs.solo-vps.smisla.net/operations/after-basic-setup/) |
| Back up a database or the server | [PostgreSQL](https://docs.solo-vps.smisla.net/operations/postgresql-backups/) · [Off-site backups](https://docs.solo-vps.smisla.net/operations/offsite-backups/) |
| Check what would survive a move | [Offline move inventory](docs/move.md) (preview) |
| Check existing infrastructure | [Observe existing hosts](docs/existing.md) |
| Compare installed, reviewed and upstream versions | [Catch up after missed releases](docs/operations/updates.md) (v2.1.1 CLI) |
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

You can install Solo VPS on your own servers and modify it privately for personal, noncommercial use. Keep author credits and mark your changes. For new original contributions, redistribution, client work and business use require separate written permission. The [personal license](LICENSE) applies only to additions after `946328835a`. Earlier [Apache-2.0](LICENSES/Apache-2.0.txt) rights remain intact. See the [license decision](docs/license-choice.md).
