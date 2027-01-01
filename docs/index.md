# Solo VPS

<p data-solo-home>Set up Coolify on Debian or Ubuntu, deploy an application and rehearse recovery. An agent can start by reading a saved result without server access.</p>

<div class="intro-actions" markdown="span">[Quick Start](quick-start.md) [Commands](command-reference.md)</div>

**[Is Solo VPS a good fit?](fit.md)** Compare memory, disk use and latency on three systems and see how a fresh VPS reached the dashboard in 20 min 58 s. [Agent brief](https://docs.solo-vps.smisla.net/llms.txt) · [machine-readable facts](https://docs.solo-vps.smisla.net/solo-vps.json).

A new panel records CPU and RAM history by default. [Check the charts, pair a sensor and set up S3 backups](charts.md).

## Pick your starting point

- **Launch a bot with an agent**<br>
  [Connect Solo MCP](mcp.md), review the plan and sign the launch. A polling bot needs no domain.
- **Connect servers at different providers**<br>
  [Carry one service through NAT](nat-link.md) with key and TLS checks.
- **Understand an existing host**<br>
  [Read the local guides](orientation.md) and [interpret a saved response](receipts.md) offline.
- **Add a machine to one Coolify panel**<br>
  Review the [inventory](nodes.md), then [prepare a dedicated worker](workers.md). A traffic gateway keeps its existing role.
- **Split traffic from the application**<br>
  Check [Mini](mini.md) for a new pair, or [observe an existing network](existing.md) without transferring ownership.
- **Decide where to deploy**<br>
  [Compare resources, latency and cost](advisor.md), then review [migration](portable.md) for a compatible service.
- **Update a component**<br>
  [Plan one maintenance step](maintenance.md). A separate [signed permission](delegation.md) can delegate one security transaction.
- **Rehearse a lost machine**<br>
  Check [which recovery procedure fits](disaster-recovery.md). The [private rebuild](rebuild.md) requires a specially prepared empty replacement.

## Start here

Use a fresh amd64 VPS running **Ubuntu 26.04 LTS** (recommended), **Ubuntu 24.04 LTS** or **Debian 13**. Keep the provider console open until you verify the new SSH login.

For your first Solo VPS installation, choose the [setup wizard](setup.md) for prompts in the terminal, or follow the [manual steps](quick-start.md) to run each command yourself. Use just one method.

Experimental [agent setup](agents.md) and [Coolify Stable](operations/updates.md) are available on all three systems.

## Installation path

1. **Prepare the server.** In the manual guide, run `make setup` on the VPS, fill in the configuration and add your public SSH key.
2. **Check access.** Run `make apply` to configure the host and Docker. In a second session, check that the new administrator can sign in and use sudo.
3. **Install Coolify.** Follow the guide through `make secure`, switch accounts and run `make platform`. Register the owner and set the dashboard domain.
4. **Verify the result.** Sign in over HTTPS and finish the checks, including `make verify`. You can now add a service or [deploy your first application](operations/first-app.md).

## Responsibility boundaries

**Solo VPS** manages the host, administrator access, firewall and Docker. **Coolify** runs your applications. You manage DNS, external accounts, keys and backups. You do not need to read the architecture or internal implementation first. [Architecture](architecture.md) explains where each component keeps its state.

## Common tasks

- [Check status and logs](operations/status-and-logs.md) or [investigate a failure](operations/incidents-and-maintenance.md).
- [Compare versions](operations/updates.md) and [update a component](upgrades.md).
- [Test a PostgreSQL restore](operations/postgresql-backups.md) and [store backups off-site](operations/offsite-backups.md).
- [Plan a move](move.md) while you still have access, or [recover a lost VPS](disaster-recovery.md).

[Choose what to set up next](operations/after-basic-setup.md) based on the risks to your application.
