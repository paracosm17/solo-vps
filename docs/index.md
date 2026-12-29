# Solo VPS

<p data-solo-home>Set up Coolify on an Ubuntu VPS, add a deployment worker when you need one and give an AI agent a safe way to learn who manages each machine.</p>

<div class="intro-actions" markdown="span">[Quick Start](quick-start.md) [Commands](command-reference.md)</div>

A new panel records CPU and RAM history by default. [Check the charts, pair a sensor and set up S3 backups](charts.md).

## Pick your starting point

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

For your first Solo VPS installation, use a fresh VPS running **Ubuntu 26.04 LTS** (recommended) or **24.04 LTS**. Keep the provider console open until you have verified the new SSH login.

Choose the [setup wizard](setup.md) for prompts in the terminal, or follow the [manual steps](quick-start.md) to run each command yourself. Use just one method.

The experimental [setup agent](agents.md) and Coolify Stable require Ubuntu 24.04 amd64.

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
