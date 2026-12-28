# Solo VPS

<p data-solo-home>Solo VPS sets up Docker and Coolify on one Ubuntu server. From the Coolify dashboard you can deploy applications, create databases and connect domains over HTTPS.</p>

<div class="intro-actions" markdown="span">[Quick start](quick-start.md) [Commands](command-reference.md)</div>

Use **[Mini](mini.md)** for one application VPS and a separate HTTPS ingress on Ubuntu 24.04 amd64. A trusted executor can run an approved plan. The default installation remains single.

Already have your own ingress and backups? [Compare an existing installation](existing.md) using the offline demo.

Need more capacity? [Prepare a dedicated worker](workers.md) on a private network, then use the experimental [server inventory](nodes.md) to register it in Coolify 4.7.13. The gateway keeps its own role.

If both hosts are ready, [move a compatible service](portable.md) in a maintenance window. Compare the database and uploads before choosing which instance may write.

Before changing the panel, Docker or Ubuntu, [review one maintenance step](maintenance.md). The administrator can separately select a compatible staged release.

[Rehearse restoring a host](rebuild.md) on a specially prepared, isolated replacement with no registered users. Check Coolify, Portable databases and uploads before a separate traffic decision.

Have a reviewed security update? [Delegate a single installation](delegation.md). Sign the exact package plan offline. An agent can start that job and read its receipt with two restricted commands.

[Compare placements](advisor.md) before moving an application. Run `bin/solo-vps advisor demo` for a private example that includes the cost of keeping the original host.

Lost a response? [Read an existing receipt](receipts.md) without giving the agent server access.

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
