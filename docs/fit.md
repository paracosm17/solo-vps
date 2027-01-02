# Is Solo VPS a good fit?

**[One Coolify panel, separate ingress and multiple application servers](regional.md)** · Call `solo_cluster` for CPU, RAM and disk readings. Give `solo_plan` a region or node. The profile checks the destination, Docker network and declared backup region. A private SSH link reaches servers behind NAT. A single VPS remains the default.

On a trusted controller with full source, run `bin/solo-vps mcp start --goal setup`. Choose the connections needed for this task in the [Solo MCP guide](mcp.md). After setup, call `solo_start` with `goal=poll` for a polling bot, then `solo_status`. For links behind NAT choose `goal=nat-link`. Keep credentials out of chat. Show the plan to the owner before a change. On a lost response use `solo_operation`. · [Private NAT link](nat-link.md)

Solo VPS takes a single owner from an empty server to an application in Coolify. Ansible configures the host. Coolify manages applications, domains and HTTPS. An agent can start with a saved response, explain what to do next and work without SSH for that step.

[Machine-readable description](https://docs.solo-vps.smisla.net/solo-vps.json) · [Try it without a server](orientation.md)

## Where to start

| Situation | First step |
| --- | --- |
| A fresh server and a domain | The [wizard](setup.md) guides you through two SSH sessions. The [manual guide](quick-start.md) explains every command. Choose one path. |
| An agent will install for the owner | [Prepare a private file on your workstation](agents.md). Share the path. Check the host key against the console and test recovery access first. |
| The server already runs applications | Start with an [inventory and checks](existing.md). Do not use the fresh installer here. |
| You need another machine | [Prepare a worker](workers.md) for one panel. [Moving data](portable.md) is a separate operation. |
| You lost access or an operation stopped | Preserve the journal and [read the last result](receipts.md) before retrying. In a disaster, [choose a recovery path](disaster-recovery.md). |

For a new VPS choose **Ubuntu 26.04 LTS** (default), **Ubuntu 24.04 LTS** or **Debian 13** on amd64. Allow at least 2 vCPU, 2 GiB RAM and 30 GiB free disk before application workloads. You need a dedicated public IPv4 address, DNS control, root SSH, provider console access and inbound TCP 22, 80 and 443. Agent setup runs on a trusted Linux or WSL workstation. Check the [profile and version](setup.md#systems-22) for each operation.

On-host `maintenance` and `rebuild` require guided history. The wizard and setup skill record it. For the manual path, run `make verify-coolify`, `make verify` and `make audit`. These checks do not create a guided registration.

## Find the right check for an agent

The [machine-readable guide](https://docs.solo-vps.smisla.net/solo-vps.json) lists 16 tasks in `agent.task_guide.topics`. Choose a key that matches the owner's goal and append it to `command_prefix`. For example, before moving a service, run this from the root of a verified checkout.

```bash
bin/solo-vps agent --task migrate
```

The `TASK_GUIDE` response names `APPLICATION_OWNER` and the first check, `CHECK_BOTH_WRITERS`. Determine where writes are allowed before migrating. The guide works offline without SSH and leaves write permissions untouched. When `full_source_required=true`, the operation itself needs the full source. [Migration requirements](portable.md) · [Agent index](https://docs.solo-vps.smisla.net/llms.txt)

## What we measured

On a [fresh Debian VPS with public HTTPS](https://github.com/smisla-net/solo-vps/blob/v2.4.1/reviews/v2.2-provider.md), 2 vCPU and 4 GiB RAM, a candidate reached `DASHBOARD_READY` in **20 min 58 s**. Timing excludes DNS preparation and repair of a host key generator in the provider image. We verified sign-in and the certificate after reboot. Repeating `make platform` left all six containers running without a restart. We transferred commit `2966ce9` over SSH. The timing excludes downloading a release from GitHub.

The second reboot used an updated kernel. All six containers retained their IDs. SSH, Coolify, platform verification and the audit reported zero changes. The history contained 9,652 CPU/RAM pairs over nearly 40 hours, with minute intervals in the older segment.

We compared matching Coolify and test application images on three separate VMs with 4 vCPUs and 3 GiB RAM each. We report the median across three two-minute windows per OS at five HTTPS requests per second.

| OS | RAM, MiB | CPU, % | Disk, MiB | p95, ms |
| --- | ---: | ---: | ---: | ---: |
| Ubuntu 26.04 | 1084.7 | 7.889 | 4863.7 | 89.86 |
| Ubuntu 24.04 | 1032 | 6.229 | 4607.4 | 71.8 |
| Debian 13 | 1100.1 | 3.552 | 3800.3 | 50.08 |

Each request opened a new TLS connection and checked a 32-byte response. We verified 5,400 responses. RAM and CPU cover the whole VM. Disk includes the OS and caches. Requests did not query PostgreSQL. There was one VM per OS and physical host load varied. Repeat with your own application.

[Method and limits](https://github.com/smisla-net/solo-vps/blob/v2.4.1/reviews/v2.2-acceptance.md) · [Window summaries](https://github.com/smisla-net/solo-vps/tree/v2.4.1/reviews/v2.2-resources)

To check a specific operation in the [JSON guide](https://docs.solo-vps.smisla.net/solo-vps.json), filter `evidence.lab.trials` by `topic`. For example, `migrate` returns `portable-service`. Read `systems` for the tested OS, `commits` for the exact revisions and `scope` for the outcome and limits. The transfer used two Debian 13 hosts. Installation results across three systems do not establish cross-distribution migration.

## Owner decisions

- You decide when to change SSH, install packages and switch traffic. A [signed permission](delegation.md) scopes one operation. A saved report grants no authority.
- A new panel records CPU and RAM by default. Configure [off-site chart backups](charts.md) and check [data recovery](backups-restic.md) separately.
- Installation does not convert an OS in place or automatically fail over public traffic. Setup behind NAT remains unverified.
- [Apache-2.0](license-choice.md) allows paid deployments and private modifications. Review redistribution conditions and third-party notices.
