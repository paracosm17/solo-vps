# Rehearse one delegated security update

Use a trusted, disposable Linux controller with the [lab prerequisites](README.md). Work from this directory in a clean full checkout. Keep the controller, logs, synthetic owner key and guests private. The `prod` label belongs to a disposable Ubuntu 24.04 amd64 guest. Give it 6 GiB plus separate controller memory. The forwarding ports 28220 and 28440 must be free. Do not run the fault adapters on a permanent server.

## Prepare an empty lab

The candidate supplies the executor. A separate bundle supplies the guided host, pinned to the released v1.6.0 commit. Check that commit against the trusted release before continuing. A writable disposable volume, working KVM, signed Ubuntu repository metadata and a real eligible package update are necessary. An empty selection cannot test the installer.

```bash
set -eu
umask 077
df -h /tmp
free -h
export LAB="$(mktemp -d /tmp/solo-p2.XXXXXXXX)"
touch "$LAB/.own-lab"
test "$(git rev-parse 'v1.6.0^{commit}')" = 946328835aa679201f3e7e78720eb9c066c86303
(
  scratch=$(mktemp -d "$LAB/source.XXXXXXXX")
  trap 'rm -rf -- "$scratch"' EXIT
  git clone -q --shared --no-checkout ../../.. "$scratch/tree"
  git -C "$scratch/tree" update-ref --no-deref HEAD 946328835aa679201f3e7e78720eb9c066c86303
  git -C "$scratch/tree" bundle create "$LAB/controller.bundle" HEAD
)
test "$(git bundle list-heads "$LAB/controller.bundle" HEAD | cut -d' ' -f1)" = 946328835aa679201f3e7e78720eb9c066c86303
python3 -Bu v17_agent.py prepare install
du -sh "$LAB"
```

The setup uses the test CA, a synthetic owner and private addresses. The controller stores the encrypted application and control fixture outside the VM and decrypts it there. Two disposable PostgreSQL containers inside the same guest restore the dumps with networking disabled. The guest also checks the restored file. A lab-only adapter supplies the guest address to the host identity check. The issuer remains on the controller, outside the guest. The root extraction applies the umask even for archives carrying group-write permissions and checks the resulting tree. A group-writable executor must be refused. The trusted executor, a new unprivileged agent and an administrator are separate. The two sudo commands are installed only on the disposable guest.

## Lose an answer

Keep the controller checkout and virtual disk generation fixed across each line. Recheck disk and memory before each step. Wait for Docker, the panel, the application and a fresh Sentinel report on every boot. On a new boot, Coolify can replace Sentinel. Its new container has neither the test network nor the private CA. On a clean base or a new blank overlay the fixture checks the configured endpoint, restores only that lab trust if needed and waits for a new report. Before this step the driver waits for at least 155 seconds of guest uptime. It checks for a clean or explicitly revoked permission, an absent package journal and an absent reservation immediately around the fixture call. The private trust setup can restart the same container. If Coolify replaces the container during the call, the driver allows one more attempt with the same checks. This happens before any new grant. The two guest reboots with outstanding installation evidence test refusal and accounting without changing the test CA. After the unused-grant reboot, test trust can be restored only once the owner has revoked the grant. Each line below creates its own cold overlay. The harness checks the backing disk and guest ownership before discarding the overlay and returning to the same unapproved base. If a check fails, diagnose the phase before doing anything else. Never delete a maintenance reservation to force a retry.

```bash
python3 -Bu v17_fault.py first before discard
python3 -Bu v17_fault.py second after discard
python3 -Bu v17_fault.py third finish discard
python3 -Bu v17_fault.py fourth manual discard
python3 -Bu v17_fault.py fifth connection discard
python3 -Bu v17_fault.py sixth cancel discard
```

The sixth branch exits immediately after admission with an `ARMED` package record. Check that both agent and owner are denied a resume. Let the owner cancel the matching plan, then compare the log, versions, workloads and permission. The installer must never be called on this branch.

The fifth branch opens a pinned SSH connection and stops its client only after the installation intent has been recorded. A new connection checks the operation and the unchanged package log. Let the 150-second permit expire on both guest clocks while the admitted call is paused. Check the same operation and absence of any installer activity again. The transient unit is then allowed to proceed. After the unit exits, allow up to 40 seconds for the original caller to release its lock. Retry only on `OPERATION_ACTIVE`. Reconcile the completed job without starting the installer twice. This tests a lost client before the package call, without cutting power or interrupting dpkg midway.

The first branch pauses after real archive checks. Test revocation and expiry separately. It then exits the handler before invoking the installer with a durable installation intent. Attempts to reuse the grant, including attempts with a missing record, must not start the installer. The second branch waits for the actual installer to return before exiting the worker. The package audit and operation receipts must distinguish the observed versions from the unknown installer result. The third branch loses the response after release, boots the guest again and lets only an administrator finish the receipt. The fourth branch loses the result of a successful installation and interrupts the first manual reconciliation before release. Require the same unknown outcome and review step as for agent reconciliation. Check the existing reservation before selecting a command. These test hooks run in cold overlays. They do not simulate a disk losing power.

## Check the ordinary path

The last run uses the original package and grant modules. Verify the approved versions against the package inventory and dpkg log, including the absence of extra upgrades. Verify SSH, workloads and application state. Withdraw the test privilege and confirm both invocations are denied.

```bash
python3 -Bu v17_agent.py refusals restart
python3 -Bu - <<'PY'
import pair
pair.fixture("probe", "heartbeat")
PY
python3 -Bu v17_agent.py apply withdraw
df -h "$LAB"
du -sh "$LAB"
free -h
```

Keep the unprivileged account and the original host in this lab only if proceeding to the placement exercise. The sudo rule must already be gone. On completion or failure, check for an active package operation before shutting down. Follow the [cleanup steps](README.md) for the marked guests. Confirm that the process and both loopback forwarding sockets have disappeared. Remove only this owned run's private directory including the issuer, bundle, cold disks and logs. Retain the redacted results.
