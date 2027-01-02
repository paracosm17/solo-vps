# Solo VPS — ROADMAP

> **Last updated:** 2027-01-02
> **v2.4.1** · [Release notes](releases/v2.4.1.md) · [Verification](docs/release-process.md#v241-verification)
> **v2.4.0** · [Regional](docs/regional.md) · [Evidence](reviews/v2.4-acceptance.md)
> **v2.3.0** · [Solo MCP](docs/mcp.md) · [NAT](docs/nat-link.md) · [ADR-0023](docs/adr/0023-owner-mcp.md) · [Evidence](reviews/v2.3-acceptance.md)
> **v2.2.0** · [Совместимость](docs/fit.ru.md) · [Compatibility](docs/fit.md) · [兼容性](docs/fit.zh.md) · [JSON](docs/solo-vps.json) · [Release notes](releases/v2.2.0.md)
> **v2.1.1 scope** · [Launcher transition](docs/command-reference.md#github-owner) · [Release notes](releases/v2.1.1.md). The V2 controller exercise covers selection and rollback with a simulated GitHub move and host observation. Server profiles remain as in v2.1.0.
> **v2.1.0 scope** · [Графики](docs/charts.ru.md) · [Chart history](docs/charts.md) · [图表历史](docs/charts.zh.md) · [Release notes](releases/v2.1.0.md). A fresh panel records host metrics. Independent sensor pairing and the owner’s storage connection each require a separate decision.
> **v2.0.0 scope** · [Release notes](releases/v2.0.0.md) · Ubuntu 26.04 and 24.04 for the base installation and wizard. The launcher and the [ordinary registration](docs/maintenance.md#select-source) have separate upgrade procedures. Only an approved plan selects a compatible registered source.
> **Cold move** · [Management recovery](docs/move.md#recover-management-after-a-cold-move) starts with a healthy Stable 4.7.11 host and authenticated records. A [controlled cold move](reviews/2026-12-21-management-recovery.md) reached V3. Public routing and an independent provider move remain open.
> **Released baseline** · [Private VM tests](reviews/2026-12-17-solo-vps-test-lab.md) reached V3 on Ubuntu 24.04 and 26.04, including matching-version replacements. In v2.1.1 the [setup skill](skills/solo-vps-setup/SKILL.md) and Stable remain experimental on Ubuntu 24.04 amd64 only.
> **Current supported user contract:** [README](README.md) · [Owner workflows](docs/command-reference.md)
> **Architecture north star:** [Project Passport](PROJECT_PASSPORT.md)
> **Next action:** Repeat the Solo MCP flow with an independent operator on a fresh Ubuntu controller and measure time to the first approved delivery. Keep cloud-client transport, delegated unattended deploys and automated public routes out of the signed polling workflow.

This file is intentionally short. See the [product review and acceptance scenarios](reviews/2026-12-15-product-review.ru.md) and the [owner backlog](BACKLOG.md). Release history lives in [CHANGELOG](CHANGELOG.md) and dated reviews.

## 2.4 · [Regional](docs/regional.md)

**RU** · 2.4.1 · Две изолированные панели 4.7.13 с разными ключами прошли сверку описи с сохранённым пилотом. В отдельном опыте явная роль `both` прошла подписанный цикл A → B → A с тестовым исполнителем. Повторная проверка обнаружила смену роли до записи и остановила операцию. Проверка метаданных и лабораторный исполнитель не подтверждают передачу рабочих данных или работу штатной очереди на удалённом сервере.

**EN** · 2.4.1 · Two isolated 4.7.13 panels with independent keys passed inventory comparison with a retained pilot. A separate exercise used an explicit `both` role for a signed A → B → A cycle with a test executor. The pre-write check detected a role change and stopped the operation. Production data transfer and native remote job execution require separate evidence.

**简体中文** · 2.4.1 · 两套不同密钥的隔离 4.7.13 面板通过了保留试点的清单核对。另一项演练显式使用 `both` 角色，通过测试执行器完成签名的 A → B → A 流程。写入前复查发现角色已变更，操作随即停止。生产数据迁移和原生远程任务执行需另行验证。

**RU** · V2 для полного сценария с имитацией записи, V3 отдельно для канала и создания приложения в изоляции. Дальше проверяем фактическую доставку на удалённый Docker, восстановление и смену маршрута на пилоте.

**EN** · V2 for the simulated lifecycle, V3 separately for transport and isolated application creation. Next verify actual remote Docker delivery, recovery and route cutover on a pilot.

**简体中文** · 模拟生命周期为 V2，通道与隔离环境中的应用创建分别达到 V3。下一步在试点中验证远程 Docker 交付、恢复及路由切换。

## 2.3 · [Solo MCP](docs/mcp.md)

**Русский** · Один бот с опросом, шесть инструментов, независимая подпись и закрытая связь между провайдерами. [Результаты и ограничения](reviews/v2.3-acceptance.ru.md).

**English** · One polling bot, six tools, independent approval and private cross-provider transport. [Evidence and limits](reviews/v2.3-acceptance.md).

**简体中文** · 单个轮询机器人、六个工具、独立签名及跨服务商私有链路。[结果与限制](reviews/v2.3-acceptance.zh.md)。

## 2.2 · [ADR-0022](docs/adr/0022-host-systems.md) · [KVM](experiments/topology/lab/PLATFORMS.md)

**Русский** · [Три системы amd64](reviews/v2.2-acceptance.ru.md) прошли установку агентом, обновление Coolify, восстановление на той же ОС и проверку рабочего узла. В сравнение вошли 5 400 ответов HTTPS при одинаковой нагрузке. Для Debian отдельно проверили Mini и перенос PostgreSQL с файлами. На [чистом VPS с публичным DNS](reviews/v2.2-provider.ru.md) проверили HTTPS, перезагрузку и повтор без изменений. Выберите [способ установки](docs/fit.ru.md) с учётом будущего обслуживания.

**English** · [Three amd64 systems](reviews/v2.2-acceptance.md) passed agent setup, Coolify updates, same-OS recovery and worker checks. We measured 5,400 HTTPS responses under the same workload. Debian also passed Mini and PostgreSQL transfer with files. A separate [clean VPS with public DNS](reviews/v2.2-provider.md) passed HTTPS, reboot and a zero-change platform replay. Choose an [installation method](docs/fit.md) that fits later maintenance.

**简体中文** · [三种 amd64 系统](reviews/v2.2-acceptance.zh.md)通过了智能体安装、Coolify 更新、同系统恢复与工作节点检查。相同负载下的对比共包含 5,400 次 HTTPS 响应。Debian 还通过了 Mini 与 PostgreSQL 及文件迁移测试。[配置公网 DNS 的全新 VPS](reviews/v2.2-provider.zh.md)通过了 HTTPS、重启和平台零变更复跑检查。请根据后续维护需求选择[安装方式](docs/fit.zh.md)。

## Solo VPS 2.x coverage

Each row is a delivery target. Only a linked acceptance record establishes what passed. The default remains one application VPS. Extending a team is opt-in. No milestone grants an agent production authority.

| Version | User outcome | Evidence required for that scope |
| --- | --- | --- |
| [1.3](reviews/v1.3-acceptance.md) | Prepare, service and replace a deployment worker (V3) | Fresh Ubuntu, independent administrator, deny public ports, deploy via Coolify, drain, revoke and replace with a distinct identity |
| [1.4](reviews/v1.4-acceptance.md) | Move a portable service, uploads and PostgreSQL with downtime (V3) | Restore on another host, compare data, fence the previous writer, rehearse interruption and rollback |
| [1.5](reviews/v1.5-acceptance.md) | Review one change per maintenance window (V3) | Explain compatible actions for Solo VPS, Coolify, Docker and Ubuntu, bind changes to the plan and recheck availability |
| [1.6](reviews/v1.6-acceptance.md) | Rebuild one guided installation from a protected copy (V3) | Empty target, independent SSH and registration, exact snapshot, application checks and explicit stop before handing off traffic |
| [1.7](reviews/v1.7-acceptance.md) | Delegate one signed Ubuntu security transaction (V3) | Signed actions with expiry, separation of owner and agent, replay and revocation tests |
| [1.8](reviews/v1.8-acceptance.md) | Compare application hosts and price a future node (V3) | Resource, price, performance and policy constraints, with a reason for every excluded node |
| [1.9](reviews/v1.9-acceptance.md) | Interpret receipts and check client compatibility (V2). Rehearse a planned worker interruption on a private pair (V3). | Four-hour probes, a planned worker power cycle, interrupted-operation fixtures and client compatibility |
| [2.0](reviews/v2.0-acceptance.md) | Start with a safe operator interface and run a small deployment (V3) | Rehearse the complete supported journey, publish migration, recovery and support boundaries, verify release assets |
| [2.1](reviews/v2.1-acceptance.md) | Record CPU and RAM on new hosts and verify one independent sensor on a private pair (V3) | Check the panel defaults, owner access, card, Logs, restart, backup timer and separate restore. Keep public DNS, the S3 provider and production authorization with the owner. |
| [2.2](reviews/v2.2-acceptance.md) | Install and recover on Ubuntu 24.04, Ubuntu 26.04 or Debian 13 amd64 (V3) | Keep the 2.1.1 client readable, verify worker identities, [one public install](reviews/v2.2-provider.md) and separate [package checks](docs/release-process.md). |

## Delivery plan

### v1.2.0 · Experimental server inventory

[One panel and multiple placement groups](docs/nodes.md) · V3 for registration, validation, replay and two deployments to one dedicated worker alongside the controller. V2 for multiple groups and interrupted requests. See [the worker checks and limits](reviews/v1.2-acceptance.md). The infrastructure owner retains ingress, private links and backups. Application placement stays in Coolify. Public address handoff and reversal still need an independent disposable provider setup.

### v1.1.0 · Existing infrastructure

[Controlled rehearsal](reviews/v1.1-acceptance.md) · V3 for custody, isolated restore, the recovered status reader and agent guides on Ubuntu 24.04 amd64. Offline owner evidence, route comparison and local registration retain their own V2 boundary. [ADR-0011](docs/adr/0011-existing-observer.md) separates observation from platform ownership.

Next, qualify independent exporters, authenticated provider receipts and a second cold move from an already recovered host. Production observation, live DNS, storage providers and any transfer of write authority require separate approval and evidence.

### v1.0.0 acceptance

| Order | Scope | Evidence required |
| --- | --- | --- |
| 1 | Production Mini · V3, bounded profile | Fresh and existing single to 1+1. One panel, protected origin, HTTPS, matching authority, access after reboot, agent notes, drift and concurrent writer rejection. |
| 2 | Agent Autopilot · V3, signed activation | Owner mandate, offline preview, expiry and identity checks, interruption at each effect, no duplicate actions, one compact result. |
| 3 | Automatic Recovery · V3, private standby | Prepare and probe the replacement privately. Stop at REPLACEMENT_READY. Prove a single writer, real restore rehearsal and isolation independently before extending automation to application data. |
| 4 | Stable release · v1.0.0 scope | Publish the compatibility matrix and exclusions. Recheck clean setup, application delivery, upgrade, backup, restore, docs domain, packaged skill, independent review, hosted CI and exact release history under the [release process](docs/release-process.md). |

**Historical v0.6.0 topology experiments** · [P0–P5 evidence and limits](reviews/agent-topology/PLAN.md) · V2 offline planning and simulated discovery. V3 on disposable Ubuntu 24.04 amd64 guests for the guarded transition, private routing, S3 recovery with operator intervention and client traffic rehearsal. The [P5 sample](experiments/topology/lab/MIGRATION.md) includes one failed request. Independent provider recovery, real Cloudflare, DNS cutover and additional application nodes remain open. The proposal does not change the single-host release gates.

| Priority | Outcome | State and acceptance gate |
| --- | --- | --- |
| 1 | Ask once, understand the host | DONE · V2 · Human status and [versioned JSON](docs/agents.md) for status, update preview and latest history. Unknown state, pending work and unavailable execution are distinct. |
| 2 | Reach the dashboard without CI/CD | EN/RU/ZH docs DONE · V2 · [Quick Start](docs/quick-start.md) ends at verified Coolify over HTTPS. The v1.0.0 guide covers both LTS releases. A fresh user replay remains open. |
| 3 | Guided fresh installation | [Wizard](docs/setup.md) V3 through `Dashboard ready` on an assisted Ubuntu 24.04 host and in the [Ubuntu 26.04 terminal lab](reviews/2026-12-17-solo-vps-test-lab.md). [Agent](docs/agents.md) SSH and browser steps reached V3 on a private 24.04 guest. The full published installer and an unaided walkthrough remain open. |
| 4 | Know what survives a move | [Offline inventory, local comparison and ordered rehearsal](docs/move.md) IMPLEMENTED · V2 · Rehearse one application, PostgreSQL and an upload volume on a disposable replacement with the same LTS and Coolify version before changing the recovery contract. |
| 5 | Stay current after missing releases | [Version comparison](docs/operations/updates.md) V2 for source staging and skipped patches. [Stable interruption and resume](reviews/2026-12-17-solo-vps-test-lab.md) V3 for the single 4.7.10 → 4.7.11 pair on Ubuntu 24.04. |
| 6 | Share a reproducible problem | IMPLEMENTED · V2 · [Local Markdown draft](docs/agents.md) for seven queries, including setup, move and next. Publishing requires separate owner authorization. |
| 7 | Decide what to do after an interruption | IMPLEMENTED · V2 · [One read-only answer](docs/agents.md) compares the host and the last report. [Ten cases and agent exercise](reviews/2026-12-15-operator-next.ru.md). Diagnostics and a compact agent decision added. Owner replay pending. |
| 8 | Reach the right guide and estimate costs | IMPLEMENTED · V2 · Eight overview links, [CI budget](docs/ci-ghcr.md) and [recovery worksheet](docs/operations/after-basic-setup.md) tested in Chrome in English, Russian and Simplified Chinese. PR cancellation needs hosted confirmation. |
| Docs | Follow a guide on desktop or mobile | V3 · [Public guides](https://docs.solo-vps.smisla.net/) on Cloudflare Workers Static Assets. Article hashes, the search index, legacy anchor redirects and the 404 response were checked at `dd748eb`. [COSS UI documentation](docs/documentation-site.md) built in strict mode with 45 guides in English, Russian and Simplified Chinese (135 pages). For v1.2, Chromium checked navigation from each homepage to the inventory guide at three widths. Earlier checks covered search, language switching and copying a command with a substituted IP. A clean-host replay of the revised instructions remains open. |
| Parallel | Review Coolify releases | [4.7.10 → 4.7.11](reviews/2026-12-15-coolify-4711-source.ru.md) source and amd64 image review V1, offline tooling V2. Keep Reviewed at 4.7.10 pending separate qualification. |
| Parallel | Separate maintenance work | [Six local patches](reviews/2026-12-15-maintenance.ru.md) replayed from v0.2.9 · V2. [Example container](reviews/2026-12-15-docker-lab.ru.md) built and restarted on Docker 28 and 29 in isolation · V3 for the example. Hosted CI, GHCR and Pages checks remain open. |
| Parallel | One confirmed manual update | [Uninterrupted Stable update](reviews/2026-12-17-coolify-stable-4711.md) V3 without applications. [Private VMs](reviews/2026-12-17-solo-vps-test-lab.md) covered interruption with a file and PostgreSQL, refusal during deployment and an uninterrupted update with a Coolify-managed application. |

**Version evidence (2026-12-15, V2).** GitHub and clean v0.2.7/v0.2.9 checkouts confirmed the two-step 4.7.3 → 4.7.8 → 4.7.10 path and the gap after 4.5.3. Upstream 4.7.11 remained advisory. With simulated host responses, the CLI preserved registration and history. A local Ansible fixture checked Sentinel and the Ubuntu reboot marker. No real VPS update was attempted.

**Move evidence (2026-12-15, V2).** A [workstation exercise](reviews/2026-12-15-move-lab.ru.md) covered PostgreSQL, uploads and local restic readback. The [Docker lab](reviews/2026-12-15-docker-lab.ru.md) restored a row and its file into empty volumes. Optional `--check-copy` blocked the wrong archive and preserved the stop for missing restore evidence. External copies, successful restores and image pulls still require owner evidence. No live move or traffic switch was exercised.

**Guided setup evidence (2026-12-17, V3).** The [assisted Ubuntu 24.04 run](reviews/2026-12-17-guided-ubuntu-24.md) at `2e51e4a` passed the SSH handoff, HTTPS sign-in, Sentinel and all final checks. Fresh Traefik 3.8.2 differs from the reviewed 3.7.16 upgrade identity. Qualify the new proxy separately before using it for managed updates.

**Read-only CLI evidence (2026-12-15, V2).** In an isolated test, registration used the official v0.2.9 checkout. With simulated Ansible responses, the actual launcher reported ready, active reservation, version drift, unavailable host and stale data in 656–802 bytes per JSON status. The published release plan returned `NO_OP`. Registration, journal and report files remained unchanged across reads. Source CI and strict EN/RU docs build passed. The optional Compose configuration test passed separately. The separate next-step exercise measured response tokens on simulated hosts.

**Historical installation baseline.** [v0.2.9](releases/v0.2.9.md) targets Ubuntu 24.04 with Make. Coolify 4.7.8 → 4.7.10 passed [bounded production V5](reviews/2026-11-29-coolify-4710-production.md). This excludes a new clean-install V4, deployment smoke test and independent restore. A local checkpoint was retained. No additional off-site backup was created. The recorded OS reboot was pending.

**Earlier Ubuntu 26.04 evidence.** [Ubuntu 26.04 clean setup](reviews/2026-11-27-ubuntu-lts-runtime.ru.md) reached HTTPS, Sentinel and an idempotent rerun with Coolify 4.7.8 at V3. See the [read-only CLI evidence](reviews/2026-11-27-cli-read-runtime.ru.md) and [original task plan](reviews/2026-11-27-cli-task-plan.ru.md). The launcher can fetch a verified release with a compatible CLI for installation. The v0.3.0 launcher cannot activate an update or resume a platform change through the public CLI.

---

**Compatibility.** [Traefik 3.8.2](reviews/2026-12-17-traefik-382.md) was healthy on the fresh installation. Automatic changes remain blocked. The 3.7.16 upgrade baseline is unchanged.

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

- **There is exactly one VPS** in the default single profile. Mini adds one trusted ingress and optionally a predeclared standby. Neither runs another Coolify instance.
- The controller and recovery-secret source is the normal **home workstation (Windows or Linux)**.
- GitHub/GHCR, object storage, Grafana Cloud and uptime monitoring are managed external services.
- Disposable validation guests remain separate from the supported production hosts.
- Team access-control automation and shell customization remain post-`v0.1.0` work.

---

## 2. Platform execution research

CLI-11/12 remain open. [D4](reviews/2026-12-01-cli12-dynamic-network-admission-proposal.ru.md) and the [proxy trials](reviews/2026-11-28-cli-proxy-completion-runtime.ru.md) cover bounded 4.7.10 upgrade, rollback, contention, SSH loss and checkpoint recovery on both LTS releases. An unknown result retains the reservation. Endpoint changes across reboot still restrict recovery. The native adapter remains disabled.

[D5.3A.1](reviews/2026-12-01-cli12-typed-reservation-v2.ru.md) delivered typed reservations with exact predecessor checks and a bounded V3 migration on Ubuntu 26.04. [D5.3A.2](reviews/2026-12-01-cli12-platform-executor-design.ru.md) still needs the scoped Ansible runner, verified bundle and external probes. [D5.3B](reviews/2026-12-01-cli12-platform-startup-closure.ru.md) separately needs proof of startup and queued job completion, including delayed failure and lost receipts. Until then, keep the manual release-specific path and never assume a timeout releases a pending operation.

---

## 3. Release gates

- v0.5.0 recovery V3 · The [Ubuntu 24.04 test](reviews/2026-12-21-management-recovery.md) at `3a3d0d8` covered the same-image Traefik 3.8.3 restart, new machine and SSH identity, plan and approval, metadata rollback, repeat registration, Stable status, encrypted backup and a separate 4.7.11 → 4.7.13 update. The test used a private address, test CA and an unpublished-release fixture. Public Tunnel routing and this update with Sentinel 1.1.10 remain open.
- v0.4.1 status V3 · On a registered guided Ubuntu 24.04 amd64 host, v0.4.0 reported Coolify and Traefik drift. The patched checkout at `efbe1ff` returned fresh Stable status and `next` returned `NONE` with Coolify 4.7.11 and Traefik 3.8.2. Registration, the Stable record and container start times stayed unchanged. Reviewed planning retains its own version checks.
- v0.4.1 host V3 · New private Ubuntu 26.04 and 24.04 guests at `3574e01` passed clean install, admin login before and after SSH hardening, root login denial, verify, audit and a second bootstrap with zero changes. A third guest on 26.04 passed the [Reviewed 4.7.8 → 4.7.10 interruption and resume rehearsal](docs/release-process.md) and preserved application data across a reboot.
- For v0.4.0 only, the owner accepted controlled VM evidence for the clean-host and lifecycle gates. [Private KVM guests](reviews/2026-12-17-solo-vps-test-lab.md) covered clean Ubuntu 26.04 installation and replay, Reviewed 4.7.8 → 4.7.10 with forward resume, interrupted Stable on Ubuntu 24.04 with a sample workload and both matching-version replacements. The tests used development revisions and private networking.
- A browser triggered a real deployment of a pinned Nginx image through Coolify. The private network exercises do not cover public DNS and certificate issuance, the application GitHub Actions/GHCR pipeline, off-site backup service delivery, provider rescue or independent alert delivery.
- The [release process](docs/release-process.md) retains the earlier V3 scope for unchanged host operations. Confirm tag resolution and the installed launcher after publication.
- Repeat affected clean-host scenarios before extending support. Keep the [original V4 replay](reviews/2026-09-28-clean-user-replay.md) distinct from later controlled tests.
- Require hosted CI, the documentation domain, verified canonical links, exact-source history and archive checks including independent secret scanning, release dry-run and review before tagging a new release.
- The 2.2 setup skill pins the release for all three amd64 systems. Check contents, checksums and public tag resolution separately from the owner-file installation. Preserve the Ubuntu 24.04 limit for the historical v2.1.1 skill.
- Keep recovery, optional services, IPv6 reachability and browser walkthrough evidence separate. Historical [backup export](reviews/2026-10-10-coolify-backup-export-runtime.md) and [local capture](reviews/2026-10-10-local-coolify-backup-runtime.md) qualify only those scenarios.

### Explicitly deferred

- developer/team onboarding, dev/prod permissions and offboarding workflow;
- optional shell tools, zsh profiles and theme catalog;
- additional observability components;
- Tailscale, error tracking and database administration UI;
- more than one application node, HA, Kubernetes/Nomad and self-hosted S3.

---

## 4. Critic-review state

| Finding | State | Current evidence / remaining work |
| --- | --- | --- |
| CRIT-001 backup/restore/DR | RECOVERY PASS / V3 | Clean replacement host rebuilt from off-VPS inputs; Coolify, PostgreSQL, immutable app, HTTPS, new restic snapshot and restore-test passed; optional recovery stays V3 |
| CRIT-002 failed deploy rollback | DONE / V3 | failed immutable candidate restores the known-good image; database rollback excluded |
| CRIT-003 workstation admin key | DONE / V3 | independent human key, sudo, root denial and hardening gate proven |
| CRIT-004 hosted self-CI / clean target | HISTORICAL CORE V4 / HOSTED PASS | Exact 0.2.3 release CI/Pages passed. Controlled clean-host checks passed on both LTS releases at V3. The 26.04 wizard used a private network adapter and synthetic onboarding. |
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
| M9 — Coolify Installation Backend | P1 | DONE / BOUNDED | Coolify 4.7.10 guided install V3 on 24.04 and in a private 26.04 VM. Original V4 remains separate. |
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
| M20 — Automated Integration Testing | P2 | CORE REPLAY PASS / PATCH V3 | Original V4 and exact 0.2.3 hosted checks retained. Clean guests on 24.04 and 26.04 repeated bootstrap and platform installation with zero changes. |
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

The disposable lifecycle, whole-target outage and lost-VPS reconstruction scenarios have V3 evidence. The independent public core route and platform idempotency have historical V4 evidence. The corrected 4.4.0 run and the assisted 4.7.10 wizard run each have separate V3 evidence. An unaided walkthrough of the current source remains open.

A single host remains sufficient for the default profile. Mini qualification requires a separate ingress.

---
