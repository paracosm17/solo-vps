# Solo VPS — ROADMAP

> **Last updated:** 2026-12-15
> **0.3.0 candidate in development:** Guided off-site backup, an ordered move plan, diagnostic and agent responses, upstream polling, verified source staging, launcher refresh and template caching are under review. See [owner workflows](docs/command-reference.md). Host activation stays disabled.
> **Current phase:** v0.2.9 published. Controller paths have source-level V2 evidence. Backup execution with a real provider is pending.
> **Current supported user contract:** [README](README.md) · [Published v0.2.9](https://github.com/paracosm17/solo-vps/tree/v0.2.9)
> **Architecture north star:** [Project Passport](PROJECT_PASSPORT.md)
> **Next action:** Replay [guided installation](docs/setup.md) on a disposable Ubuntu 26.04 VPS with the current 4.7.10 manifest, an independent workstation, a second SSH session and a browser. The clean host is pending.

This file is intentionally short. See the [product review and acceptance scenarios](reviews/2026-12-15-product-review.ru.md) and the [owner backlog](BACKLOG.md). Release history lives in [CHANGELOG](CHANGELOG.md) and dated reviews.

## Delivery plan

| Priority | Outcome | State and acceptance gate |
| --- | --- | --- |
| 1 | Ask once, understand the host | DONE in development · V2 · Human status and [versioned JSON](docs/agents.md) for status, update preview and latest history. Unknown state, pending work and unavailable execution are distinct. |
| 2 | Reach the dashboard without CI/CD | EN/RU docs DONE · V2 · [Quick Start](docs/quick-start.md) ends at verified Coolify over HTTPS. Existing 24.04 release and dual-LTS development paths are separate. A fresh user replay remains open. |
| 3 | Guided fresh installation | IMPLEMENTED in development · V2 · [Wizard](docs/setup.md) with preflight, access confirmations, administrator handoff, dashboard checks and [read-only JSON](docs/agents.md). Live clean-host gate open on each supported LTS. |
| 4 | Know what survives a move | [Offline inventory, local comparison and ordered rehearsal](docs/move.md) IMPLEMENTED in development · V2 · Rehearse one application, PostgreSQL and an upload volume on a disposable replacement with the same LTS and Coolify version before changing the recovery contract. |
| 5 | Stay current after missing releases | [Version comparison](docs/operations/updates.md) IMPLEMENTED in development · V2 · Read published manifests, stop at the first unsupported step and preview the first transition and stage an approved source checkout separately. Live host and post-upgrade rechecks remain open. |
| 6 | Share a reproducible problem | IMPLEMENTED in development · V2 · [Local Markdown draft](docs/agents.md) for seven queries, including setup, move and next. Publishing requires separate owner authorization. |
| 7 | Decide what to do after an interruption | IMPLEMENTED in development · V2 · [One read-only answer](docs/agents.md) compares the host and the last report. [Ten cases and agent exercise](reviews/2026-12-15-operator-next.ru.md). Diagnostics and a compact agent decision added. Owner replay pending. |
| 8 | Reach the right guide and estimate costs | IMPLEMENTED in development · V2 · Six start routes, [CI budget](docs/ci-ghcr.md) and [recovery worksheet](docs/operations/after-basic-setup.md) exercised in EN/RU browsers. PR cancellation needs hosted confirmation. |
| Parallel | Review Coolify releases | [4.7.10 → 4.7.11](reviews/2026-12-15-coolify-4711-source.ru.md) source and amd64 image review V1, offline tooling V2. Four migrations and 19 experimental adapter differences. Keep 4.7.10 until independent qualification. |
| Parallel | Separate maintenance work | [Six local patches](reviews/2026-12-15-maintenance.ru.md) replayed from v0.2.9 · V2. [Example container](reviews/2026-12-15-docker-lab.ru.md) built and restarted on Docker 28 and 29 in isolation · V3 for the example. Hosted CI, GHCR and Pages checks remain open. |
| Parallel | One confirmed manual update | BLOCKED · First qualify one exact transition and failure recovery. Scheduled updates remain deferred. |

**Version evidence (2026-12-15, V2).** GitHub and clean v0.2.7/v0.2.9 checkouts confirmed the two-step 4.7.3 → 4.7.8 → 4.7.10 path and the gap after 4.5.3. Upstream 4.7.11 remained advisory. With simulated host responses, the CLI preserved registration and history. A local Ansible fixture checked Sentinel and the Ubuntu reboot marker. No real VPS update was attempted.

**Move evidence (2026-12-15, V2).** A [workstation exercise](reviews/2026-12-15-move-lab.ru.md) covered PostgreSQL, uploads and local restic readback. The [Docker lab](reviews/2026-12-15-docker-lab.ru.md) restored a row and its file into empty volumes. Optional `--check-copy` blocked the wrong archive and preserved the stop for missing restore evidence. External copies, successful restores and image pulls still require owner evidence. No live move or traffic switch was exercised.

**Guided setup evidence (2026-12-15, V2).** Controller tests cover two sessions, capacity changes, confirmations, source drift, blocked replay, DNS and verification retry. An isolated user service exercised Make and Ansible together, child completion and reservation retention after failure. Ansible check mode refused access outside the reserved service. The privileged system service, SSH handoff and browser still need a real replay. Preserve the reservation after an unconfirmed write.

**Read-only CLI evidence (2026-12-15, V2).** In an isolated test, registration used the official v0.2.9 checkout. With simulated Ansible responses, the actual launcher reported ready, active reservation, version drift, unavailable host and stale data in 656–802 bytes per JSON status. The published release plan returned `NO_OP`. Registration, journal and report files remained unchanged across reads. Source CI and strict EN/RU docs build passed. The optional Compose configuration test passed separately. The separate next-step exercise measured response tokens on simulated hosts.

**Published boundary.** [v0.2.9](releases/v0.2.9.md) targets Ubuntu 24.04 with Make. Coolify 4.7.8 → 4.7.10 passed [bounded production V5](reviews/2026-11-29-coolify-4710-production.md). This excludes a new clean-install V4, deployment smoke test and independent restore. A local checkpoint was retained. No additional off-site backup was created. The recorded OS reboot was pending.

**Development boundary.** [Ubuntu 26.04 clean setup](reviews/2026-11-27-ubuntu-lts-runtime.ru.md) reached HTTPS, Sentinel and an idempotent rerun with Coolify 4.7.8 at V3. See the [read-only CLI evidence](reviews/2026-11-27-cli-read-runtime.ru.md) and [original task plan](reviews/2026-11-27-cli-task-plan.ru.md). The launcher can fetch a verified release with a compatible CLI for installation. Current development cannot activate an update or resume a platform change through the public CLI.

---

## 1. Historical evidence by scenario

The maintained VPS has V3 operator evidence for the complete guided route:

```text
Ubuntu 24.04 host
→ administrator access and SSH hardening
→ Docker and Coolify
→ GitHub Actions / GHCR application delivery
→ runtime configuration and live logs
→ retained logs
→ PostgreSQL backup and isolated restore
→ external uptime alert
→ Backblaze B2 + restic off-site backup/restore-test
→ host metrics and alert delivery
→ failed-image rollback and planned reboot recovery
```

A disposable Ubuntu 24.04 VPS has V3 evidence for Coolify `4.1.2` → `4.3.21` interruption/forward-resume, Sentinel, HTTPS demo CI/CD, whole-host DOWN/UP emails and lost-VPS reconstruction from off-site inputs. Recovery restored Coolify identity, PostgreSQL and the immutable demo; HTTPS, platform verification/audit, a new restic snapshot, its restore-test and the daily timer passed. Older retained logs and notification delivery were also confirmed by the owner. No alert-latency or retention SLA is claimed.

The owner independently completed the public core route on a separate clean Ubuntu 24.04 VPS at `0fdba7f`. The supplied logs show host setup/hardening, `verify-coolify`, full `verify`, `audit`, and a second `make platform` with `ok=80 changed=0 unreachable=0 failed=0`. The owner reported a working HTTPS application and automatic deployment. This closed the **0.1.0 core V4 clean-user gate**; optional profiles keep their separate V3 evidence. See [the bounded evidence record](reviews/2026-09-28-clean-user-replay.md).

### Validation levels

```text
V0  not validated
V1  static/lint/syntax
V2  local/unit/source behavior
V3  integration/controlled real environment
V4  complete clean Ubuntu VPS replay
V5  real production-use evidence
```

`DONE` means done only at the stated level.

### Product boundary

- **There is exactly one VPS** in the maintained compute topology.
- The controller and recovery-secret source is the normal **home workstation (Windows or Linux)**.
- GitHub/GHCR, object storage, Grafana Cloud and uptime monitoring are managed external services.
- A disposable/replacement VPS is validation or recovery infrastructure, not a permanent second node.
- Team access-control automation and shell customization remain post-`v0.1.0` work.

---

## 2. Platform execution research

CLI-11/12 remain open. [D4](reviews/2026-12-01-cli12-dynamic-network-admission-proposal.ru.md) and the [proxy trials](reviews/2026-11-28-cli-proxy-completion-runtime.ru.md) cover bounded 4.7.10 upgrade, rollback, contention, SSH loss and checkpoint recovery on both LTS releases. An unknown result retains the reservation. Endpoint changes across reboot still restrict recovery. The native adapter remains disabled.

[D5.3A.1](reviews/2026-12-01-cli12-typed-reservation-v2.ru.md) delivered typed reservations with exact predecessor checks and a bounded V3 migration on Ubuntu 26.04. [D5.3A.2](reviews/2026-12-01-cli12-platform-executor-design.ru.md) still needs the scoped Ansible runner, verified bundle and external probes. [D5.3B](reviews/2026-12-01-cli12-platform-startup-closure.ru.md) separately needs proof of startup and queued job completion, including delayed failure and lost receipts. Until then, keep the manual release-specific path and never assume a timeout releases a pending operation.

---

## 3. Release gates

- The local split of [#46](https://github.com/paracosm17/solo-vps/pull/46) leaves the setup wizard and experimental executor in development. Review the separate changes before integration. Exercise the installed launcher from a CLI-bearing release and confirm live queries, including the registered version comparison.
- Repeat affected clean-host scenarios when the operational route changes. Keep the [original V4 replay](reviews/2026-09-28-clean-user-replay.md) distinct from later controlled tests.
- Require hosted CI, Pages, exact-source history and archive checks including independent secret scanning, release dry-run and review before tagging a new release.
- Keep recovery, optional services, IPv6 reachability and browser walkthrough evidence separate. Historical [backup export](reviews/2026-10-10-coolify-backup-export-runtime.md) and [local capture](reviews/2026-10-10-local-coolify-backup-runtime.md) qualify only those scenarios.

### Explicitly deferred

- developer/team onboarding, dev/prod permissions and offboarding workflow;
- optional shell tools, zsh profiles and theme catalog;
- additional observability components;
- Tailscale, error tracking and database administration UI;
- multi-node, HA, Kubernetes/Nomad and self-hosted S3.

---

## 4. Critic-review state

| Finding | State | Current evidence / remaining work |
| --- | --- | --- |
| CRIT-001 backup/restore/DR | RECOVERY PASS / V3 | Clean replacement host rebuilt from off-VPS inputs; Coolify, PostgreSQL, immutable app, HTTPS, new restic snapshot and restore-test passed; optional recovery stays V3 |
| CRIT-002 failed deploy rollback | DONE / V3 | failed immutable candidate restores the known-good image; database rollback excluded |
| CRIT-003 workstation admin key | DONE / V3 | independent human key, sudo, root denial and hardening gate proven |
| CRIT-004 hosted self-CI / clean target | HISTORICAL CORE V4 / HOSTED PASS | Original V4 retained separately; controlled host V3 remains bounded; exact 0.2.3 release CI/Pages passed; clean 4.7.10 wizard replay pending |
| CRIT-005 observability confidentiality | DONE / V3 | Repository-managed non-root Alloy uses a protected Unix socket boundary |
| CRIT-006 Quick Start complexity | CORE V4 PASS | owner completed both public chapters unaided at `0fdba7f`; first-run copy/paste feedback addressed in docs-only follow-up |
| CRIT-007 operator help surface | DONE / V2 | bounded `help`, `help-ops`, `help-dev`, `help-all` |
| CRIT-008 Passport factual drift | DONE / V2 | Passport is design boundary; README owns current user contract |
| CRIT-009 ROADMAP sprawl | DONE / V2 | current state, gates and next action are concise |
| CRIT-010 contract-test imbalance | CORE V4 PASS | source gates and independent clean-user route passed; avoid additional wording tests without a concrete risk |
| CRIT-011 Docker/Coolify lifecycle | HISTORICAL CORE V4 / PATCH V3 | Original clean install retained separately; 4.4.6 patch and previous Traefik interruption/resume/rollback passed controlled V3; bounded production V5 passed |
| CRIT-012 CI deployment transport | DEFERRED | restricted SSH tunnel remains the proven default |
| CRIT-013 recovery priority | CLOSED | recovery path implemented before optional observability expansion |
| CRIT-014 private security channel | DONE | GitHub Private Vulnerability Reporting enabled; public **Report a vulnerability** entry verified |
| CRIT-015 external outage detection | DONE / V3 | Provider-level VPS shutdown/restart produced real DOWN/UP emails outside the VPS; operator observed delivery within a few minutes, with no latency SLA claimed |
| CRIT-016 migration safety | DONE / V2 | app-owned preflight and image-only rollback boundary |
| CRIT-017 release/upgrade story | V3 / V5 PASS | 0.2.3 published; 4.4.6 patch qualification and bounded production migration passed; source tags stay immutable |
| CRIT-018 documentation duplication | DONE / V2 | user, architecture, plan and evidence roles separated |
| CRIT-019 optional-feature leakage | DONE / V2 | optional capabilities do not gate the core Quick Start |
| CRIT-020 revision metadata | DONE | 0.2.3 immutable annotated tag resolves to 7373ae6; both installed checkouts match it |

The Coolify-native Custom FluentBit experiment is **rejected as the maintained default**. Grafana Cloud credential encryption/delivery integration PASS remains historical evidence. Repository-managed Alloy runs as a non-root user and collects logs through the restricted Docker API proxy.

---

## 5. Canonical milestone state

| Milestone | Priority | State | Validation / remaining gate |
| --- | --- | --- | --- |
| M1 — Repository Skeleton & Ansible Foundation | P1 | DONE | V2 |
| M2 — Preflight & Configuration Contract | P1 | DONE | V2 + maintained-host use |
| M3 — Base System Role | P1 | DONE | Core V4 |
| M4 — Admin User & SSH Hardening | P1 | DONE | Core V4 |
| M5 — Firewall & Host Exposure Baseline | P1 | DONE | 4.4.0 guard/policy V3; original source V4 retained separately |
| M6 — Automatic Security Updates | P1 | DONE | Core V4 |
| M7 — Docker Host | P1 | DONE | Docker 29.x, core V4 |
| M8 — Optional Tailscale Administrative Plane | P3 | DEFERRED | post-release optional work |
| M9 — Coolify Installation Backend | P1 | DONE / BOUNDED | Prior 4.4.0 corrected fresh-host V3 retained for unchanged host layer; current 4.7.10 wizard replay pending; original V4 separate |
| M10 — First End-to-End Application | P1 | DONE | Core V4 |
| M11 — GitHub Actions + GHCR Template | P1 | CORE V4 PASS | owner deployed and updated demo using the public guide at `0fdba7f`; original source V4 retained; new single-token workflow V3, not unchanged since |
| M12 — Dependency & Image Hygiene | P2 | DONE | V2 |
| M13 — Infrastructure Secrets with SOPS + age | P1 | DONE | V3 |
| M14 — Off-Site Restic Backup | P1 | DONE | B2 snapshot/freshness/restore-test V3 |
| M15 — Database-Aware Backup Strategy | P1 | DONE | local and off-site isolated restore V3 |
| M16 — Disaster Recovery & Restore Test | P1 | DONE | Replacement-host recovery V3; optional recovery not promoted by the core replay |
| M17 — `make doctor` expansion | P2 | DONE | V2 + maintained-host use |
| M18 — `make verify` | P2 | DONE | V2 + maintained-host use |
| M19 — Security Audit | P2 | DONE | V3 |
| M20 — Automated Integration Testing | P2 | CORE REPLAY PASS / PATCH V3 | Original core V4 separate; exact 0.2.3 source/hosted checks passed; fresh current-version replay remains unproven |
| M21 — Author Shell / Ops UX | P3 | DEFERRED | post-release optional work |
| M22 — UI-first Operational Visibility | P2 | DONE | V3 |
| M23 — Application Error Tracking UX | P3 | DEFERRED | post-release optional work |
| M24 — Professional Observability UX | P3 | DONE | optional retained logs and metrics V3; expansion frozen |
| M25 — PostgreSQL Application UX / Guidance | P3 | DEFERRED | optional DB administration work |
| M26 — Public README & Quick Start | P1 | CORE V4 PASS | owner completed both public chapters independently at `0fdba7f`; first-run wording/input polish merged in `bf02b74` |
| M27 — Architecture Documentation & ADR | P2 | DONE | V2 |
| M28 — SECURITY / CONTRIBUTING / LICENSE | P2 | DONE | V2; private reporting enabled and public reporter entry verified |
| M29 — Upgrade Guide | P2 | V3 / V5 PASS | 4.4.6 and previous Traefik patch upgrade/resume/recovery passed; production verification passed; independent fresh browser replay separate |
| M30 — Release Process | P2 | DONE | 0.1.0–0.2.3 public process passed; every subsequent tag requires its own exact-source checks |

---

## 6. Batched external-validation window

Use a temporary Ubuntu 26.04 VPS for the primary path and retain separate Ubuntu 24.04 compatibility evidence. The following results were obtained on 24.04:

The disposable lifecycle, whole-target outage and lost-VPS reconstruction scenarios have V3 evidence; the independent public core route and platform idempotency have V4 evidence. The changed 4.4.0 route has a separate V3 controlled fresh-host replay with corrected-source resume. An uninterrupted exact-revision browser walkthrough remains unproven; it is not inherited from the old V4 result.

The maintained product topology remains one VPS; another permanent or additional validation server is not required.

---
