<p align="center">
  <img src="docs/assets/brand/solo-vps-mark.svg" width="72" height="72" alt="">
</p>
<h1 align="center">Solo VPS</h1>
<p align="center"><strong>One VPS, ready for your apps and self-hosted services.</strong></p>
<p align="center">
  <a href="https://github.com/paracosm17/solo-vps/actions/workflows/repository-ci.yml"><img src="https://github.com/paracosm17/solo-vps/actions/workflows/repository-ci.yml/badge.svg?branch=main" alt="Repository CI"></a>
  <a href="https://paracosm17.github.io/solo-vps/"><img src="https://img.shields.io/badge/docs-EN%20%2F%20RU%20%2F%20ZH-3273dc" alt="Documentation in English, Russian and Simplified Chinese"></a>
  <a href="https://paracosm17.github.io/solo-vps/quick-start/"><img src="https://img.shields.io/badge/Ubuntu-26.04%20%7C%2024.04%20LTS-E95420?logo=ubuntu&amp;logoColor=white" alt="Ubuntu 26.04 LTS / Ubuntu 24.04 LTS"></a>
  <a href="config/coolify-release.yml"><img src="https://img.shields.io/badge/Coolify-4.7.10-6366f1?logo=docker&amp;logoColor=white" alt="Coolify 4.7.10"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache--2.0-2ea44f" alt="Apache-2.0 license"></a>
</p>

<p align="center">
  <a href="https://paracosm17.github.io/solo-vps/quick-start/"><strong>Get started</strong></a> ·
  <a href="https://paracosm17.github.io/solo-vps/">Documentation</a> ·
  <a href="https://github.com/paracosm17/solo-vps/issues">Report a bug</a> ·
  <a href="README.ru.md">Русский</a> ·
  <a href="README.zh.md">简体中文</a>
</p>

Solo VPS takes a clean Ubuntu server to a verified Coolify dashboard over HTTPS. Use the dashboard to run a ready-made service, deploy an image or connect your own application to GitHub Actions.

## Features

- **Prepare the server.** Create an administrator, test key-based login and then restrict SSH. Ansible configures the firewall, security updates and Docker.
- **Ship a release.** Run tests and build an image outside the VPS. Use Coolify to manage domains, runtime variables, databases and live logs.
- **Check a change.** Inspect host status, compare versions and read the last operation report before taking the next step.
- **Practise recovery.** Restore PostgreSQL into an empty test database, check uploaded files and rehearse a move while the original VPS is still available.

## How it works

![GitHub Actions builds an image, GHCR stores it and Coolify deploys it](docs/assets/brand/delivery-flow.svg)

The maintained setup uses **one application VPS**. Solo VPS configures the host. Coolify runs your applications. With automatic delivery enabled, a push to the application's `main` branch starts the workflow above. Backups and monitoring are optional. Before accepting important data, keep independent recovery credentials and test your backups.

## Quick Start

| Prepare | Requirements |
| --- | --- |
| VPS | Fresh **Ubuntu 26.04 LTS** (recommended) or **Ubuntu 24.04 LTS** with at least **2 vCPU, 2 GiB RAM and 30 GiB free disk**. Reserve additional capacity for your workloads |
| Access | Initial root SSH login, provider's recovery console and incoming TCP ports 22, 80 and 443 |
| Workstation | Windows PowerShell or Linux/WSL with SSH and SCP |
| Domain | Permission to update DNS records |

Choose **one** installation path. Both the manual guide and wizard in [v0.6.0](releases/v0.6.0.md) support both Ubuntu releases.

- **[Set up the VPS and Coolify](https://paracosm17.github.io/solo-vps/quick-start/)** to work through the commands yourself. The guide includes the configuration and administrator-login check between stages.
- **[Use the wizard](docs/setup.md)** for prompts in two SSH sessions. Keep the provider console available. Register the first owner in your browser.

The manual route runs Make and Ansible on the VPS in this order. Follow the guide for account switches and checks between commands.

```text
make setup → make apply → make secure → make platform → make verify
```

**Base setup ends at the verified Coolify dashboard.** Add a service directly or [Deploy an application and enable CI/CD](https://paracosm17.github.io/solo-vps/operations/first-app/) with GitHub Actions and GHCR. Deployment rollback restores an image. It does not undo database migrations or data changes.

### Maintenance and experimental features

On a registered Linux controller, run `bin/solo-vps next` from a verified v0.6.0 checkout. This reads the current state and last report. For an interrupted operation, preserve the journal and [inspect the reason](docs/agents.md) before retrying.

The default **Reviewed** channel installs [Coolify 4.7.10](config/coolify-release.yml). The experimental **setup skill and Coolify Stable require Ubuntu 24.04 amd64**. Use Stable only on disposable hosts. [Private VM tests](reviews/2026-12-17-solo-vps-test-lab.md) covered the 4.7.10 → 4.7.11 patch. After a cold move of a working 4.7.11 panel, check the [management recovery prerequisites](docs/move.md#recover-management-after-a-cold-move).

For a new test VPS, [download the v0.6.0 skill](https://github.com/paracosm17/solo-vps/releases/download/v0.6.0/solo-vps-setup.zip), [verify it and prepare a private file](docs/agents.md). Share only the file path with the agent. A full `--apply` with public DNS remains unverified.

**Try the [topology lab](experiments/topology/README.md).** Preview a separate HTTPS entry point and one application server with a sample JSON file. The offline planner needs no server or credentials. The supported installation still manages one VPS.

## Documentation

| Task | Guide |
| --- | --- |
| Manage deployments, variables and live logs | [Daily operations](https://paracosm17.github.io/solo-vps/operations/operator-ui/) |
| Plan the next setup steps | [After basic setup](https://paracosm17.github.io/solo-vps/operations/after-basic-setup/) |
| Back up a database or the server | [PostgreSQL](https://paracosm17.github.io/solo-vps/operations/postgresql-backups/) · [Off-site backups](https://paracosm17.github.io/solo-vps/operations/offsite-backups/) |
| Check what would survive a move | [Offline move inventory](docs/move.md) (preview) |
| Compare installed, reviewed and upstream versions | [Catch up after missed releases](docs/operations/updates.md) (v0.6.0 CLI) |
| Add alerts, log history or metrics | [Uptime](https://paracosm17.github.io/solo-vps/operations/external-uptime/) · [Logs](https://paracosm17.github.io/solo-vps/operations/observability/) · [Metrics](https://paracosm17.github.io/solo-vps/operations/metrics/) |
| Update or recover an installation | [How to update](https://paracosm17.github.io/solo-vps/operations/updates/) · [Lost VPS recovery](https://paracosm17.github.io/solo-vps/disaster-recovery/) |
| Look up a command | [Command reference](https://paracosm17.github.io/solo-vps/command-reference/) |

The [detailed upgrade reference](https://paracosm17.github.io/solo-vps/upgrades/) covers component checks and recovery boundaries.

## Contributing and support

Bug reports, documentation corrections and focused improvements are welcome. Start with [`CONTRIBUTING.md`](CONTRIBUTING.md). Report security issues privately using the process in [`SECURITY.md`](SECURITY.md).

[Build the documentation locally](docs/documentation-site.md).

<details>
<summary>Project design and development</summary>

- [Architecture](docs/architecture.md) and [product boundaries](PROJECT_PASSPORT.md).
- [Roadmap and validation evidence](ROADMAP.md).
- [Changelog](CHANGELOG.md) and [release process](docs/release-process.md).
- [Documentation writing guide](.github/DOCUMENTATION.md).

</details>

## License

[Apache License 2.0](LICENSE). See the [license decision](docs/license-choice.md) for the project's contribution terms.
