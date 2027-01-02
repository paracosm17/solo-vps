# Release process

This is the maintainer release procedure. `ROADMAP.md` records current gates and evidence; GitHub Releases records published versions. Preparing a candidate does not publish it.

Canonical state still lives in `ROADMAP.md`. A release must describe the evidence that exists at the tagged commit rather than converting `NOT RUN`, `BLOCKED`, `PENDING`, `WARN`, or `UNAVAILABLE` into PASS.

## Version policy

Solo VPS uses normal three-component Semantic Versioning tags with a `v` prefix.

```text
v0.MINOR.PATCH   initial development
v1.0.0           first stable supported baseline
v2.0.0           operator interface and qualified deployment profiles
v2.1.0           CPU and RAM history on new hosts, optional independent sensor and verified archives
v2.1.1           verified GitHub repository ownership change for the client and setup skill
v2.4.1           explicit dual-role host and one retained pilot during handoff
v2.4.0           regional placement, control link and controller inventory comparison
v2.3.0           local Solo MCP, scoped provider checks and private application transport
v2.2.0           three amd64 operating systems, matched recovery and reproducible host measurements
```

For `v0.x.y`, compatibility is not guaranteed. Project convention is:

- increment `MINOR` for a coherent capability/release batch or a meaningful contract change;
- increment `PATCH` for fixes and documentation/refinement releases within that `0.x` line;
- do not infer a stable public API from either number while the major version is zero.

The v1.0.0 verification section records the original baseline. A later major release preserves those limits on each profile unless its own compatibility record identifies a tested extension. The 2.0.0 contract adds an offline operator interface, separates host preparation from Coolify registration and includes a multi-worker qualification. See the [compatibility record](../reviews/v2.0-acceptance.md).

Reference: [Semantic Versioning 2.0.0](https://semver.org/spec/v2.0.0.html).

<a id="release-archives-from-v170"></a>

## Release archives from v2.2.0

- **RU** · С выпуска 2.2.0 пакет включает Apache-2.0 и дополнительное разрешение автора. Для прежних версий берите исходные архивы и контрольные суммы из их выпусков. Условия для изменений автора в 1.7.0–2.1.1 описаны в [справке о лицензии](license-choice.ru.md).
- **EN** · Starting with 2.2.0, packages include Apache-2.0 and the author's additional grant. Use each earlier release's original downloads and checksums. See the [license guide](license-choice.md) for the author's changes in 1.7.0–2.1.1.
- **简体中文** · 从 2.2.0 起，发行包包含 Apache-2.0 许可证和作者的补充授权。对于旧版本，请使用对应发行版的原始文件和校验和。作者在 1.7.0 至 2.1.1 期间所做修改的许可条件见[许可说明](license-choice.zh.md)。

Use a clean checkout at the selected commit. Keep the source notices and the comparison with the v1.6.0 baseline inside the extracted directory. The documentation workflow adds them and the UI notice before computing the site digest. Publish that complete artifact. Use a new private output directory outside the checkout. From v2.0.0 package both skills separately. Earlier releases with a setup archive use only `solo-vps-setup`.

```bash
set -eu
umask 077
revision=$(git rev-parse HEAD)
OUT=$(mktemp -d)
for skill in solo-vps-setup solo-vps-operator
do
  python3 -IB scripts/release_assets.py "$skill" "$OUT/$skill.zip" --revision "$revision"
  (
    cd "$OUT"
    unzip -tq "$skill.zip"
    sha256sum "$skill.zip" > "$skill.zip.sha256"
    sha256sum -c "$skill.zip.sha256"
  )
done
printf '%s\n' "$OUT"
```

Check the tracked skill files, `LICENSE`, `LICENSES/Apache-2.0.txt`, `LICENSES/Solo-VPS-grant.md` and `RELEASE.txt` against that commit. The site also includes `docs-ui/COSS-LICENSE`. Compare the complete download with the archive used for the checksum. When installing a compact client, keep the corresponding source notices.

## v2.4.1 verification

- **RU** · Проверьте переход 2.4.0 → 2.4.1 → 2.4.0 с сохранением регистрации. До тега укажите полный SHA кандидата. После публикации повторите с SHA коммита тега и флагом `--published`. Проверьте отказ при смене роли, несовпадении пилота или появлении лишнего ресурса. [Инструкция](regional.ru.md).
- **EN** · Test the 2.4.0 → 2.4.1 → 2.4.0 round trip with unchanged registration. Use the full candidate SHA before tagging. After publication repeat with the tag commit SHA and `--published`. Verify refusal on role drift, a pilot mismatch or an additional resource. [Guide](regional.md).
- **简体中文** · 验证 2.4.0 → 2.4.1 → 2.4.0 往返升级并保留注册信息。标记前使用候选提交的完整 SHA，发布后使用标签对应的提交 SHA 和 `--published` 重试。确认角色变更、试点不匹配或出现额外资源时会拒绝操作。[指南](regional.zh.md)。

```bash
python3 -IB experiments/topology/lab/v24_client.py --patch --new "$revision"
```

## v2.4.0 verification

- **RU** · Проверьте обновление клиента 2.3 → 2.4 → 2.3, разделение сетей, просрочку подписи, смену региона, прекращение и восстановление связи. Перед переносом отдельно подтвердите восстановление данных и единственного писателя. [Условия](regional.md).
- **EN** · Check the 2.3 → 2.4 → 2.3 client path, network isolation, expiry, regional policy, link interruption and recovery. Confirm data restoration and writer exclusivity independently before a move. [Conditions](regional.md).
- **简体中文** · 验证 2.3 → 2.4 → 2.3 客户端升级回退、网络隔离、签名过期、区域策略、断线与恢复。迁移前单独确认数据恢复及唯一写入方。[条件](regional.md)。

## v2.3.0 verification

**RU** · Сверьте [границы испытаний](../reviews/v2.3-acceptance.ru.md) для каждой панели, фактическое состояние контейнера, ответ приложения и отдельный контроль TLS после обрыва. До тега запустите команду ниже с полным SHA кандидата. После выпуска добавьте `--published` с SHA тега. Проверьте два ZIP навыков, архив документации, лицензии и сайт.

**EN** · Check the [evidence](../reviews/v2.3-acceptance.md) for each panel version, runtime, application reply and TLS after an interruption. Run the command below with the candidate SHA before tagging. Add `--published` with the tag commit after publication. Check both skill ZIPs, the documentation archive, licenses and live site.

**简体中文** · 分别核对[各面板的测试结果](../reviews/v2.3-acceptance.zh.md)、容器状态、应用响应和中断后的 TLS。打标签前用候选提交的完整 SHA 执行下方命令。发布后使用标签的提交并加上 `--published`。检查两个技能包、文档存档、许可证和在线站点。

```bash
python3 -IB experiments/topology/lab/v23_client.py --new "$COMMIT"
```

## v2.2.0 verification

**RU** · Сверьте [системы и условия замера](../reviews/v2.2-acceptance.ru.md), [первую установку с публичным HTTPS](../reviews/v2.2-provider.ru.md) и [критерии завершения](solo-vps.json). Выделите для каждой ОС чистую машину. Данные и тестовые разрешения храните отдельно. До публикации проверьте переход 2.1.1 → 2.2.0 → 2.1.1 с обоими локальными адресами прежней регистрации. После публикации повторите команду с `--published` на точном коммите тега. Проверьте два скачанных ZIP и контрольные суммы. Для сайта проверьте `revision.txt`, старые маршруты, 404, `llms.txt` и `solo-vps.json`.

**EN** · Compare the [systems and measurements](../reviews/v2.2-acceptance.md), the [public HTTPS exercise](../reviews/v2.2-provider.md) and the [completion signals](solo-vps.json). Use a new machine per OS with independent data and permissions. Before release, check the 2.1.1 → 2.2.0 → 2.1.1 round trip for both local origins of the previous registration. After release repeat the command with `--published` at the exact tagged commit. Check both downloaded ZIPs and checksums. On the site verify `revision.txt`, old routes, 404, `llms.txt` and `solo-vps.json`.

**简体中文** · 核对[系统和测量条件](../reviews/v2.2-acceptance.zh.md)、[公网 HTTPS 安装](../reviews/v2.2-provider.zh.md)与[完成信号](solo-vps.json)。每个系统使用新的测试主机、独立数据和授权。发布前，两种旧注册本地源地址都要验证 2.1.1 → 2.2.0 → 2.1.1 往返流程。发布后在标签指向的确切提交上加 `--published` 重试。核验下载的两个 ZIP 及校验和。检查网站的 `revision.txt`、旧路径、404、`llms.txt` 和 `solo-vps.json`。

```bash
set -eu
test "$(id -u)" -ne 0
test "$(git rev-parse 'v2.1.1^{commit}')" = 5da170be7bc3c5a79fe305cfddefb8ed73d84396
COMMIT=$(git rev-parse HEAD)
python3 -B experiments/topology/lab/v22_client.py --new "$COMMIT"
python3 -B -m experiments.topology.lab.v22_compare reviews/v2.2-resources/*.json
```

- **RU** · В первом опыте ответы GitHub и узла имитируются. Во втором клиент получает данные опубликованных версий с GitHub. Ответы узла остаются имитацией. Не подключайте к проверке рабочий сервер.
- **EN** · The first run simulates GitHub and host replies. The second uses real published versions from GitHub with simulated host replies. Keep customer machines outside this test.
- **简体中文** · 首次检查模拟 GitHub 和主机响应。发布后通过 GitHub 获取真实版本，主机响应仍为模拟。请勿接入生产服务器。

## v2.1.1 verification

The v2.1.1 tag is immutable. Its pre-publication dry run applied only to the original release candidate. For the current tree run `make ci-fast-source`. Check the [launcher transition](command-reference.md#github-owner) on an unprivileged controller with a private temporary directory outside Git. Run `python3 -B experiments/topology/lab/v211_client.py --new "$COMMIT"` with the exact local compatibility commit. The test uses local Git objects for both versions. It simulates GitHub JSON and the host observation. Require exact restoration of the registration and unchanged SSH pin, inputs and reports. Retain the preceding host evidence after comparing the server files, playbooks and release manifest with v2.1.0. Repeat host checks if those inputs change.

To check the published v2.1.1 tag, run the same command with `--transferred` and the verified release commit. It uses the organization for both public tags and setup discovery without SSH. The previous registration is simulated. Verify the immutable refs, both skill archives and checksums, and the documentation domain separately. Keep existing remotes and registration records intact.

## v2.1.0 verification

Run `make release-dry-run RELEASE_VERSION=v2.1.0`. Compare with v2.0.0. Keep the gates below. Use the [chart lab](../experiments/topology/lab/CHARTS.md) to verify fresh installs on both Ubuntu versions, first-owner defaults, private TLS, card and link rendering, delivery after reboot, an interrupted install, backups by timer and a readback using the full snapshot ID. Check retention refusal with incomplete evidence without deleting any snapshots. Keep private S3 testing separate from live provider evidence. Verify Russian, English and Simplified Chinese help and pages. Build and compare both skill archives and checksums at the final source revision. Exercise the compact upgrade and rollback before publishing and repeat with the published tag. Check the registered selector separately on a disposable host with the two published tags.

## v2.0.0 verification

Run `make release-dry-run RELEASE_VERSION=v2.0.0`. Preserve the checks below and compare the candidate with v1.9.0. Use one panel and two clean deployment workers on a private Ubuntu 24.04 network to check the owner and agent paths, effective SSH host key policy after panel recreation, distinct credentials, real deployments, both rendered server views and repeated reads. Verify monitoring separately. Require the right sensor on every guest and two fresh reports per row with unchanged application witnesses. On a separate unprivileged controller test the previous compact CLI, selection of the candidate and return to the previous release. Preserve the existing registration and its SSH pin. Distinguish simulated candidate identity from public tag verification. Exercise the default wizard and replay on 26.04. Package both skills separately from the exact release tree and include a checksum for each. After publication recheck the public fetch path on an isolated client. Confirm both applications after an orderly reboot of the second deployment worker. Check the ordinary registered source in both directions with the real release tags on a separate disposable machine. Verify `status` with both versions. Use the 2.0 selector to check `next` and `diagnose --brief` immediately after the selection and after rollback. Verify that the final zero-change run preserves the initial report. Verify the release archives, all three locales and published checksums at the final revision.

## v1.9.0 verification

Run `make release-dry-run RELEASE_VERSION=v1.9.0`. Preserve the checks below and compare the candidate with v1.8.0. Run the private four-hour schedule with independent probes, a planned worker stop and verified return. Check every interval, elapsed time, gaps, reasons for failures, resource thresholds and unchanged controller workloads. Reject incomplete or inconsistent series. Check compact controller upgrades and real installation replay on 26.04. Test offline parsing without site packages and preserve the response codes for uncertainty on 24.04. Verify the release archives, all three locales and published checksums at the final revision.

## v1.8.0 verification

Run `make release-dry-run RELEASE_VERSION=v1.8.0`. Preserve the checks below and compare the candidate with v1.7.0. Compare two measured hosts on the private lab pair. Check controller identity, actual worker eligibility, a missing sample, one failed response, group and budget exclusions, and an unchanged application and registry. Keep prices, hypothetical capacity, the simulated second group and private measurements distinct. A report must never authorize a change. Verify the release archives, all three locales and published checksums at the final revision.

## v1.7.0 verification

Run `make release-dry-run RELEASE_VERSION=v1.7.0`. Preserve the checks below and compare the candidate with v1.6.0. Prepare a dedicated account with two exact sudo commands in a private guest. Keep the issuer outside the guest. Refuse mismatched, expired or revoked grants, including a change after archive verification. Check concurrent calls, interrupted installation, reboot, lost evidence, actual package effects, application data and the final review instruction. Confirm that a completed job cannot repeat an install. Distinguish fixture-only hooks from unmodified executor code. Verify the release archives, all three locales and published checksums at the final revision.

## v1.6.0 verification

Run `make release-dry-run RELEASE_VERSION=v1.6.0`. Preserve the checks below and compare the candidate with v1.5.0. Recover one small guided installation from a pinned protected copy with the source disk and registration gone. Check the old writer is fenced, require a distinct boot after isolation, test interruptions, validate the actual Coolify owner and applications and confirm data after a fresh write and reboot. Retain quarantine. Separate trusted owner attestations, provider-level recovery and any public handoff from the VM result. Verify the release archives, all three locales and published checksums at the final revision.

## v1.5.0 verification

Run `make release-dry-run RELEASE_VERSION=v1.5.0`. Preserve the checks below and compare the candidate with v1.4.0. Check APT refusal before installation, the boundary between unknown effects and a clean retry, actual target versions, new administrator access, workload data and the retained package receipt. Rehearse a Stable patch and the return to the prior registered source. Distinguish the registration from both CLI installations. Exercise stale proxy and Sentinel binds, a different direct client, a missed restart reply and the post-reconnect heartbeat. Verify the release archives, all three locales and published checksums at the final revision.

## v1.4.0 verification

Run `make release-dry-run RELEASE_VERSION=v1.4.0`. Preserve the checks below and compare the candidate with v1.3.0. Run a real [portable application transfer](../reviews/v1.4-acceptance.md) and a return before releasing the writer. Prove that an interrupted transfer never leaves both supported applications writing, check the roles and files on both machines and confirm a new transaction after a reboot. Verify the release archives, all three locales and published checksums at the final revision.

## v1.3.0 verification

Run `make release-dry-run RELEASE_VERSION=v1.3.0`. Preserve the release checks below. Compare the changes with v1.2.0. Exercise the pinned collection installation on a clean controller, a dedicated worker on a private link, ordinary administrator access, the separate panel login, denied access, reboot, reversible maintenance and worker replacement. Verify the registered destination with an application. Record the scope of the [worker rehearsal](../reviews/v1.3-acceptance.md), the existing lifecycle baseline and any gaps. Check the skill, documentation, CI and archives on the release revision.

## v1.2.0 verification

Run `make release-dry-run RELEASE_VERSION=v1.2.0` and the checks below. Compare single, Mini, Stable, the observer, backup and alerting against v1.1.0 and carry forward only equivalent evidence. For [worker enrollment](nodes.md) require the [isolated worker rehearsal](../reviews/v1.2-acceptance.md) with one controller and a separate Docker host. Verify refusal during a panel outage, the worker key, registration, validation, replay and an application on the chosen worker. Keep simulated multi-group and lost-response tests separate. Verify `nodes demo` from full source and `FULL_SOURCE` from the installed launcher. Recheck the packaged setup skill, documentation in all three languages and published assets on the final commit.

## v1.1.0 verification

Use `make release-dry-run RELEASE_VERSION=v1.1.0`. Keep all existing release gates. Compare the core host, Mini, Reviewed lifecycle and alerting paths to the [v1 baseline](../reviews/v1-acceptance.md). Reuse only evidence for equivalent behavior. For existing installations require [the V3 observer checks](../reviews/v1.1-acceptance.md) on an isolated recovered host, including off-guest restore, registration integrity, rollback and negative coverage. Test the packaged skill and all three documentation languages. The public site has its own promotion and rollback procedure.

## v1.0.0 verification

Keep the [guest evidence](../reviews/v1-acceptance.md) tied to its tested development revisions. Compare the shipped tree against each run and repeat affected checks. Verify source CI and the documentation artifact on the exact merge commit. Check the public site against that artifact after an approved deployment. Download both the skill and the documentation archive from the release, compare SHA-256 values with the original files and check the skill resolves the published tag.

## v0.5.0 management recovery

The [controlled cold move](https://github.com/smisla-net/solo-vps/blob/v0.5.0/reviews/2026-12-21-management-recovery.md) exercised the new behavior at `3a3d0d8` on private Ubuntu 24.04 amd64 guests. The separate Stable transition used the live channel, with encrypted backup and application checks. The earlier 4.7.11 setup used a historical feed selection. See the evidence for the address, certificate and unpublished-release fixtures.

Compare the clean installation and Reviewed transition with the evidence below. There is no change to bootstrap, SSH hardening, Docker setup, firewall, the Reviewed manifest or the Reviewed upgrade sequence. The first-install guard now refuses a recovered host. The receipt readers can recognize its separate registration. Neither branch is reached on a clean installation or the Reviewed transition. Keep those earlier VM results tied to their tested revisions.

Check the new path separately. Require a dry run that preserves management and workload state, a working pinned controller, fresh machine binding, explicit approval, rejection of competing operations, metadata rollback and a subsequent Stable plan. The optional setup skill can now pin the exact already-running Traefik 3.8.3 image on an empty host. Check image continuity before and after that restart separately. List all lab adapters and outstanding provider checks. A successful Stable plan does not qualify the proposed upstream patch. Repeat the published skill archive, checksum and tag checks.

## v0.4.1 status maintenance

Prerequisites 6 and 9 have fresh V3 runs for the candidate host code at `3574e01`. Two disposable amd64 guests passed bootstrap, independent administrator logins before and after SSH hardening, root login denial, verification and audit. On both Ubuntu 26.04 and 24.04 the first bootstrap reported 25 changes and the second reported zero. Neither run had a failed or unreachable task.

A third Ubuntu 26.04 guest used the 4.7.8 integration from v0.2.8 with the candidate controller. The Reviewed 4.7.8 → 4.7.10 rehearsal covered an encrypted backup and byte comparison, preflight, interruption before promotion, checkpoint verification, forward resume, `verify-coolify`, `verify`, audit and a reboot. The lab verified TLS, fresh Sentinel data, the test file and PostgreSQL data. The lab used a private network and test CA.

The new guard input applies only to observations. The follow-up at `efbe1ff` adjusts how a missing observation is displayed and tests that case. The host tasks and workers match the tested revision. The registered Stable check ran separately on Ubuntu 24.04 with the patched controller. Verify the [skill and release assets](https://github.com/smisla-net/solo-vps/releases/tag/v0.4.1) against the published commit. Keep public provider and recovery exercises separate.

## v0.4.0 publication with controlled VM evidence

For v0.4.0 only, the owner accepted the [private Ubuntu Test Lab](https://github.com/smisla-net/solo-vps/blob/v0.4.0/reviews/2026-12-17-solo-vps-test-lab.md) for prerequisites 6 and 9. Those V3 runs cover development revisions on private amd64 guests. The Reviewed transition used the current controller with an older manifest. Public routing, a fresh provider replay and an independent user walkthrough remain open. Retain the earlier CRIT-015 evidence separately. All source, hosted and publication checks still apply.

Package the seven tracked files under `skills/solo-vps-setup` from the release tree. Check extracted contents, metadata, tests and the Ubuntu 24.04 amd64 scope. Attach `solo-vps-setup.zip` and `solo-vps-setup.zip.sha256` to the same release, include the full release commit in the notes, then verify both downloads and the skill's tag resolution. List the limits of Stable recovery and unattended installation.

## v0.3.0 limited publication

For v0.3.0 only, the approved Ubuntu 24.04 exception defers the runtime evidence in prerequisites 6 and 9 below. All source, hosted and publication checks remain in force. The release notes distinguish the assisted guided run from the tag and the isolated workstation-skill tests. Independent clean replay, Ubuntu 26.04, idempotent reapplication, provider backup and recovery and the upgrade rehearsal remain open. None counts as a pass or extends to the next release.

For this version, also package the tracked `skills/solo-vps-setup` directory as `solo-vps-setup.zip` using the exact release tree. Verify its member list, absence of private files, skill format and SHA-256. Attach the checksum and archive to the same GitHub Release. The standard source archives remain available.

## Publication prerequisites

A public release is blocked unless all applicable checks below are true:

1. the owner has selected and published the root `LICENSE`;
2. the repository is an initialized Git worktree and the release commit is clean;
3. `CHANGELOG.md` contains an entry for the exact release version and keeps an `Unreleased` section;
4. `make validate` passes;
5. the real M20 pinned QA layer has been installed and `make qa-static` passes;
6. the **latest disposable clean-target core evidence** for the candidate source proves Ubuntu 26.04 bootstrap, SSH hardening, audit, and an idempotency rerun with `changed=0`; Ubuntu 24.04 compatibility evidence is retained as a separate check. This host proof does not replace the self-repository `fast-source` prerequisite;
7. Solo VPS has been published to its own upstream repository, and that repository's `fast-source` **required status check** exists for the default branch and **must be green** for the release commit; consumer-application checks never satisfy this prerequisite;
8. the latest CRIT-015 external-uptime evidence proves a whole-target outage was detected from outside the VPS and both off-VPS DOWN and recovery notifications arrived; no precise delivery-time SLA is required or claimed;
9. **CRIT-011 Coolify lifecycle evidence** proves the reviewed previous-supported → current-supported pair defined in `config/coolify-release.yml` on a disposable Ubuntu 26.04 VPS, including fresh backup prerequisites, Sentinel HTTPS readiness, preflight, exact target artifacts, post-upgrade `verify-coolify`/`verify`/`audit`, and one documented forward-resume-or-M16 recovery exercise. Ubuntu 24.04 compatibility evidence is maintained separately;
10. the release notes preserve supported scope, known limitations and ROADMAP blockers;
11. the exact set of Git refs/history intended for publication has been scanned for local state and private-key material, followed by an independent secret scanner such as Gitleaks before the first push;
12. the requested tag does not already exist;
13. `make release-dry-run RELEASE_VERSION="$CANDIDATE_TAG"` passes with the proposed, unpublished tag for this release;
14. the owner explicitly approves the actual tag/release/publish action.

The v0.1.0 candidate also needs the ROADMAP gates that a source dry run cannot prove: an independent clean-host replay of the rendered public Quick Start, a successful documentation deployment with correct EN/RU links, and an enabled private vulnerability-reporting channel whose public **Report a vulnerability** entry point is visible. The [core clean-user replay](https://github.com/smisla-net/solo-vps/blob/main/reviews/2026-09-28-clean-user-replay.md) at `0fdba7f` passed: logged bootstrap, SSH hardening, `verify-coolify`, full `verify`, `audit`, and a second `make platform` with `changed=0`, plus owner-reported HTTPS application and automatic deployment. Changes through `659a5a7` affect documentation, CSS, release metadata and a documentation-validator test only; the core V4 evidence carries forward. Review later candidate diffs for operational equivalence and repeat affected clean-host evidence if operational behavior changes. Lost-VPS reconstruction and the `4.1.2` → `4.3.21` transition retain their separate V3 evidence.

The dry-run does not weaken these gates merely to make publishing easier.

For the `0.2.0` maintenance alpha, the current clean-target evidence is the owner-reset controlled replay with corrected-source resume, final verification/audit, native proxy restart, real ingress packet checks and idempotency at the corrected source. It is V3. The old independent `0.1.0` V4 result is retained only for its original source; it is not carried onto the changed installation/firewall behavior. Release notes must disclose the pending uninterrupted exact-revision browser walkthrough, optional target-version integrations and external IPv6 packet checks. Production migration evidence is recorded separately and cannot substitute for a clean-user replay.

## Prepare the changelog

For the `0.2.1` maintenance patch, host bootstrap, administrator hardening, Docker
and firewall code are unchanged from the corrected `0.2.0` controlled clean-target
source. The shared install artifacts and realtime topology are also unchanged.
Retain that host-layer V3 evidence only for those equivalent operations; qualify
the new Coolify/Traefik runtime with the separate existing-host patch replay.
This does not prove a fresh Coolify 4.4.2 installation or an uninterrupted V4
new-user walkthrough. Release notes must disclose those limits. See the
[patch runtime record](https://github.com/smisla-net/solo-vps/blob/main/reviews/2026-10-08-coolify-442-runtime.md).

Keep ongoing work under:

```markdown
## [Unreleased]
```

Before a release, move the relevant items into a dated heading whose version does **not** include the `v` prefix:

```markdown
## [0.1.0] - 2026-09-28
```

Leave a new `Unreleased` section above it for subsequent work.

Release notes should summarize observable capabilities, important security/recovery boundaries, validation actually executed, and known blockers. Do not publish internal private reasoning or pretend source validation is integration evidence.

The prepared first-alpha notes are in `releases/v0.1.0.md`. A dated changelog and prepared notes do not create a tag or publish a release. If publication is postponed, review the date and exact candidate again before tagging.

## Documentation after a release

A tag identifies the complete repository snapshot, including README, docs and license. Keep published tags immutable. Text corrections can be committed to `main` and deployed to the documentation domain without changing the tag; the files at the tag remain unchanged. State release applicability when changing operational instructions. Publish a new patch release when a correction must reach users installing the tagged source.

## No-publish dry run

After preparing the dated changelog entry in a clean initialized Git worktree, run:

```bash
make release-dry-run RELEASE_VERSION=v0.1.0
```

This command is intentionally read-only with respect to Git history and external systems. It:

- validates the release version;
- requires the root license and exact changelog entry;
- requires an initialized, clean Git worktree;
- requires important release files to be tracked;
- scans all locally reachable refs for forbidden local paths, private-key-shaped filenames and private-key material, including files deleted before `HEAD`;
- rejects an already-existing tag;
- creates a temporary `git archive` of `HEAD` only for inspection;
- rejects local config/inventory, plaintext secret paths, local virtualenv, private-key-shaped files, and other forbidden release paths from that tracked snapshot;
- deletes the temporary archive automatically.

The built-in history check is intentionally narrow and deterministic. The first public push was scanned with Gitleaks against the exported repository and its new history. Before each release tag, run an independent maintained secret scanner against the complete ref set again and review every finding. If only a curated subset of local refs will be published, scan the exact rewritten/exported repository that will be pushed, not a different working copy.

`release-dry-run` depends on `make validate`. It does **not** run network requests, query GitHub branch protection/status APIs, create a tag, push Git state, create a GitHub Release, or upload an asset. The required remote Solo VPS `fast-source` status therefore remains an explicit GitHub release prerequisite rather than something an offline dry run can fabricate. The upstream repository is `https://github.com/smisla-net/solo-vps`; `main` requires `fast-source`, and the eventual release commit must pass it. A green consumer-application workflow cannot substitute for it.

- **RU** · Сверьте `LICENSE`, `LICENSES/Apache-2.0.txt` и `LICENSES/Solo-VPS-grant.md` с файлами коммита выпуска в каждом из двух навыков и в архиве документации. Сохраните уведомления о сторонних материалах.
- **EN** · Verify `LICENSE`, `LICENSES/Apache-2.0.txt` and `LICENSES/Solo-VPS-grant.md` against the release commit in both skills and in the documentation archive. Retain third-party notices.
- **简体中文** · 在两个技能包和文档存档中逐一比对发布提交内的 `LICENSE`、`LICENSES/Apache-2.0.txt` 和 `LICENSES/Solo-VPS-grant.md`。保留第三方声明。

## Actual release — explicit owner action only

After the dry run passes, actual publication remains a separate maintainer action. A future release can use an annotated Git tag and a GitHub Release associated with that tag.

Example commands are intentionally shown only as a manual procedure; project automation must not execute them without explicit approval:

```text
git tag -a v0.1.0 -m "Solo VPS v0.1.0"
git push origin v0.1.0
# create the GitHub Release from tag v0.1.0 and paste reviewed release notes
```

GitHub Releases are based on Git tags and GitHub automatically exposes source ZIP/tarball downloads for the tagged repository state. The initial Solo VPS release contract therefore does **not** add a custom binary/source-bundle publishing system. If the project later ships standalone binaries or other custom assets, add checksums/signatures as a separate reviewed release change.

Reference: [GitHub Docs — About releases](https://docs.github.com/en/repositories/releasing-projects-on-github/about-releases).

## After publication

After an explicitly approved release:

1. verify that the GitHub Release points at the intended tag/commit;
2. verify the release notes still match the committed `CHANGELOG.md` and ROADMAP evidence;
3. verify the automatically generated source archives are visible;
4. never replace the contents of an already published version — publish a new version for subsequent changes;
5. keep `Unreleased` ready for the next change set.

A source release does not automatically prove the host/bootstrap/Coolify/backup/restore path. Those evidence levels remain recorded separately in ROADMAP.

## v1.0 boundary

The [v1 acceptance record](../reviews/v1-acceptance.md) and [compatibility matrix](../releases/v1.0.0.md) define the supported profiles. The dry run checks the tagged skill, scope, recovery limit and documentation. Preserve the independent gates above. Written automation alone is not sufficient: clean-VPS bootstrap, access/recovery behavior, Docker/Coolify, application deployment, off-site backup, restore/DR, CI, license and operational verification must be demonstrated rather than inferred.

A verified single host is the default. Mini supports only its documented inputs, eight-step transition and private readiness procedure. Keep the versioned CLI response schemas and reason codes compatible within this baseline. An operator must retain the exact controller code until an unfinished operation closes. A later compatible release can add fields or commands. Removing an existing public operation or changing ownership requires migration guidance and a new major version.

For this release, build the canonical documentation for the domain root. Verify the published revision against its immutable workflow artifact. Keep the previous Worker revision and documentation download available for rollback. Recheck search, localized deep links and a real 404.
