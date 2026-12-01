# Solo VPS — ROADMAP

> **Last updated:** 2026-12-01
> **Current phase:** v0.2.9 published. Ubuntu 26.04 and operator CLI development have bounded V3 evidence.
> **Current supported user contract:** [`README.md`](README.md)  
> **Architecture north star:** [`PROJECT_PASSPORT.md`](PROJECT_PASSPORT.md)  
> **Next action:** D5.3A.2 fixed scoped Ansible runner/bundle and external probe barriers; native startup receipt remains blocked

This file is intentionally short. It records what is true now, what blocks release, and what happens next. Historical implementation detail belongs in Git history, [`CHANGELOG.md`](CHANGELOG.md), or bounded review/evidence files.

**Development target (2026-11-27).** Commit `dd9ab3f` adds Ubuntu 26.04 LTS as the recommended target and retains 24.04 LTS. A clean 26.04 VPS passed the admin handoff, SSH hardening, Docker/Coolify installation, HTTPS/Sentinel onboarding, verification, audit and an idempotent platform rerun. The 24.04 regression ran setup and preflight in Noble userspace. [Source revision, results and limits](reviews/2026-11-27-ubuntu-lts-runtime.ru.md).

**Operator CLI (2026-12-01).** D3 bounded V3 covers the exact worker with lab-only admission, linked checkpoint handoff, declared service networks and corrected Make/direct Ansible contention. D4 tightened the existing declared-network guard (actual Traefik service assignment; reject new recovery attachments) and passed real positive/negative upgrade and rollback trials. Dynamic-network admission remains blocked: native model and managed-peer discovery differ and name-only checkpoints cannot prove identity. Offline 4.7.8 evidence confirms the earlier unknown reservation, not the cause of receipt loss. CLI-11/12 open; other platform mutation paths lack full-operation reservation. [Runtime evidence](reviews/2026-11-28-cli-proxy-completion-runtime.ru.md) · [Approved tasks](reviews/2026-11-27-cli-task-plan.ru.md).

**Version boundary (2026-12-01).** v0.2.9 pins Coolify 4.7.10; exact adapter remains disabled. [D4 approved design](reviews/2026-12-01-cli12-dynamic-network-admission-proposal.ru.md): D4.3 wired the sealed worker and private schema 2; bounded V3 native upgrade/rollback, dynamic service-network identity, and exact checkpoint resume under contention passed on Ubuntu 26.04.1. A manual extra network refused before mutation. D4.4 bounded V3 confirms qualified public preflight, same-name Network ID refusal, real nested connect failure and lost native receipt with active/unknown retained. D4.5 bounded V3 on fresh Ubuntu 24.04.5 confirms bootstrap/platform and exact candidate preflight, negative admission, direct upgrade, exact rollback, Make upgrade/retry/new NO_OP, network IDs and TLS. Noble child V3 additionally confirms SSH loss with same executor, known checkpoint interruption, blocked competing Make/direct Ansible, exact handoff/resume and rollback. A reboot changed backend Endpoint IDs despite unchanged Network/Container IDs: old schema 2 recovery refused before dispatch. Noble fault replay now confirms incomplete expected listener and actual nested network-connect failure independently retain unknown/active. Final 26.04 direct upgrade, exact rollback, Make/direct race with SSH loss and same-ticket retry passed (bounded V3); six platform playbooks refused while proxy reservation active. Reverse-order TOCTOU confirmed in a local model. [D5.1 research](reviews/2026-12-01-cli12-platform-startup-closure.ru.md) confirms exact OCI startup/queue closure gap and masked PHP failure on both images (bounded V3 primitive); 531/531 migrations observed but insufficient. [D5.2 design packet](reviews/2026-12-01-cli12-platform-executor-design.ru.md) proposes typed private reservation v2 and target-side Ansible runner (synthetic V3 on both LTS); unknown released v1 scope bypass confirmed V2. [D5.3A.1](reviews/2026-12-01-cli12-typed-reservation-v2.ru.md) implements typed v2/strict predecessor proof, V2 compatibility and bounded V3 Resolute v1→v2→v2 NO_OP with old reader refusal; next scoped runner D5.3A.2. Exact native startup receipt still unqualified, D5.3B separate. Reboot restriction remains; no new admission. [v0.2.9 publication evidence in PR #45](https://github.com/paracosm17/solo-vps/pull/45).

**Publication boundary (2026-11-26):** [v0.2.8](https://github.com/paracosm17/solo-vps/releases/tag/v0.2.8) is published at `777da8cbba93644cac5d541cddf1fde53db50e35` and installed on the maintained VPS. Coolify **4.7.3 → 4.7.8** completed with bounded V5 at the tested candidate, then the immutable release tag passed `verify-coolify` (`ok=57`), `verify` (`ok=164`) and `audit` (`ok=96`), all with `changed=0 failed=0`; 17/17 containers running, no audit warnings. Exact-main CI/Pages, release dry-run and independent Gitleaks checks passed before publication. See [publication and installed-tag evidence](reviews/2026-11-26-release-028-publication.md), [production evidence](reviews/2026-11-26-coolify-478-production.md) and [source review](reviews/2026-11-26-coolify-478-source.md). Prior [4.7.3 bounded V5](reviews/2026-11-10-coolify-473-production.md) and [4.6.0 bounded V5](reviews/2026-11-04-coolify-460-production.md) remain historical. No new disposable V3, application/API deployment smoke or independent restore is claimed; optional off-site repository remains unconfigured, and the automatic local checkpoint was retained.

**Candidate boundary (2026-11-29):** Coolify **4.7.8 → 4.7.10** completed on the maintained production VPS using candidate source `8c82ebf5dafc48a2c92958eca80bbd60a0fce5f7`. Guarded upgrade `ok=141 changed=9 failed=0`; `verify-coolify` `ok=57`, `verify` `ok=164`, `audit` `ok=96`, all with `changed=0 failed=0`. Dashboard HTTPS and loopback health returned 200; 17/17 containers remained running; Coolify/PostgreSQL/Redis/Sentinel/Traefik healthy and transaction cleared. This is bounded V5 for the managed platform transition, not fresh-install V4, application API/deployment smoke or independent restore. No separate off-site backup was made; the automatic local checkpoint was retained. Audit warnings were empty; backup/restore and independent external reachability evidence remain unavailable to the host-local audit. OS reboot is separately required. See [production evidence](reviews/2026-11-29-coolify-4710-production.md) and [source review](reviews/2026-11-29-coolify-4710-source.md).

---

## 1. Current snapshot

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

## 2. Active maintenance work

`v0.2.5` is published at `3f8cef4c20fb1c7d5846dc15ec1717003f2d9d53`. Exact-main CI/Pages, pinned QA/dry-run and independent history scanning passed. Both installed source checkouts match the annotated tag and exact-tag Coolify verification passed with changed=0; previous sources and authenticated encrypted off-host backups are retained. See [publication and installed-tag evidence](reviews/2026-10-25-release-025-publication.md).

The published integration qualifies Coolify 4.4.6 to 4.5.0, including 4.4.7 security fixes, with Sentinel 1.1.2 and retained Traefik 3.7.14. Controlled V3 covers isolated restore/exact migrations, synthetic ENV/secret preservation, checkpoint interruption/resume, verify/audit and no-op. Bounded V5 preserves original credentials, 120 stored ENV values and 18 application/proxy containers; eight HTTPS codes match baseline, including pre-existing development-route 404/503 exceptions. See [test qualification](reviews/2026-10-24-coolify-450-runtime.md) and [production result](reviews/2026-10-24-coolify-450-production.md). Fresh 4.5.0 installation and new live S3 integration remain separate gates.

Coolify 4.4.3 → 4.4.6 has controlled V3 interruption/resume, isolated checkpoint restore and exact IPv6/dedup migration fixtures, analytics, TLS/WebSocket/SSH, verify/audit and no-op evidence. Production preserves all 14 business containers, Traefik 3.7.14, credentials, environment records and six HTTPS health routes. Fresh recovery inputs and generated checkpoints are verified encrypted off-host. See [test qualification](reviews/2026-10-09-coolify-446-runtime.md) and [production result](reviews/2026-10-10-coolify-446-production.md).

Public documentation excludes internal decision pages from publication/search and describes the current integration. Fresh 4.5.0 installation remains unproven. Prior Traefik and corrected-host evidence remains scoped to [0.2.1 patch qualification](reviews/2026-10-08-coolify-442-runtime.md) and [the controlled fresh-host replay](reviews/2026-10-07-coolify-440-clean-runtime.md); original V4 is separate.

`v0.2.4` is published at `2748df373282ca77c191f9037b4b2da5837c7295`: exact-main CI/Pages, pinned QA/release dry-run and independent history scanning passed. Both VPS source checkouts matched that tag at publication; previous sources are retained. Workstation Coolify `.age` export and public-recipient local creation have controlled V3 off-host decryption/checksum/isolated restore, overlap rejection and cron-like evidence. See [export evidence](reviews/2026-10-10-coolify-backup-export-runtime.md) and [local capture evidence](reviews/2026-10-10-local-coolify-backup-runtime.md). Bounded production local capture, encrypted transfer and authenticated manifest verification passed with all 20 running containers unchanged; see [installed-tag record](reviews/2026-10-10-backup-024-publication.md). Application data, full recovery and fresh-host qualification remain separate. No schedule or retention policy was enabled.

### Documentation/productization

The public README now leads with product capabilities, requirements and the two-part setup guide. Obsolete installation notes and duplicated planning documents have been removed; writing rules live in `.github/DOCUMENTATION.md`. Historical runtime results are summarized in [the integration evidence record](reviews/2026-09-28-runtime-evidence-summary.md), while the gates below remain the current release checklist.

The public route now treats chapters 1–7 as the guided setup sequence. Failures and maintenance is a separate runbook. Guided commands use semantic `SERVER_IP` / `ADMIN_USER` values, the navigation gives the tutorial more visual weight than reference trees, and the palette is calmer. The upgrade guide defines a new-checkout tagged-source update contract instead of an active-checkout `git pull` workflow.

The owner completed the core public route at `0fdba7f` and reported only first-run wording/input friction. Changes through `dabf740` contain documentation, CSS, release metadata and documentation-validator tests only. Final preparation fills the license notice, prepares the dated changelog and release notes, and simplifies EN/RU public text. The operational route is equivalent, so clean-user evidence carries forward. Review later candidate changes for the same equivalence.

### Observability evidence

Retained logs are V3: entries survived application redeploy and Alloy restart, and the operator later confirmed that older entries were still searchable after several days. Repository-managed Alloy runs non-root and remains the maintained log-delivery path. This is sufficient for the documented capability; Solo VPS does not claim a fixed retention-duration SLA.

### Coolify lifecycle

The published `0.1.0` source supported Coolify `4.3.21`, with `4.1.2` as the previous upgrade origin. The earlier 0.2.0 source qualified `4.3.21 → 4.4.0` at V3 on a disposable VPS, including native Sentinel `1.0.2`; the corrected fresh-host V3 and bounded production V5 records remain separate. The reviewed path crosses the [`4.3.19` Sentinel change](https://github.com/coollabsio/coolify/releases/tag/v4.3.19), which made Sentinel mandatory on regular servers. The [official update guide](https://coolify.io/docs/core/instance-management/update) requires an instance backup, release-note review, no active deployments and post-update verification; downgrade does not roll back workloads or their data. The `4.1.2` → `4.3.21` interruption/resume and replacement-host exercises passed, followed by same-host verification of the promoted source.

Sentinel is a Coolify-managed Linux/Docker metrics agent. The old verified "Sentinel absent" result records a `4.1.2` bridge-to-loopback incompatibility; it is not the desired contract for `4.3.19+`. A safety-gated [exercise sheet](docs/coolify-4.3.21-evaluation.md) records exact artifacts, HTTPS push path, the high-trust Docker/host boundary, absence of unintended public ports and interruption/forward-resume behavior. The `database-backup-adopt` API helper fails closed because the `4.3.21` schedule API omits the required S3 storage UUID; Coolify UI backup and isolated B2 restore passed instead. The promoted `4.3.21` source now also has core V4 clean-install and idempotency evidence.

### Publication

The public upstream is `https://github.com/paracosm17/solo-vps`; its initial `main` push started from one clean root commit. Gitleaks found no leaks in the exported tree or earlier published history. The owner confirms the `v0.1.0` alpha is published. GitHub Pages is deployed at `https://paracosm17.github.io/solo-vps/`; the deployed EN/RU home and Quick Start language links resolve under `/solo-vps/`, and both edit links target the right source file. Private Vulnerability Reporting is enabled, and the public repository security page exposes **Report a vulnerability** to an unauthenticated visitor; a synthetic report from another account is not a Solo VPS runtime gate. Hosted `Repository CI / fast-source` is required by the protected `main` branch. Commit `dabf740` from PR [#13](https://github.com/paracosm17/solo-vps/pull/13) passed hosted CI and Pages deployment; the eventual release commit still needs its own hosted checks and exact-ref scans before tagging.

---

## 3. Release gates

### Retained `v0.1.0` release procedure

1. Preserve the completed [core V4 clean-user evidence](reviews/2026-09-28-clean-user-replay.md) at `0fdba7f`, including verification/audit and platform idempotency. Changes through `dabf740` and the final documentation/license preparation preserve operational equivalence. Review later candidate diffs; operational changes require the affected clean-host evidence to be repeated.
2. Require a green hosted `Repository CI / fast-source` check and successful documentation deployment for that exact release commit.
3. Before the release tag, repeat exact-ref history and archive scans for secrets and owner-specific state with the built-in check and an independent scanner.
4. The dated `0.1.0` changelog entry and [release notes](releases/v0.1.0.md) are prepared. Run the clean release dry-run and review the immutable commit. The owner subsequently published the alpha. The owner subsequently authorized production migration and a new release; subsequent release gates below apply.

### Current maintenance-alpha gates

- Preserve the controlled 4.4.0 upgrade and owner-reset fresh-host evidence at V3, including corrected-source resume, native proxy lifecycle, real ingress packets, verification/audit and idempotency. Do not carry the original source's independent V4 label onto the changed route.
- The authorized production migration passed with verified off-host inputs, exact-origin preflight and bounded V5 evidence; retain its recovery limits and do not infer a reliability guarantee.
- For the next release, require green protected-main source CI, successful Pages deployment, exact-ref history/archive secret scans and `release-dry-run` for the new unused version before tagging.
- Publish bounded release notes that preserve separate optional backup/monitoring, external IPv6 packet and uninterrupted browser-walkthrough limits.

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
| CRIT-004 hosted self-CI / clean target | HISTORICAL CORE V4 / HOSTED PASS | Original V4 retained separately; controlled host V3 remains bounded; exact 0.2.3 release CI/Pages passed; fresh 4.4.6 replay remains next |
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

The Coolify-native Custom FluentBit experiment is **rejected as the maintained default**. Grafana Cloud credential encryption/delivery integration PASS remains historical evidence. Repository-managed non-root Alloy is the maintained retained-log implementation.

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
| M9 — Coolify Installation Backend | P1 | DONE / BOUNDED | Prior 4.4.0 corrected fresh-host V3 retained for unchanged host layer; fresh 4.4.6 installation remains unproven; original V4 separate |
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

## 7. Handoff

### Completed in the current productization pass

- chapters 1–7 are the only numbered guided setup tasks;
- failures and maintenance moved to the Maintenance reference group;
- public guided commands use semantic server/admin values instead of a fixed documentation IP and username;
- primary tutorial navigation is visually stronger and the palette is less saturated;
- Solo VPS source updates use a documented new-checkout exact-tag model;
- Passport, ROADMAP and CHANGELOG ownership drift is reconciled.

### Before the next release

- preserve operational equivalence with the tested source while preparing the release;
- release-commit hosted CI/Pages checks and exact-ref secret/state scans;
- clean release dry-run and final review; new runtime/publication work keeps its own evidence and authorization.

**Current validation:** V3 for the 4.4.6 → 4.5.0 existing-host transition and V5 for the bounded production result; previous Traefik qualification remains unchanged. Unchanged host setup retains its prior controlled 4.4.0 V3 evidence; fresh 4.5.0 installation remains unproven. Original 0.1.0 core V4 and optional/recovery evidence stay separately scoped.
