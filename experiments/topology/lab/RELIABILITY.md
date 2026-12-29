# Observe a private pair for four hours

Start with the same marked Ubuntu 24.04 guests as the [placement exercise](ADVISOR.md). The `prod` label means the disposable controller guest and `edge` is its deployment worker. Neither is an external server. Do not run other tests or maintenance on this pair during the series. Supply the same private `LAB` and the unmodified controller checkout under test, with KVM, QEMU, a private cgroup v2 namespace with a 10,500 MiB memory limit and four free forwarding ports before starting the original pair. The driver relies on the marker, matching VM identities, private lab CA, exact host keys, separate administrator access and the application's original canary. Only the marked worker can be shut down and restarted by this test.

## Reuse the guests after a planned pause

If this pair is still running, go directly to the baseline checks. A lab operator can also preserve both disks between exercises. First verify the same guest markers and SSH pins, application probe, withdrawn delegation, idle deployment queue, no pending maintenance or package jobs and a `READY` worker. Request `system_powerdown` on the marked worker, then the controller. Wait for each guest to shut down completely. Confirm the two clean powerdown records, zero guest processes and four unused ports. Leave the disk and pin files untouched.

On QEMU builds that support free-page reporting, set `export SOLO_LAB_PAGE_REPORTING=1` before launching the guests. Keep this setting throughout the series so a restarted worker also uses the device. It allows a supporting guest kernel to report unused pages. The guest RAM limits stay unchanged. For a previously stopped pair only, verify that both guests are still owned by the same lab and that no other process uses the forwarded ports. Bring up the controller first.

```bash
python3 -Bu - <<'PY'
import pair as p
import v19_soak as soak
owners = soak.identities()
for node in p.NODES:
    work = p.lab.owned(p.work(node))
    p.lab.require(p.lab.stopped(work) and "Power down" in
                  (work / "serial.log").read_text(errors="ignore")[-2500:], "check shutdown")
for node in p.NODES:
    p.launch(node, before_start=lambda: p.lab.require(owners == soak.identities(), "changed guest"))
PY
```

Wait for both operating systems, Docker, SSH, panel and worker. Verify the original pins, both administrators, private deployment login, controller status and the deployment workload. Confirm that the panel received a new Sentinel heartbeat. If the test CA is missing after a sensor replacement, restore only the lab CA through the lab fixture outside any grant. Check the completed package and permission receipts before and after. Stop if either proof, the workload or account privileges differ. Never repeat a package transaction to repair the test setup.

### A healthy container with no new report

Coolify can replace Sentinel after startup. The replacement may pass its own health check and lose the private CA or the lab network alias. The timestamp in the panel can jump far into the past when Coolify resets it. Treat a changed controller witness or stale heartbeat as a failed run, even when both application probes pass. Confirm revocation before touching the guests. Record the sample count, sensor version and start time, TLS failure category and age reported by the audit. Do not export logs or keys.

Check the host and the completed receipts as above. Verify the expected replacement independently. Only for this test fixture, outside the timed interval and any active operation, use `p.fixture("sentinel-trust")` via the checked `pair` module. It can attach the private network and restart the disposable sensor to trust the test CA. Require the same sensor ID throughout the repair, a strictly verified response from the panel, a new report since the restart and a fresh application check. Another replacement during this step invalidates that check. Inspect it before proceeding. Never disable certificate checks or pause Coolify's scheduler to obtain a pass.

If the reader already exists, leave it in place. Start again at `prepare` with the same clean checkout and a **new** run label for both `run` and `report`. The driver verifies the reader again. A shorter repeat cannot qualify.

## Establish the baseline

Work in this directory. Observe disk and RAM on the physical host as well as inside the controller. Use the same private controller volume for both labs. Keep the logs and all signatures on it private. Use a distinct, short lower-case run label for each attempt. Never append to or overwrite an earlier series.

```bash
set -eu
umask 077
df -h "$LAB"
du -sh "$LAB"
free -h
python3 -Bu v19_soak.py guest-reboot
python3 -Bu v19_soak.py stage-reader
python3 -Bu v19_soak.py prepare
trap 'python3 -Bu v19_soak.py revoke || { echo "Check the lab token before disposal" >&2; exit 91; }' EXIT
python3 -Bu v19_soak.py preflight
python3 -Bu v19_soak.py run first
python3 -Bu v19_soak.py report first
trap - EXIT
python3 -Bu v19_soak.py revoke
```

Run `guest-reboot` once on the marked pair. It asks the worker's OS to reboot and checks a different boot ID, continued administrator and deployment access, the same worker receipt, web container, image and response, and the controller's workload identities. Its elapsed time includes verification. No availability measurement runs during that separate check. If it fails, inspect the marked guests before proceeding.

Run `stage-reader` once before the first series. It extracts only the committed `scripts/` and `bin/solo-vps` into a new, private `/opt/solo-lab/soak-reader` in the controller guest. Existing registration data, deployment keys and older readers stay in place. A duplicate staging attempt stops. The driver checks the clean controller tree, the exact guest file set and every tracked reader hash before preparing the test permission, before timing and around the final checks. The start and finish records include the controller revision and file count. Replay from that revision compares these fields against the Git tree. The source checkout must contain no ignored files under `scripts`, `bin` or the lab directory. Keep Python bytecode outside the checkout. The log records observations. It has no independent signature.

Prepare replaces only the lab's short-lived registration token with a five-hour token for the test owner. Its only scope is read. Start within 30 minutes. Preflight verifies the token, owner, team, remaining time and real API response. The final observation checks the credential currently stored in the lab against the panel again. The driver does not compare token identities across the interval. Keep a single operator and do not replace the credential. The test has no automatic renewal. Revoke this dedicated token after the series or when abandoning a run. If the guest becomes unavailable, destroy only this disposable pair after inspection. If creation might have reached the panel without a saved token, do not retry or delete a token by name. Check for any pending work, shut down and dispose of this isolated pair and its private disk, then start with a fresh pair. Never extract credentials from the guest.

Preflight exercises the real TLS path and checks the worker over pinned SSH. Here the worker response comes from inside its real, privately deployed web container. Its endpoint has no published port. A valid worker response does not prove external HTTP availability.

## Review the schedule

- The clock starts after preflight. Use 961 slots on each path, including the start and end, with a 15-second absolute interval on the Linux boot clock including suspend. A probe must start within three seconds and finish in at most eleven, before the next slot. A missing, skipped or late observation invalidates qualification. The application probe requires a new TLS session, a single correct content length and a complete body within a shared budget. SSH authentication or pin failures are always disqualifying.
- On slot 301, after a valid response, send a guest power-down request through its checked local QMP endpoint. Require the guest process to stop and the forwarded SSH port to refuse a TCP connection. On slot 306, after observing the refusal, launch the same disk. Check disk, seed and pin file identities and pin bytes around these actions. The recorded action interval includes local QMP negotiation. Check the disk identities and clock again after the QMP ownership handshake, just before requesting shutdown, and immediately before launching QEMU. A late return invalidates the run and cannot undo an action already sent. The boot ID and process start must change. The web container, image, content and worker receipt must remain the same. Require a successful new response within five minutes of requesting shutdown, then continuous success. The application path must succeed throughout.
- Every 20 slots check the controller processes, images, start times, restart counts, installation and registration witnesses, heartbeat age, available memory and storage. The heartbeat must be under five minutes old. Record raw cgroup charges and charges minus inactive file cache separately. Require the latter below 10,400 MiB, at least 1 GiB of Linux available memory, no cgroup out-of-memory events, at most 24 GiB in the lab directory and at least 8 GiB available on the lab filesystem. The physical host needs independent supervision.
- After the observation, check the private deployment login, both administrative logins, denial of ordinary root SSH, busy-worker retirement refusal, control records, application data and live Coolify projection. Without this final confirmation the series is incomplete.

Each log is a sequence of private JSON records. `report` replays the same checks without a guest command. Keep failure categories and phases even if an attempt failed. The maximum gap between completed successful probes bounds what was observed. It does not measure the duration of an outage. The p95 includes successful probes only. An interval can hide a shorter failure. A planned shutdown does not reproduce a power failure.

Once the worker SSH port refuses a connection, every later sample before power-on must also refuse it. Revocation checks the controller marker and pinned login independently of worker availability.

If the controller stops, inspect the marked guests. Never infer success from a partial log or continue it with adjusted timestamps. On completion or cancellation confirm there is no pending guest operation. Use the [lab cleanup](README.md) and verify that QEMU, its four forwarded ports, the temporary credentials, disks and private records are gone. Keep only the redacted report.

## Check the earlier controller releases separately

Use a non-root Linux account on a clean disposable controller with Python, PyYAML, Git and the complete repository history through the selected versions. This test only needs HTTPS access to the public GitHub release API. It uses an isolated temporary home. Run it outside the timed series.

```bash
df -h "$HOME"
umask 077
python3 -Bu v19_client.py
```

The script creates a synthetic v1.2.0 registration with a documentation address. It selects each published version through v1.8.0 and selects the original release again.

Запускайте текущий драйвер из `main`. Он сверяет теги с организацией, затем передаёт закреплённые SHA прежним установщикам для автономной проверки локальных объектов Git.

Run the current driver from `main`. It verifies tags with the organization and supplies the pinned commits to the previous installers for an offline check of local Git objects.

请从 `main` 运行当前驱动程序。它会向组织核验标签，并向旧安装程序提供固定提交，离线检查本地 Git 对象。

It checks installed contents, file permissions, launcher target and help. The registered source, reports, inventory and SSH pin must remain unchanged. No connection to the example host is made. This is a compact CLI selection test. It does not upgrade or roll back a server, a registered playbook or a running job.

After v1.9.0 is public, repeat with `python3 -Bu v19_client.py --published-commit "$RELEASE_COMMIT"`, using an independently verified 40-character commit for that tag. The extra step runs the installed v1.9.0 launcher without site packages on a synthetic private recovery status before returning to v1.2.0. A rate-limit error is a stop. Let the public API quota recover before repeating.
