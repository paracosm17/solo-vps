# Solo VPS architecture

**[One Coolify panel, separate ingress and multiple application servers](regional.md)** · Call `solo_cluster` for CPU, RAM and disk readings. Give `solo_plan` a region or node. The profile checks the destination, Docker network and declared backup region. A private SSH link reaches servers behind NAT. A single VPS remains the default.

For externally operated ingress, [inspect the supplied owner snapshot](existing.md) first. Keep both controller registrations.

One VPS running Ubuntu 24.04, Ubuntu 26.04 or Debian 13 (amd64) runs Docker, Coolify and the applications. A controller runs the management commands. It can be the VPS itself during setup. The owner keeps an independent way to log in and recover data from a workstation.

Sentinel keeps CPU and RAM history on the ordinary host. An independent [sensor](charts.md) sends pairs over HTTPS to a dedicated Coolify service. It has no Docker, panel SSH or S3 access. The receiver and local Sentinel have separate checks.

## Source-of-truth hierarchy

Check the code, tests and recorded runs for actual behavior. `README.md` describes the **current user-facing supported contract**. `PROJECT_PASSPORT.md` defines the **north-star product/architecture boundary**. The decisions below explain individual constraints. `ROADMAP.md` tracks progress and the tests still needed.

## Accepted baseline

Use **[Mini](mini.md)** for one application VPS and a separate HTTPS ingress on Ubuntu 24.04, Ubuntu 26.04 or Debian 13 (amd64). A trusted executor can run an approved plan. The default installation remains single.

- **Ansible** configures access, the OS, the firewall, Docker and host checks.
- **Coolify** manages applications, domains, HTTPS, databases, deployments and live logs.
- **GitHub Actions** builds and tests application images outside the VPS. **GHCR** stores the images.
- **SOPS + age** protects infrastructure credentials. **restic + off-site storage** protects selected files. Database dumps and control-panel exports have separate recovery paths.

<a id="first-installation-in-v200"></a>

<a id="first-installation-in-v210"></a>
<a id="first-installation-in-v211"></a>
<a id="first-installation-in-v220"></a>
<a id="first-installation-in-v230"></a>

## First installation in v2.4.1

The [workstation skill](agents.md) reads the private file locally. The server handoff accepts only public setup fields and checks the same installation history. Reconciliation on an empty host binds the running proxy image by digest and reserves the shared slot until completion. An interruption requires review. This path cannot upgrade an existing deployment.

The [guided installation](setup.md) uses the VPS as its temporary controller. The original root checkout keeps the handoff across both sessions. The CLI checks the machine, source and release manifest, generated configuration and administrator copy. This setup record is separate from registration of a published release.

The Ansible guard owns a private versioned handoff and a temporary first-install reservation in the shared target slot. It accepts only an empty slot. A synchronous transient systemd service runs each Make stage. The Coolify install uses local Ansible in that exact service, with matching installation, operation and stage identities. Administrator SSH checks still use SSH. The reservation clears only after successful service completion, unchanged ownership and stage-specific checks. A lost result blocks further writes. A manual maintenance window still excludes older or separate controllers and direct playbooks.

Browser login and workstation access are operator confirmations. The wizard verifies the dashboard endpoint and runs the existing platform, host and audit checks. These results are recorded independently of the completed install. First installation cannot adopt an interrupted writer or execute an upgrade.

## Registration after a cold move

The [recovery workflow](move.md#recover-management-after-a-cold-move) preserves the role-owned marker and the [shared operation guard](https://github.com/smisla-net/solo-vps/blob/main/docs/adr/0008-installation-identity-serialization-and-resume.md). Applying an approved plan writes one new, root-only `recovered.json` under the reservation lock. This registration and a local wizard history are mutually exclusive. The registration binds the new machine and SSH host key to the observed Stable origin and retains hashes of the inputs. It grants no authority to resume old jobs.

The administrator registers a separate controller against the current published commit. Its installation ID is independent of the host's. The first new Stable update writes its own `stable.json` under the new host ID. A pending operation takes precedence over either record. Reviewed eligibility remains unchanged.

## System map

```text
Workstation ── SSH / Ansible ──► Ubuntu or Debian VPS
                                  ├─ Docker
GitHub Actions ──► GHCR ────────► ├─ Coolify ──► apps + databases
                                  └─ restic ───► off-site storage
```

**This diagram is a responsibility map**. Coolify pulls an image from GHCR when instructed. The diagram does not show open network ports or guarantee that a backup has been tested.

## Main flows

1. **Installation.** [Quick Start](quick-start.md) prepares the controller, applies the host configuration and verifies a new administrator session. Only then does the operator restrict SSH and install the platform.
2. **Delivery.** [GitHub Actions](ci-ghcr.md) publishes an image and contacts the local Coolify API through a restricted SSH forward. Coolify deploys the image by digest. Changing the image back leaves database migrations in place.
3. **Secrets.** The private age key stays on the workstation. Selected values travel over SSH to files readable only by root. Configure application secrets in [Coolify](operations/application-config-and-secrets.md).
4. **Recovery.** [Rebuilding a lost VPS](disaster-recovery.md) combines a filesystem snapshot, the panel database and application data. Test these together while the original host is still available.

## Ownership matrix

| Symptom | Check first |
| --- | --- |
| SSH login or sudo fails | [Administrator access](admin-access.md), the controller inventory and provider console |
| Release failed before publication | GitHub Actions checks and the image in GHCR |
| A deployment completed but the app is unavailable | [Coolify deployment logs](operations/operator-ui.md), domain, proxy and health check |
| A database dump is missing | [Coolify backup schedule](database-backups.md) and its last execution |
| An upload is missing after recovery | [Volume inventory](move.md) and the matching off-site copy |

## Accepted ADR decisions

**Acceptance establishes the architecture boundary**. A decision describes what the project intends to maintain. Runtime checks show what works for a particular version.

| ADR | Status | Decision |
| --- | --- | --- |
| [`ADR-0001`](https://github.com/smisla-net/solo-vps/blob/main/docs/adr/0001-coolify-installation-boundary.md) | **Accepted** | Keep Ansible ownership of the host/Docker baseline and use a pinned Coolify integration |
| [`ADR-0002`](https://github.com/smisla-net/solo-vps/blob/main/docs/adr/0002-controller-side-sops-decryption.md) | **Accepted** | Keep the production age private key on the operator workstation; no second controller server is required |
| [`ADR-0003`](https://github.com/smisla-net/solo-vps/blob/main/docs/adr/0003-coolify-native-database-backups.md) | **Accepted** | Use Coolify-native logical backups for Coolify-managed PostgreSQL rather than a competing dump scheduler |
| [`ADR-0004`](https://github.com/smisla-net/solo-vps/blob/main/docs/adr/0004-external-operator-state.md) | **Accepted** | Keep per-installation controller state outside the disposable Git checkout |
| [`ADR-0005`](https://github.com/smisla-net/solo-vps/blob/main/docs/adr/0005-coolify-sentinel-trust-boundary.md) | **Accepted** | Accept mandatory Sentinel only inside the reviewed high-trust Coolify boundary after disposable runtime proof |
| [`ADR-0006`](https://github.com/smisla-net/solo-vps/blob/main/docs/adr/0006-reviewed-update-channels.md) | **Accepted** | Separate release discovery, exact-tag source preparation and reviewed Coolify runtime upgrades |
| [`ADR-0007`](https://github.com/smisla-net/solo-vps/blob/main/docs/adr/0007-public-cli-and-make-compatibility.md) | **Accepted** | Add a stable operator CLI while preserving plan-only `make update` and existing Make entry points |
| [`ADR-0008`](https://github.com/smisla-net/solo-vps/blob/main/docs/adr/0008-installation-identity-serialization-and-resume.md) | **Accepted** | Bind update operations to a registered installation, a target reservation and the recorded source/runtime identity |
| [`ADR-0009`](https://github.com/smisla-net/solo-vps/blob/main/docs/adr/0009-versioned-operation-result.md) | **Accepted** | Use a versioned, privacy-filtered operation result that separates outcome, host change and observation |
| [`ADR-0010`](https://github.com/smisla-net/solo-vps/blob/main/docs/adr/0010-mini-and-agent-control.md) | **Accepted** | One optional ingress, scoped agent authority and independent recovery gates |
| [`ADR-0011`](https://github.com/smisla-net/solo-vps/blob/main/docs/adr/0011-existing-observer.md) | **Accepted** | Observe existing infrastructure and preserve the current owners |

| ADR | Status | Proposal |
| --- | --- | --- |
| [`ADR-0012`](https://github.com/smisla-net/solo-vps/blob/main/docs/adr/0012-application-hosts.md) | **Accepted** | [Register application hosts](nodes.md) in one team while preserving ingress ownership |
| [`ADR-0013`](https://github.com/smisla-net/solo-vps/blob/main/docs/adr/0013-dedicated-workers.md) | **Accepted** | Prepare and retire private deployment workers without moving the gateway |
| [`ADR-0014`](https://github.com/smisla-net/solo-vps/blob/main/docs/adr/0014-portable-services.md) | **Accepted** | Move a compatible application, uploads and PostgreSQL under a single writer decision |
| [`ADR-0015`](https://github.com/smisla-net/solo-vps/blob/main/docs/adr/0015-maintenance.md) | **Accepted** | Approve one component, retain installer evidence and recheck the running services. |
| [`ADR-0016`](https://github.com/smisla-net/solo-vps/blob/main/docs/adr/0016-rebuild.md) | **Accepted** | Recover one declared host from a verified generation under quarantine. |
| [`ADR-0017`](https://github.com/smisla-net/solo-vps/blob/main/docs/adr/0017-delegated-security.md) | **Accepted** | Authorize one Ubuntu or Debian package transaction and separate the agent from its signer. |
| [`ADR-0018`](https://github.com/smisla-net/solo-vps/blob/main/docs/adr/0018-placement.md) | **Accepted** | Compare application placements using observed headroom, response times and owner-supplied costs. |
| [`ADR-0019`](https://github.com/smisla-net/solo-vps/blob/main/docs/adr/0019-receipts.md) | **Accepted** | Explain a supplied result without loading a registration or resuming a job. |
| [`ADR-0020`](https://github.com/smisla-net/solo-vps/blob/main/docs/adr/0020-orientation.md) | **Accepted** | Locate the owner, local guides and next check before using any credentials. |
| [`ADR-0021`](https://github.com/smisla-net/solo-vps/blob/main/docs/adr/0021-chart-history.md) | **Accepted** | Keep CPU and RAM history on the panel host, pair a sensor without Docker and verify chart recovery separately. |

## 2.2 branch

| ADR | Status | Proposal |
| --- | --- | --- |
| [`ADR-0022`](https://github.com/smisla-net/solo-vps/blob/main/docs/adr/0022-host-systems.md) | **Accepted** | Check the OS before each operation and retain compatibility with existing Ubuntu records. |
| [`ADR-0023`](https://github.com/smisla-net/solo-vps/blob/main/docs/adr/0023-owner-mcp.md) | **Accepted** | Separate agent access, owner approval and transport. |

## Trust and exposure boundaries

**Public traffic.** Web traffic reaches the proxy on ports 80 and 443. The core profile binds Coolify management ports `8000/6001/6002` to loopback. Check [Docker port publishing](firewall.md) separately from UFW. Keep provider recovery access available when changing SSH.

**Sentinel.** Coolify’s agent can see host processes and write to the Docker socket. Keep its API private and its host port unpublished.

**Log history.** For retained historical application logs, Alloy uses a restricted Docker API proxy over a Unix socket at `/run/solo-vps-docker-api/docker-api.sock`. Only the proxy receives the real daemon socket. The separate `solo-vps-metrics` process collects selected Linux metrics without Docker access and serves its HTTP endpoint on loopback.

## Current evidence boundary

These design decisions are not implementation proof. Private VM tests covered Ubuntu 24.04, Ubuntu 26.04 and Debian 13 on amd64, including replacements on the same OS release. A controlled cold move tested management recovery on Stable 4.7.11. This does not establish recovery across independent providers or a public DNS cutover. Check `ROADMAP.md` for the remaining tests.

## Architecture change rule

Record changes to component ownership, security, storage, supported platforms or migration procedures in an ADR. Update the implementation and the corresponding guides together. Maintainer guidance lives in `.agents/skills/solo-vps-project-engineer/SKILL.md`.
