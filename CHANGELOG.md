# Changelog

This file records user-visible Solo VPS changes intended for tagged releases.

Published versions are listed in [GitHub Releases](https://github.com/smisla-net/solo-vps/releases).

## [Unreleased]

## [2.4.1] - 2027-01-02

- **Русский** · Для сервера приложений с отдельными сборками Git можно явно закрепить роль Coolify `both`. Solo MCP запускает готовые образы по digest.
- **English** · Pin the Coolify `both` role explicitly on application hosts with separate Git builds. Solo MCP runs digest-pinned images.
- **简体中文** · 可为另有 Git 构建任务的应用主机显式锁定 Coolify 的 `both` 角色。Solo MCP 运行按摘要锁定的镜像。

- **Русский** · При [передаче контроллера](docs/regional.ru.md) можно сверить один заранее зафиксированный пилотный сайт вместе с полной описью переноса.
- **English** · [Controller handoff](docs/regional.md) can verify one previously recorded pilot site alongside the full migration inventory.
- **简体中文** · [移交控制器](docs/regional.zh.md)时可在完整迁移清单之外核对一个预先记录的试点站点。

## [2.4.0] - 2027-01-02

### Русский

- [Один Coolify, отдельный вход и несколько серверов приложений](docs/regional.ru.md). Вызовите `solo_cluster` для обзора CPU, RAM и диска. Для планирования передайте `solo_plan` регион или имя узла. Профиль проверяет назначение, сеть Docker и заданный регион копий. Для сервера за NAT есть закрытый SSH-канал. Обычная установка на один VPS остаётся доступной.
- В обычном профиле запись доступна для `poll`. Региональный профиль добавляет `site` для закрытого приложения на порту 8080. Домен и публичный HTTPS проверяйте отдельно. Начинайте с `solo_start`, для свежих данных вызовите `solo_status`. [Проверки и ограничения](reviews/v2.4-acceptance.ru.md).

### English

- [One Coolify panel, separate ingress and multiple application servers](docs/regional.md). Call `solo_cluster` for CPU, RAM and disk readings. Give `solo_plan` a region or node. The profile checks the destination, Docker network and declared backup region. A private SSH link reaches servers behind NAT. A single VPS remains the default.
- The default profile supports writes for `poll`. A regional profile adds `site` for a private application on port 8080. Check DNS and public HTTPS separately. Start with `solo_start` and use `solo_status` for a fresh observation. [Checks and limits](reviews/v2.4-acceptance.md).

### 简体中文

- [一个 Coolify 控制面板、独立入口与多台应用服务器](docs/regional.zh.md). 调用 `solo_cluster` 查看 CPU、内存和磁盘情况。向 `solo_plan` 指定区域或节点。配置会检查部署目标、Docker 网络和声明的备份区域。通过专用 SSH 通道可连接 NAT 后的服务器。默认仍为单机部署。
- 默认配置允许为 `poll` 写入。区域配置增加 `site`，可管理端口 8080 上的私有应用。域名和公网 HTTPS 须单独验证。先调用 `solo_start`，再用 `solo_status` 获取实时信息。 [验证范围与限制](reviews/v2.4-acceptance.zh.md).

## [2.3.0] - 2027-01-01

### Русский

- [Solo MCP](docs/mcp.ru.md) помогает агенту выбрать подключения и запустить один бот с опросом через Coolify. Владелец отдельно подписывает запуск, остановку и возврат образа. Появились проверки GitHub Actions и DNS.
- [Закрытый канал через NAT](docs/nat-link.ru.md) соединяет два узла разных провайдеров. Для повторного запуска нужен внешний диспетчер. [Условия проверки](reviews/v2.3-acceptance.ru.md).

### English

- [Solo MCP](docs/mcp.md) guides connection setup and runs one polling bot via Coolify. The owner signs launch, stop and image rollback separately. Added GitHub Actions and DNS checks.
- [A private link across NAT](docs/nat-link.md) connects hosts at separate providers. Reconnect uses an external supervisor. [Test scope](reviews/v2.3-acceptance.md).

### 简体中文

- [Solo MCP](docs/mcp.zh.md) 帮助选择连接并通过 Coolify 部署单个轮询机器人。启动、停止和镜像回滚由所有者分别签名。新增 GitHub Actions 和 DNS 检查。
- [跨 NAT 私有链路](docs/nat-link.zh.md) 连接不同服务商的节点，重连由外部进程管理器负责。[测试范围](reviews/v2.3-acceptance.zh.md)。

## [2.2.0] - 2027-01-01

### Русский

- Снова действует [Apache-2.0](LICENSE). Можно настраивать серверы для клиентов и не публиковать свои доработки. С 2027-01-01 [отдельное разрешение](LICENSES/Solo-VPS-grant.md) охватывает и авторские изменения в `v1.7.0`–`v2.1.1`. Сторонние материалы сохраняют свои условия.
- Один [мастер установки](docs/setup.ru.md) и один навык для Debian 13, Ubuntu 26.04 LTS и Ubuntu 24.04 LTS на amd64. Перед изменениями агент сверяет систему и требует подтверждения доступа к консоли.
- Агент останавливается до создания записи DNS при сбоях служб systemd или ошибках установленного `logrotate`. Обе проблемы проявились на [образе провайдера](reviews/v2.2-provider.ru.md).
- Рабочие узлы, графики, обновления, перенос и восстановление проверяют профиль ОС. Старый профиль рабочего узла v1 по-прежнему означает Ubuntu 24.04.
- В [отчёте об испытаниях](reviews/v2.2-acceptance.ru.md) можно сравнить память, диск, CPU и задержку HTTPS на одних и тех же приложениях и проверить расчёты по исходным замерам.

### English

- Solo VPS returns to [Apache-2.0](LICENSE). You can charge for setup and keep your changes private. From 2027-01-01 an [additional grant](LICENSES/Solo-VPS-grant.md) also covers the author’s changes in `v1.7.0` through `v2.1.1`. Third-party terms still apply.
- One [setup wizard](docs/setup.md) and one setup skill cover Debian 13, Ubuntu 26.04 LTS and Ubuntu 24.04 LTS on amd64. The agent checks the system and requires confirmed console access before making changes.
- Failed systemd units or errors in an installed `logrotate` policy stop the agent before DNS creation. We observed both problems on a [provider image](reviews/v2.2-provider.md).
- Workers, charts, updates, transfers and recovery check the OS profile. Existing worker v1 profiles still mean Ubuntu 24.04.
- Compare memory, disk, CPU and HTTPS latency with the same applications in the [test report](reviews/v2.2-acceptance.md). The measurements are included for independent replay.

### 简体中文

- Solo VPS 恢复采用 [Apache-2.0](LICENSE)。您可以为客户提供收费部署服务，并保留私有修改。自 2027-01-01 起，[补充授权](LICENSES/Solo-VPS-grant.md) 也适用于作者在 `v1.7.0` 至 `v2.1.1` 中的原创修改（含首尾版本）。第三方材料仍适用各自条款。
- 同一套[安装向导](docs/setup.zh.md)与安装技能支持 amd64 上的 Debian 13、Ubuntu 26.04 LTS 和 Ubuntu 24.04 LTS。变更前，智能体会核对系统并要求确认恢复控制台可用。
- 若 systemd 服务失败或已安装的 `logrotate` 策略有误，智能体将在创建 DNS 记录前停止。我们在[供应商镜像](reviews/v2.2-provider.zh.md)中遇到了这两种问题。
- 工作节点、图表、更新、迁移与恢复都会验证系统配置。原有工作节点 v1 配置仍表示 Ubuntu 24.04。
- [测试报告](reviews/v2.2-acceptance.zh.md)对比了相同应用下的内存、磁盘、CPU 和 HTTPS 延迟，并提供原始测量数据以供复核。

## [2.1.1] - 2026-12-29

### Русский

- Клиент и навык установки находят официальный репозиторий по постоянному ID GitHub и сверяют владельца. Это позволяет проверять релизы и готовить обновления при переходе с `paracosm17` на `smisla-net`.
- [Обновление клиента](docs/command-reference.ru.md#github-owner) сохраняет прежние регистрации, отчёты и адреса Git. Для выбора другой рабочей копии по-прежнему нужен отдельный план.

### English

- The CLI and setup skill discover the official repository by GitHub ID and verify the owner. Release checks and update preparation support the move from `paracosm17` to `smisla-net`.
- [Refreshing the launcher](docs/command-reference.md#github-owner) preserves registrations, reports and Git remotes. Selecting another working checkout still requires a separate plan.

### 简体中文

- 命令行客户端和安装技能通过固定的 GitHub ID 查找官方仓库并核对所有者。仓库从 `paracosm17` 迁移到 `smisla-net` 时，仍可检查版本并准备更新。
- [更新启动器](docs/command-reference.zh.md#github-owner)会保留现有注册记录、报告和 Git 远程地址。切换工作副本仍需单独审批计划。

## [2.1.0] - 2026-12-29

### Русский

- Новая панель сразу собирает историю CPU и RAM. `charts local` проверяет свежие точки Coolify и SQLite. Переход с 2.0.0 сохраняет действующие настройки.
- Для независимого сервера без Docker появились датчик и закреплённая карточка в Coolify. После одобрения планов у владельца есть защищённая страница, краткие графики в Logs и проверка `charts check`. Функция экспериментальная.
- В новом профиле Restic графики входят в копию S3. `chart-list` и `restore-charts` позволяют проверить отдельное восстановление. [Инструкция](docs/charts.ru.md) · [Испытания](reviews/v2.1-acceptance.ru.md)

### English

- A new panel starts recording CPU and RAM history. `charts local` checks fresh samples in Coolify and SQLite. Moving from 2.0.0 preserves existing settings.
- An independent server without Docker can use a sensor and starred Coolify service. After plan approval the owner has a protected page, trends in Logs and a `charts check` probe. This feature is experimental.
- New Restic profiles include charts in S3 backups. `chart-list` and `restore-charts` support isolated restore checks. [Guide](docs/charts.md) · [Tests](reviews/v2.1-acceptance.md)

### 简体中文

- 新面板默认采集 CPU 和内存历史。`charts local` 检查 Coolify 和 SQLite 的最新采样。从 2.0.0 升级时保留现有设置。
- 不运行 Docker 的独立服务器可使用传感器和 Coolify 置顶服务。计划获批后，所有者可使用受保护页面、Logs 趋势和 `charts check` 检查。此功能仍处于实验阶段。
- 新 Restic 配置将图表存入 S3 备份。`chart-list` 和 `restore-charts` 支持隔离恢复检查。[指南](docs/charts.zh.md) · [测试](reviews/v2.1-acceptance.zh.md)

## [2.0.0] - 2026-12-28

### Русский

- Команда `solo-vps agent` находит задачи и памятки, а также разбирает сохранённые ответы без сети. Работает в компактном клиенте и полной копии исходников.
- Справка `solo-vps agent --help` по умолчанию на русском. Язык выбирается через `SOLO_VPS_LANG`. Поля JSON и коды причин сохраняются на всех трёх языках.
- Для установленной системы есть отдельный навык `solo-vps-operator`. Первоначальная установка по-прежнему поставляется отдельным архивом со своими требованиями.
- В [руководстве оператора](docs/orientation.ru.md) и [отчёте о совместимости](reviews/v2.0-acceptance.ru.md) описаны один контроллер Coolify, два дополнительных сервера приложений, проверка и откат.

#### Совместимость

- Базовая установка по-прежнему рассчитана на один VPS с Ubuntu. У регистрации серверов, подписанного обслуживания, переноса и закрытого восстановления свои условия. Начатые операции завершайте версией, создавшей план.

### English

- Start with `solo-vps agent` on the compact controller or the full checkout. Discover tasks, check local guides and interpret a saved result without contacting the network.
- Run `SOLO_VPS_LANG=en solo-vps agent --help` to see English help. The default language is Russian. JSON fields and reason codes stay the same in all three languages.
- Use the separate `solo-vps-operator` skill for an existing installation. The setup skill keeps its own archive and prerequisites.
- Follow the [operator walkthrough](docs/orientation.md) and the [2.0 compatibility record](reviews/v2.0-acceptance.md) for one Coolify controller, two deployment workers, verification and rollback.

#### Compatibility

- The base installation still targets one Ubuntu VPS. Worker registration, signed maintenance, migration and private recovery retain their own limited profiles. Existing operations must finish with the version that created their plan.

### 简体中文

- 在精简客户端或完整源码中运行 `solo-vps agent`，离线查找任务、读取本机指南并解读已保存的响应。
- 运行 `SOLO_VPS_LANG=zh-CN solo-vps agent --help` 查看简体中文帮助。默认语言为俄语，三种语言使用相同的 JSON 字段和原因代码。
- 现有系统可使用独立的 `solo-vps-operator` 技能。首次安装的技能仍有单独的归档和前置条件。
- [操作指南](docs/orientation.zh.md)和[兼容性记录](reviews/v2.0-acceptance.zh.md)涵盖一个 Coolify 控制器、两台部署工作节点、验证和回退。

#### 兼容性

- 基础安装仍面向一台 Ubuntu VPS。节点注册、签名维护、迁移和隔离恢复各有适用条件。请用生成计划的版本完成未结束的操作。

## [1.9.0] - 2026-12-28

### Added

- Explain one saved maintenance, delegated job, migration or rebuild status offline with [receipt diagnostics](docs/receipts.md). Keep existing live diagnosis separate.
- Record individual results and resource checks for [a timed two-guest exercise](reviews/v1.9-acceptance.md), including the interruption and return of a deployment worker.

### Changed

- Load YAML support only when a manifest or host configuration needs it. Receipt diagnostics work without site packages. Verification still requires PyYAML.

## [1.8.0] - 2026-12-28

- Compare private placement options using passive CPU, memory and disk readings, comparable path timings and an owner-supplied monthly budget.
- Combine one round of role, price and workload evidence with a declared panel snapshot or a separate read-only `nodes status` projection.
- Explain exclusions and separate a proposed server's forecast from measured options. Keep automatic changes out of the Advisor workflow.

## [1.7.0] - 2026-12-28

- Ship the [personal use terms](LICENSE) for new contributions alongside the [earlier Apache terms](LICENSES/Apache-2.0.txt). The baseline is v1.6.0.
- [Authorize one Ubuntu security update](docs/delegation.md) with a separate signing key and a dedicated agent account. Limit each request to one package plan, host, boot and time window.
- Recheck permission after download and refuse expired, revoked or changed instructions. Serialize admission with owner revocation.
- Read the installer outcome separately from the verified package versions. Reconcile a lost reply without starting a second installation.
- See [the release scope](releases/v1.7.0.md) and [the approval and interruption tests](reviews/v1.7-acceptance.md).

## [1.6.0] - 2026-12-27

- [Rebuild a small guided Coolify host](docs/rebuild.md) from an encrypted generation that covers the panel and every declared Portable PostgreSQL service and upload.
- Plan one maintenance outage. Verify the exact copy independently and isolate an empty replacement across a reboot before transferring data.
- Keep the new administrator and local panel SSH key. Verify the saved settings, databases, uploads and service health before opening each private writer.
- Check interrupted operations by phase and write access. Stop on ambiguous imports and require a new approval to resume a staged opening after reboot. Public traffic stays under owner control.
- See [the release scope](releases/v1.6.0.md) and [recovery evidence](reviews/v1.6-acceptance.md).

## [1.5.0] - 2026-12-27

- [Review one maintenance step](docs/maintenance.md) for a compatible Solo VPS checkout, a Coolify Stable patch, Docker or selected Ubuntu security packages.
- Inspect the running engine, panel and container checks. See package versions, scope, blocked candidates and outstanding work outside the supported profile.
- Resume verification after an interruption without repeating a completed package install. Keep an unknown or failed installer result visible separately.
- Use the existing administrator registration to select a compatible staged release or return to a retained one. The launcher and root checkout stay in place.
- See [the release scope](releases/v1.5.0.md) and [the rehearsal](reviews/v1.5-acceptance.md).

## [1.4.0] - 2026-12-27

- [Move a compatible Coolify service](docs/portable.md) between two existing application hosts. Stage PostgreSQL and uploads together and compare the restored copy before assigning the writer.
- Choose activation or a return to the source. The CLI keeps the old service closed after release and reports the direction even if the application health check fails.
- Keep an encrypted transfer file outside both hosts. Reissue it from a verified sealed source after local loss.
- See [the release notes](releases/v1.4.0.md) and [the isolated rehearsal](reviews/v1.4-acceptance.md) for the application contract, interruption tests and routing limits.

## [1.3.0] - 2026-12-27

- [Prepare a dedicated Ubuntu worker](docs/workers.md) for a shared Coolify team. Keep administrative login and application deployment on separate SSH listeners.
- Check the host independently of registration. Suspend the private deployment listener during maintenance. Retire a drained worker without removing its volumes or changing the gateway.
- Keep a durable host receipt, require explicit approval for each transition and publish worker-specific agent guides.
- If the Galaxy API returns a server error during setup, verify the exact community.general source archive before installing it offline.
- See [release scope](releases/v1.3.0.md) and [the rehearsal](reviews/v1.3-acceptance.md).

## [1.2.0] - 2026-12-26

- Inspect a [server inventory](docs/nodes.md) offline and group application servers within one Coolify team. Keep entry hosts outside the panel's deployment access.
- Register a prepared worker on Coolify 4.7.13 from the full source checkout with an approved plan, a pinned SSH key, an independent dispatch record and optional validation. Reconcile uncertain outcomes without resending the creation request.
- Distinguish public wildcard previews from ticket-protected windows in the existing infrastructure report.
- Update the single-host setup skill and guides in English, Russian and Simplified Chinese. See [release limits](releases/v1.2.0.md) and [test evidence](reviews/v1.2-acceptance.md).

## [1.1.0] - 2026-12-26

- Preserve the registration chain of a previously recovered Stable installation. Check the encrypted copy by restoring its exact generation in isolation.
- Review [existing infrastructure](docs/existing.md) offline. See which facts are missing, stale or in conflict. Register an observer locally without changing who runs the network, applications or backups.
- Compare status on a recovered host with the pinned legacy reader and switch the reader back without changing either installation record.
- Preview and publish external node guides and optional home pointers separately. Preserve existing files. Try `bin/solo-vps fleet demo` before providing any data.
- See [compatibility and limits](releases/v1.1.0.md) and [rehearsal evidence](reviews/v1.1-acceptance.md).

## [1.0.0] - 2026-12-26

- Keep one Coolify server or add [one dedicated HTTPS entry point](docs/mini.md) for an application on the qualified Ubuntu 24.04 amd64 profile.
- Leave local AGENTS.md and INFRA.md notes and inspect them without fetching secrets. Preserve existing home-directory notes.
- Approve an exact Mini plan with a short-lived owner signature. Resume during the approval window and reconcile completed operations without replaying them. After expiry the owner reviews and resumes an interrupted activation manually.
- Prepare a predeclared replacement over a private Unix socket. Check the live application while the main entry point is unavailable. The owner retains public traffic transfer and data recovery.
- Keep single-host plays mutually exclusive with Mini through the last handler. Recover an interrupted claim after verified controller shutdown, receipt review and reboot.
- Read the [new documentation](https://docs.solo-vps.smisla.net/) in three languages and [check the supported versions](releases/v1.0.0.md).

## [0.6.0] - 2026-12-26

- Explore a separate HTTPS entry point with the [offline topology planner](experiments/topology/README.md). Use sample JSON to preview routes and agent instructions. The [discovery demo](experiments/topology/discovery/README.md) shows what happens when an inventory is stale, incomplete or unavailable.
- Add disposable KVM exercises for routing, recovery and migration. These tools live under `experiments/`. The public CLI, Ansible roles and setup skill continue to target one VPS.
- Use the redesigned English, Russian and Simplified Chinese guides with search, language switching, copyable commands and recovery worksheets. The [setup skill](skills/solo-vps-setup/SKILL.md) now selects v0.6.0. See [release scope](releases/v0.6.0.md).

## [0.5.0] - 2026-12-21

- Add [management recovery after a cold move](docs/move.md#recover-management-after-a-cold-move) for a healthy Coolify Stable 4.7.11 installation on Ubuntu 24.04 amd64. Preview, approve an exact plan, verify the new registration and roll back its metadata before another operation starts.
- Bind the new host to its own machine identity, SSH host key and verified image. Preserve the old controller history separately. Keep the current installation and application data in place.
- Recognize the matching Traefik 3.8.3 image in Stable checks and pin that running image on a required first restart by the setup skill. Support an explicit Cloudflare Tunnel route for a recovered panel. Continue to require direct DNS by default.
- Update the [setup skill](skills/solo-vps-setup/SKILL.md) and English and Russian guides for v0.5.0. See [scope and limitations](releases/v0.5.0.md).

## [0.4.1] - 2026-12-17

- Fix false `VERSION_DRIFT` after a verified Stable patch on guided Ubuntu 24.04 amd64. `status` and `next` recognize a protected record that matches the running Coolify image and compatible components. Successful Stable status adds `"channel":"stable"` to JSON and shows the Reviewed baseline in text.
- Report interrupted Stable work as pending and distinguish health failures from image mismatches. Reviewed planning, release pins and host update behavior remain unchanged.
- Update the [setup skill](skills/solo-vps-setup/SKILL.md) and EN/RU instructions for v0.4.1. See [release scope and limitations](releases/v0.4.1.md).

## [0.4.0] - 2026-12-17

**Coolify Stable and the Ubuntu Test Lab.** See [validation and known limits](releases/v0.4.0.md). The updated [setup skill](skills/solo-vps-setup/SKILL.md) selects v0.4.0 on Ubuntu 24.04 amd64. The guided wizard supports both Ubuntu 26.04 LTS and 24.04 LTS.

- Fix workstation setup stopping on a comment before the SSH host key, a hidden Coolify server link or repeated Sentinel labels. Keep one verified key, reject conflicting server targets and confirm status inside the Sentinel overview. Add an optional Chromium onboarding run on a private Ubuntu 24.04 guest.
- Exercise Stable against a real Coolify deployment. Planning stopped while the job ran. The deployed Nginx container survived the 4.7.10 → 4.7.11 update, reboot and platform replay on the private guest.
- Stop Coolify recovery before taking services offline when backup and replacement versions conflict. Check managed markers, image tags and digest pins when present. Use the replacement's local Docker socket and reuse its installed images after checking the effective Compose model and panel image ID.
- Add a [private QEMU/KVM test lab](docs/testing.md#solo-vps-test-lab) for clean Ubuntu 24.04 and 26.04 guests, interrupted Coolify updates and replacement recovery. Disposable SSH and Ansible checks isolate the guest from inherited controller settings.
- Allow cancellation of an unchanged Stable plan before the container switch. Refuse ambiguous container state, preserve completed proxy operations and skip automatic platform repairs after a Stable patch. A new installer can complete a CLI bundle staged by v0.3.0 for the same commit.
- Add an opt-in Stable channel for Coolify patches on guided hosts. It requires approval of the exact plan, records a local checkpoint and supports forward resume. [4.7.10 → 4.7.11](reviews/2026-12-17-coolify-stable-4711.md) passed on Ubuntu 24.04 without workloads. A [separate VM](reviews/2026-12-17-solo-vps-test-lab.md) exercised interruption and resume with a sample workload. Pre-update and migrated backups were restored on distinct private guests running matching versions. Public recovery after Stable remains unqualified. The default Reviewed channel is unchanged.
- Create Ansible tools with private permissions and repair historical group write access under the owner-only default data root during runtime setup.

## [0.3.0] - 2026-12-17

**Limited release for Ubuntu 24.04.** See [validation and limits](releases/v0.3.0.md).

### Added

- Experimental [workstation setup skill](skills/solo-vps-setup/SKILL.md) with a private configuration file, independent SSH login checks, first-owner browser automation and HTTPS/Sentinel verification.
- Guided initial setup and a Linux controller CLI with status, history, private issue drafts and read-only recommendations. The controller can install a compatible published launcher by tag and refresh it from an official checkout.
- Optional off-site backup wizard with a dry preview, explicit execution, timer guards and a restore test before daily scheduling. Application databases and uploads still need independent protection.
- Offline move inventory with copy verification and ordered rehearsal steps for shared databases, files and immutable application images.
- Evidence-based diagnostics, a compact agent decision, a one-shot dependency comparison and a verified source staging workflow with interruption reporting.

### Changed

- Restore boot activation on images that mask UFW. Verify both the live firewall and its persistent service state so the first reboot cannot silently invalidate a passing check.
- Pin test and recovery restores to the selected full snapshot ID. Keep the reviewed Coolify integration at 4.7.10. Update controller tooling and the sample application. Add a bounded main-only cache export to the application template.
- Explain why the observed healthy Traefik 3.8.2 can serve a new installation while the upgrade manifest stays at 3.7.16. Recognize the exact observed Sentinel 1.1.10 for read-only verification on amd64. Keep automatic transitions blocked.

### Evidence limits

- Assisted Ubuntu 24.04 setup reached a verified dashboard. Independent clean installation of this tag, unattended skill replay, Ubuntu 26.04, an idempotent rerun, provider-backed backup and restore, and upgrade recovery remain open. Source staging does not activate the platform. Automatic updates and migration cutover remain unavailable.

## [0.2.9] - 2026-11-29

### Changed

- Update the reviewed Coolify integration from **4.7.8 to 4.7.10**. All three managed upstream Compose/environment artifacts are byte-identical to 4.7.8 and retain their verified SHA-256 values; no database migration files were changed. Sentinel 1.1.5 and the existing Traefik 3.7.16 proxy remain unchanged.
- Document 4.7.9 Compose network/Traefik changes and 4.7.10 Pi-hole DNS binding, PR-preview Git credential scope, dependency security, Compose serialization and deployment queue behavior.
- Bounded production V5 on the maintained VPS: guarded upgrade `ok=141 changed=9 failed=0`; `verify-coolify` `ok=57`, `verify` `ok=164`, `audit` `ok=96`, all with `changed=0 failed=0`. Dashboard HTTPS and loopback health returned 200; 17/17 containers remained running. See [production evidence](reviews/2026-11-29-coolify-4710-production.md).

### Validation and limitations

- Candidate source passed hosted fast-source/docs build and maintained-host source validation, doctor, update-plan and firewall checks. No new disposable V3, clean-install V4, application-specific API deployment or independent restore is claimed. The mandatory local checkpoint was retained; no separate off-site/application backup was created. Audit warnings were empty; backup/restore and independent external reachability evidence remain unavailable to the host-local audit. The OS requires a separate reboot.

## [0.2.8] - 2026-11-26

### Changed

- Prepare the exact Coolify **4.7.3 → 4.7.8** candidate, including 4.7.6/4.7.7 security fixes and the 4.7.8 persistent-volume regression fix. Pin the changed production Compose artifact and retain reviewed Sentinel 1.1.5 and Traefik 3.7.16 identities.
- Require healthy control-plane PostgreSQL and Redis before successful runtime verification, inspecting only Docker health status.
- Document ENV deduplication, domain normalization, preview secret restrictions, Compose storage/healthcheck changes and migration risks in both update guides.

### Validation and limitations

- **4.7.8: bounded production V5**, guarded 4.7.3 → 4.7.8 upgrade completed on the maintained VPS: `ok=141 changed=10 failed=0`; `verify-coolify`, `verify` and `audit` passed with `changed=0 failed=0`. All 17 containers running, control-plane PostgreSQL/Redis, Sentinel and Traefik healthy. See [production evidence](reviews/2026-11-26-coolify-478-production.md) and [source review](reviews/2026-11-26-coolify-478-source.md).
- The tested runtime source passed hosted fast-source and strict documentation build, as well as operator-run `make validate`. No new disposable V3, clean-install replay, application-specific/API deployment smoke, off-site backup validation or independent restore was demonstrated. Automatic local checkpoint succeeded; separate backups were omitted at operator request. Publication remains subject to release-specific review, exact-commit QA, dry run and explicit owner approval.

## [0.2.7] - 2026-11-10

### Changed

- Prepare the exact Coolify **4.6.0 → 4.7.3** source upgrade with official 4.7.3 artifacts, Sentinel 1.1.5 dual pinned index/config identities and retained Traefik 3.7.16; permit either reviewed Sentinel 1.1.3 or 1.1.5 on the origin while requiring 1.1.5 after the upgrade.
- Document 4.7.0 breaking changes: superseded queued webhook builds are cancelled by default, narrower team/API authorization, Resend sender field migration, SSH host-key pinning, and scheduled-task failure disablement; include 4.7.1–4.7.3 security/fix notes.
- Prepare the exact Coolify 4.5.3 → 4.6.0 production-first candidate, retaining Sentinel 1.1.3 and Traefik 3.7.16 with unchanged upstream Compose/ENV SHA-256 pins.
- Remove the legacy `COOLIFY_VERSION` override during Coolify install, upgrade and interrupted forward resume; document v4.6 API `delete` permission behavior and restricted token scopes.

### Validation and limitations

- **4.7.3: bounded production V5 on the maintained VPS,** exact 4.6.0 → 4.7.3 guarded upgrade and post-upgrade `verify-coolify`/`verify`/`audit` passed; Sentinel 1.1.5 and Traefik 3.7.16 healthy. See [production evidence](reviews/2026-11-10-coolify-473-production.md) and [source review](reviews/2026-11-10-coolify-473-source.md). Corrected dual-identity Sentinel source also passed exact-head CI.
- Bounded production V5 on the maintained host: exact 4.5.3 → 4.6.0 upgrade, preflight, verify-coolify/verify/audit and off-host age-encrypted control-plane backup validation passed. See [production evidence](reviews/2026-11-04-coolify-460-production.md).
- No disposable-VPS V3 by owner instruction. The owner affirmed application backups, but independent application restore, external restic freshness and end-to-end application/API smoke remain unverified; application/API regression and full restore are not independently validated.

## [0.2.6] - 2026-10-31

### Changed

- Prepare Coolify 4.5.0 → 4.5.3 with pinned artifacts, Sentinel 1.1.3 and README badges.
- Retain Traefik 3.7.16 with its separate V3/V5 qualification and production evidence.
- Include host maintenance documentation and version-neutral proxy regression fixes.

### Validation and limitations

- Coolify 4.5.3 production upgrade and read-only verification/audit passed at bounded V5. Disposable Coolify V3 and controlled recovery were not performed; this is an explicit release-specific exception.

## [0.2.5] - 2026-10-25

### Changed

- Qualify Coolify 4.4.6 to 4.5.0, including 4.4.7 security fixes and Sentinel 1.1.2; retain Traefik 3.7.14. Document API/Compose incompatibilities, forward-only secret migrations and host-patching ownership.

### Fixed

- Require explicit S3 upload success when verifying database backups, including redacted API execution messages.
- Accept equivalent timezone-file aliases such as UTC and Etc/UTC during read-only host verification, while rejecting a different timezone.

## [0.2.4] - 2026-10-10

### Added

- Workstation `make coolify-backup-export`: fresh Coolify database/configuration/SSH-key/proxy backup received over SSH, encrypted locally with pinned age and verified before no-clobber publication. Application data remains separately backed up.
- VPS `make coolify-backup-local`: parameterless encrypted control-plane backup after one-time public-recipient preparation, with a unique private output file, shared capture lock and no private age identity on the server. Document manual cron use and Linux/WSL support boundaries.

## [0.2.3] - 2026-10-10

### Changed

- Qualify the direct Coolify 4.4.3 → 4.4.6 transition with controlled interruption/resume, isolated restore and migration fixtures; retain reviewed Traefik 3.7.14 and Sentinel 1.0.2.
- Document forward-only data migration review and backup requirements in the EN/RU update guide and release notes.

## [0.2.2] - 2026-10-09

### Changed

- Qualify Coolify 4.4.2 → 4.4.3 with controlled interruption/resume, checkpoint restore and preserved production workloads; retain Traefik 3.7.14.
- Initialize the built-in Coolify server name from configured hostname while preserving custom names and connection/resource identities.
- Keep the external CI/immutable Docker Image reference and explain Git-source/App/Compose alternatives.

### Fixed

- Render current versions from the shared manifest and remove historical platform notes from public EN/RU guides.
- Exclude ADRs and internal maintainer pages from site publication/search; retain repository decisions.

## [0.2.1] - 2026-10-08

### Added

- Explicit native Traefik upgrade/preflight/resume/rollback with immutable image identities, private checksummed checkpoints and preserved analytics/TLS settings; versions remain in the shared release manifest.
- Controlled Coolify 4.4.0 → 4.4.2 patch qualification and Traefik 3.6.25 → 3.7.14 interruption/resume and rollback evidence.

### Fixed

- Make documentation command-field labels and controls readable in the dark theme.
- Preserve native YAML image spelling on no-op proxy reruns and pin the previous image digest during recovery instead of following a floating tag.

## [0.2.0] - 2026-10-07

### Added

- Local documentation values for copyable commands, read-only update discovery and version-neutral Coolify evaluation commands.
- Reviewed Coolify release manifest shared by Ansible, update discovery, lifecycle planning, restore verification and generated documentation.
- Coolify 4.3.21 to 4.4.0 upgrade with Reverb port policy, preserved credentials and artifact-bound forward resume; controlled test-VPS replay, checkpoint restore, one-token deployment/rollback and reboot passed; the maintained production upgrade passed full verification/audit and preserved business containers.

### Fixed

- Use one Coolify API token with read, write and deploy in the CI template and operator helpers.
- Use shell-portable input prompts and identify VPS-only host-key commands explicitly.
- Retire only the owned legacy realtime container before embedded Reverb starts; verify native Sentinel reconciliation against reviewed origin/target identities.
- Persist the TCP-only proxy policy through native Coolify configuration; protect forbidden ingress before Docker starts workloads and preserve shared firewall rules.
- Collect routed interfaces for standalone firewall commands, verify effective Docker guard execution and accept equivalent UTC zoneinfo aliases.

## [0.1.0] - 2026-09-28

### Added

- Reproducible Ubuntu 24.04 host automation for administrator access, SSH hardening, UFW, security updates, Docker, verification and audit.
- Pinned Coolify installation and lifecycle planning with loopback-only management ports and explicit interrupted-upgrade recovery semantics.
- A two-part EN/RU setup route from a fresh VPS through a GitHub Actions/GHCR application deployment, runtime configuration and live logs.
- Restricted CI deployment transport, immutable-image verification and bounded failed-image rollback.
- SOPS + age infrastructure/recovery secrets, restic off-site backup tooling, PostgreSQL logical backup/restore and lost-VPS recovery source.
- Optional Grafana Alloy retained logs and host metrics, external uptime guidance and operator maintenance runbooks.
- A tagged-checkout Solo VPS source-update contract that preserves persistent state outside the source tree.
- A safety-gated Coolify `4.1.2 → 4.3.21` lifecycle with exact release artifacts, Sentinel trust-boundary checks and deterministic interrupted-upgrade recovery. The promoted source passed ordinary verification on a recovered disposable VPS and an independent clean-user core replay.

### Changed

- Rebuild the EN/RU README around capabilities, requirements and installation, with CI/docs/license badges and a deployment diagram; remove development-status banners from the public guides.
- Remove obsolete installation notes and duplicated release planning; retain current contributor rules and summarized runtime evidence.

- Rewrite the README and documentation home pages around the maintainer's actual VPS setup and deployment workflow, and present the guided chapters before reference tasks.
- Ask for server, administrator and application repository values in copyable EN/RU first-run commands; clarify the Coolify image digest field and the Git author setup step.
- State the supported VPS resources as minimums and remove the small-VPS evaluation exception from the public Quick Start.
- Publish documentation through a GitHub Pages artifact/deployment workflow with a strict pull-request build and scoped deployment permissions.
- Clarify the one-VPS alpha prerequisites, Windows/WSL developer path and release-only external evidence gates.
- Make the public user route task-oriented: chapters 1–7 are guided setup tasks, while failures and maintenance is an operational runbook.
- Replace fixed documentation IP/admin values in the guided route with semantic `SERVER_IP` and `ADMIN_USER` inputs defined before use.
- Give the setup routes stronger navigation emphasis, reduce the visual weight of reference trees and soften the documentation accent palette.
- Keep the core Quick Start independent of Grafana, external storage, Tailscale, error tracking, pgAdmin and shell customization.
- Store installation-specific controller state outside the checkout so reviewed releases can use new source directories without overwriting config or credentials.
- Operator-specific validation values stay outside public source; public evidence records capability and validation level rather than installation identifiers.

### Fixed

- Reject operator-state paths in both the release snapshot and reachable Git history, and enforce `v0.1.0` as the first allowed version.
- Correct Coolify proxy publications so raw management ports remain loopback-only and only reviewed public web ports are exposed.
- Preserve independent human and automation SSH identities through the hardening transition.
- Reconcile Coolify filesystem permissions required by non-root application and PostgreSQL backup operations.
- Distinguish a deployment rejected before mutation from a failed deployment that requires rollback.
- Prevent expected Docker API proxy `403` responses after reboot from being misclassified as Grafana provider-auth failures.
- Align the retained-log and metrics walkthroughs with the operator-verified Grafana Cloud UI.
- Refresh Coolify token setup and affected UI labels; remove the stale `4.1.2` creation-form workaround.
- Remove brittle new-resource button wording from the public Coolify walkthroughs, refresh the web-terminal reference, and document Coolify's built-in **Sponsorship reminders** switch as an optional UI preference.

### Security and recovery boundaries

- Repository-managed Alloy uses a protected Unix socket and a restricted Docker API proxy; unrelated host users cannot use the collector boundary.
- Image rollback is container-image-only and never claims to reverse database migrations, data changes or external side effects.
- Real Backblaze B2 PostgreSQL restore, restic snapshot/freshness/temporary restore-test and planned reboot recovery are integration-proven.
- Disposable lost-VPS reconstruction, the supported Coolify lifecycle and whole-host DOWN/UP notification passed. Retained logs were also observed again after several days. The public core route has V4 clean-user evidence, including verification, audit and platform idempotency; optional profiles retain separate V3 evidence. No alert-latency or log-retention SLA is claimed.
- This alpha supports one Ubuntu 24.04 VPS with Coolify `4.3.21`. It has no high-availability, alert-latency or fixed log-retention guarantee.

[Unreleased]: ./ROADMAP.md
