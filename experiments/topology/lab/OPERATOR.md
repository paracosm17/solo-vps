# Rehearse the 2.0 operator journey

Use **only** a dedicated Linux amd64 controller with KVM and synthetic data. Start in this lab directory at a clean, independently checked revision. Follow the [private lab prerequisites](README.md), [worker tooling](NODES.md) and [delegation prerequisites](DELEGATION.md). Use these instructions instead of running their older boot sequences. None of the guest names refer to external servers.

The controller needs QEMU with stream sockets and free-page reporting, Git history, Python with PyYAML, age, SSH, cloud image tools, an eligible Ubuntu security update and access to the repositories, GitHub and registry. Keys, owner accounts, credentials, applications and data belong to the exercise. Keep real tokens, backups, home directories and SSH agents out of it.

## Start one panel with room for two workers

Use an existing **dedicated**, private 0700 lab parent with the approved Ansible Core 2.21.4 environment at `$LAB_PARENT/tools`. Keep the absolute path short enough for Unix sockets. Reserve at least 8704 MiB of guest RAM plus QEMU, controller and OS headroom. Check the physical backing volume and memory on the host as well as the lab filesystem. Reserve loopback TCP ports 28220–28222 and 28440–28442. Work in Bash. Preserve `LAB` and the same checkout for all steps in this section. The first VM uses 4096 MiB. Each worker uses 2304 MiB. The three disks are sparse.

```bash
set -euo pipefail
umask 077
test -n "$LAB_PARENT"
test "$(realpath -e "$LAB_PARENT")" = "$LAB_PARENT"
test "$(stat -c %a "$LAB_PARENT")" = 700
test -x "$LAB_PARENT/tools/bin/ansible-playbook"
df -h "$LAB_PARENT"
free -h
export PYTHONDONTWRITEBYTECODE=1 SOLO_LAB_PAGE_REPORTING=1
LAB=$(mktemp -d "$LAB_PARENT/solo-p2.XXXXXXXX")
export LAB
touch "$LAB/.own-lab"
revision=$(git rev-parse HEAD)
git bundle create "$LAB/controller.bundle" HEAD
test "$(git bundle list-heads "$LAB/controller.bundle" HEAD | cut -d' ' -f1)" = "$revision"
python3 -Bu - "$revision" <<'PY'
import sys
import v17_agent as job
job.BASE = sys.argv[1]
job.prepare(expansion=True)
job.install()
PY
du -sh "$LAB"
```

The marked QEMU VM called `prod` uses a synthetic owner and test CA. A local bundle supplies the guided installation. The private address adapter stays in the test harness. QEMU user networking permits outbound downloads. Incoming forwards bind only to loopback. Two private Unix sockets link separate guest interfaces to the panel. There is no host bridge, route or firewall change. Do not infer an air gap or public reachability from this setup.

If the empty-panel fixture reports an error specifically in native proxy setup after creating the owner, inspect the private diagnostic. Do not rerun owner creation or issue a second proxy start. Only for the reviewed 3.7.16 image on this disposable lab, use `python3 -Bu v20_proxy.py inspect` before configuring TLS. It checks the saved and on-disk configurations, exact image and ports twice. It requires the same healthy process, the original lab owner, no deployments or services and no previous test route or grant. A confirmed result shows what is running. It does not explain why the earlier request failed. If any condition is missing, stop and review the private guest before disposal. Otherwise resume **once** with the same revision, in place of the failed step.

```bash
python3 -Bu - "$revision" <<'PY'
import sys
import v17_agent as job
job.p.BASE = sys.argv[1]
job.real_guest()
job.p.fixture("route", "sentinel")
job.p.setup("verify", "DASHBOARD_READY")
job.p.fixture("application", "probe")
job.copy_data.backup()
job.install()
PY
```

This recovery is only for the initial three-guest exercise. Do not install the delegated job on the separate post-release guest.

The driver checks a private encrypted copy and restores the test dumps into network-disabled containers inside the guest. A disposable issuer outside the VM can authorize one package plan. Use the [signed job procedure](DELEGATION.md) for the ownership boundaries. Do not create test access on a real machine. Require an eligible plan and a fresh heartbeat before starting. If there is no eligible plan, record the lack of coverage.

```bash
python3 -Bu v17_agent.py apply withdraw
```

Require one installation and a completed receipt. Check the owner can still read it and that the deliberately narrow agent can no longer use either privileged command. The later offline operator runs under a different UID.

## Exercise the original registration

Use an empty administrator state. Stop if the initial state is occupied. Verify the two earlier releases against their published commits. The controller needs public GitHub access. The administrator clones each historic source before registration. The current candidate comes from the same Git bundle that supplied the guided host.

```bash
test "$(git rev-parse HEAD)" = "$revision"
mv -n "$LAB/controller.bundle" "$LAB/candidate.bundle"
test ! -e "$LAB/controller.bundle"
python3 -Bu v20_upgrade.py stage candidate reviewed
python3 -Bu - "$revision" <<'PY'
import sys
import pair as p
import v11_history as history
p.BASE = history.LEGACY = sys.argv[1]
p.fixture("probe", "heartbeat")
p.invoke("prod", "sudo -n test ! -e /etc/sudoers.d/solo-agent-lab")
history.patch("4.7.11")
history.patch("4.7.13")
PY
python3 -Bu v20_upgrade.py stable switch
```

The adapter supplies two historical Stable feed choices on this guest. The updates, service checks, administrator SSH, registration and controller plays are real. Compare the registered v1.8.0 reader, v1.9.0 reader and candidate against the same installation. The status and brief interpretation run with no panel token, sudo grant or Docker access for the interpreting user. The source switch and reverse switch each require explicit approval. Verify wrong approvals fail, repeats change nothing, the original registration returns byte for byte and container witnesses stay fixed during source selection. This does not roll back the panel or the packages.

## Enroll the workers one at a time

First complete the [placement rehearsal](ADVISOR.md) using the panel you just prepared. Reuse the same registration. Verify access after the worker reboot. The owner fixture changes SSH host verification only inside this disposable panel. This setting applies to the entire panel. The operator CLI never sets it for you.

```bash
df -h "$LAB"
free -h
du -sh "$LAB"
python3 -Bu nodes_pair.py copy note outage
python3 -Bu v18_strict.py configure
python3 -Bu - <<'PY'
import pair
pair.start("edge", pair.lab.image(pair.HOME, "24.04")[0])
PY
python3 -Bu v13_worker.py init prepare secure ready-reboot
python3 -Bu v13_network.py keys login source
python3 -Bu v13_accept.py legacy worker workload
python3 -Bu v18_strict.py recreate
python3 -Bu v13_network.py login
python3 -Bu v13_accept.py test
python3 -Bu v18_advisor.py
python3 -Bu v20_journey.py
python3 -Bu v20_guides.py
```

Use a controller that has the public v1.2.0 Git objects. The historical check runs on the marked controller guest. It generates two external and three Mini role examples from the pinned v1.2.0 sources under UID 65534. It presents each fixture at the usual path only inside a new private mount and network namespace. The current reader runs there without site packages or privileges. Check all five roles, refusal after changing one file, and refusal of a symlink to the original bytes. Confirm the actual guest guides still match after every read. This covers the historical file formats only. It does not set up those topologies.

The lab calls the first worker `edge`. It is an application host, not the traffic gateway. Inspect the two actual roles under UID 65534, compare the owner-supplied delegation receipt and inventory, and verify retirement is refused while an application exists. The separate `front` ingress is a declaration only. It is expected to stay outside the panel.

Before adding the third VM, recheck free space and RAM. A second deployment credential must fail on the first host and the first must fail on the second. The alternate-source check uses a temporary IPv4 alias and route on a private guest link. Require an SSH authentication refusal on port 22, a TCP connect timeout on 2222 and successful access from the intended source. The test concerns those addresses on that link.

```bash
df -h "$LAB"
free -h
du -sh "$LAB"
python3 -Bu v20_extra.py boot prepare secure credentials restart
python3 -Bu v20_extra.py promote register deploy check
```

- The owner fixture adds a distinct panel key and changes the sole green placeholder into a worker declaration. An absent worker is still unregistered. The CLI must refuse the old approval and retain the original server and dispatch proof.
- A separate synthetic owner token deploys one example per worker. Check its application ID against the assigned container and test its body inside that container. The checks distinguish real placement from the absence of a published port. They do not measure external HTTP availability.
- Check names and detail links for the three server records in both rendered Livewire views under the owner account in a read-only database transaction. This tests server-side HTML, without driving a browser or asserting client-side state.
- Read the guides and statuses as a separate operator. Collect three-host samples and synthetic TLS timings as in [the placement rehearsal](ADVISOR.md). Check the owner-restricted group and a forced application probe timeout. Prices and workload demands are synthetic. Confirm neither recommendation changes an application.

If a panel token expires, inspect the three guests and the operation in progress. Only the lab owner may request a fresh test token with `python3 -Bu v20_extra.py refresh`. If a create or deploy response is missing, inspect the guest receipts and task state. The marker records an attempt. Never remove it and repeat a request to get a clean run. If the state cannot be proved, stop and discard the private lab once it is safe to do so.

## Reboot a deployed worker

Before changing the monitoring fixture, run once on the original trio with both applications available. Keep the lab marker `deployed-reboot` until disposal. Inspect a failed check and do not replay the reboot on this trio.

```bash
python3 -Bu v20_cycle.py reboot-extra
```

The controller canary and the first worker's internal nginx page get separate probes. Each aims to start once a second. Require successful controls on both sides, at least three complete reads of each path during the reboot procedure and at most seven seconds between completed successes. The interval includes SSH and the check for READY. It cannot establish the other worker’s downtime or continuous availability. Check the new boot, original application container ID and image with a new start time, the first worker’s unchanged application, both registrations, two worker claims, panel processes and the private SSH boundary. Check the start time and restart count of the second application again after the registration checks. The two observations cannot rule out extra restarts earlier in the boot. The command leaves the applications in place. Continue with the separate monitoring check.

## Prove that the panel receives monitoring data

The three registry entries and their panel flags alone cannot prove this. Run a separate exercise after verifying both applications. The panel and both workers must have Sentinel enabled. Confirm that no setup, change, deployment or delegated job is pending. Use only the three marked disposable machines. Do not reuse these fixtures on a live installation.

```bash
python3 -Bu v20_reports.py stage verify
```

`stage` checks all three records, the owner’s status response and the workloads. It can save the private lab endpoint through Coolify's server settings model on the two test workers. A setting change can cause Coolify to replace the sensor. The fixture checks the private path from each worker container with the lab CA and a forced resolution before trusting the certificate. It adds the CA to the disposable sensors if missing, restarts those containers when required, then attaches an alias in each container’s own hosts file. A private alias can disappear on restart or replacement. The public certificate of the test CA is the only trust material copied between machines for this test. No host DNS, firewall, public certificate or system trust configuration is changed by this step.

`verify` waits for two advances for each server relative to the panel database clock. The records must be newer than the prior sample and the clock at the start of the round, at most the sampled time and younger than 120 seconds. Check the same three row IDs and sensor IDs, process IDs, start times and restart counts around each endpoint check, controller and application witnesses, worker receipts and registration entries. This observes updates to each server's record and checks the processes at the sample boundaries. The test compares the configured identity inside each process's container with the corresponding server settings. Each side computes a salted digest locally with a fresh nonce and no token leaves the machine that holds it. A separate unit test rejects a swap of synthetic comparison values. These checks cannot attribute a database write to a process ID. The operator reader must continue to report `runtime=UNKNOWN` for the supplied registration response.

If a sensor is replaced mid-check, inspect it and its endpoint before running the stage again. Separate the initial failed attempt from the new results. A fresh enrollment or a second deployment is unnecessary. Stop on a different workload, active grant or changed registration. Never disable TLS checks to make a report pass.

## Check the compact client on a separate account

Для повторной проверки запустите актуальный драйвер из чистой копии `main`, содержащей оба тега и тег `v2.1.1`. На непривилегированной учётной записи Linux задайте `OLD` и `NEW` независимо сверенными полными SHA для 1.9.0 и 2.0.0. Драйвер проверяет теги у организации. За загрузку отвечает проверенный клиент 2.1.1. Для старых программ локальный адаптер воспроизводит прежний адрес и подставляет сверенные SHA без обращения к старому API.

Use an unprivileged Linux account and the current driver in a clean `main` checkout with both historical tags and `v2.1.1`. Set `OLD` and `NEW` to the independently verified full commits for 1.9.0 and 2.0.0. The driver checks tags at the organization. The verified 2.1.1 bridge fetches the bundles. An offline adapter supplies the legacy local origin and the verified tag results to older programs.

请在非特权 Linux 账户下运行干净 `main` 副本中的当前驱动程序。副本必须包含两个旧标签和 `v2.1.1`。将 `OLD` 和 `NEW` 设为独立核验的 1.9.0 和 2.0.0 完整提交 SHA。驱动程序会向组织核对标签，已核验的 2.1.1 客户端负责下载。离线适配器为旧程序提供本地旧源标识和已核验的提交，无需访问旧 API。

```bash
python3 -Bu v20_client.py --old "$OLD" --new "$NEW" --published
```

## Verify the registered source after publication

Для проверки регистрации используйте новый пустой стенд с меткой из первого раздела. Перед созданием `controller.bundle` выполните блок ниже. Драйвер сохраняет текущую ревизию, в ВМ попадёт 2.0.0. Проверьте запас запросов GitHub API. При отказе сохраните квитанции и остановитесь.

Use a new, empty marked lab as in the first section. Stop before creating `controller.bundle` and run the block below. The driver stays current and the guest gets 2.0.0. Reserve enough public API quota. Keep receipts and stop on a refusal.

请按照第一节新建带标记的空环境。在创建 `controller.bundle` 前运行以下命令。驱动程序保持当前版本，虚拟机使用 2.0.0。请确认 GitHub API 配额足够。遇到拒绝时保留回执并停止。

```bash
python3 -Bu - "$NEW" <<'PY'
import sys
import archive_source
import v17_agent as job
job.BASE = sys.argv[1]
archive_source.bundle("v2.0.0", job.BASE)
job.prepare()
PY
python3 -Bu v20_upgrade.py published "$NEW"
```

The test requires a verified backup and two real GitHub checkouts in the synthetic administrator’s home. It registers 1.9.0 and uses the published 2.0.0 selector for both changes. Read `status` with both checkouts. After each selection, including rollback, run `next --json` and `diagnose --brief` with the v2.0.0 executor. Reject an incorrect approval, repeat the applied selection with zero changes and check that the initial registration report is unchanged after the repeat. Compare the final registration bytes with the initial bytes. The test does not upgrade the operating system or the Coolify image. Dispose of this guest using the same ownership checks as below.

## Release the guests

On completion or error, keep only a redacted summary. Check that no package or deployment jobs remain and the marker, guest identities and private QMP endpoints match. Preserve the lab until any ambiguous operation is understood. Use **the three-guest cleanup** even if you stopped after creating only one or two machines.

```bash
python3 -Bu v20_extra.py destroy
du -sh "$LAB"
df -h "$LAB"
free -h
```

Confirm all six loopback ports are free, all three QEMU processes are gone and no guest lock remains. Remove only your marked lab directory, its synthetic keys, issuer, bundles, data and private logs. Never purge shared Docker resources or caches. Run a separate [single-host wizard and replay](NODES.md) on a fresh Ubuntu 26.04 guest after this lab. For the 2.0 order, use `python3 -Bu v13_single.py boot source prepare secure platform onboard verify baseline replay` with its own clean lab and bundle. Keep its evidence separate.
