# Rehearse the loss of a guided installation

Work in this directory in a full, clean repository on a private disposable Linux controller. Use the [lab prerequisites](README.md), KVM, loopback ports 28220 and 28440, room for one 6 GiB guest plus the controller, age, Restic and the historical Git objects. Keep the lab, its controller and all logs private. The role called `prod` is the synthetic guest. Never supply a real registration, domain, application, private repository, provider account or key.

## Create the source

Use the first two code blocks of the [maintenance lab](MAINTENANCE.md) only through `python3 -Bu v15_control.py prepare baseline`. This leaves a guided Reviewed host and an independently encrypted test fixture. Check free storage and the identity of `$LAB`. Make sure no earlier operation is active. The specific Docker packages recorded there must still be available. Keep the historical installer separate from the new controller. A long-idle cold image may cause Coolify to replace its telemetry container. On a blank, unclaimed guest the driver can attach its private certificate and network alias to the running container. It waits for the panel, proxy, sensor and a fresh report. Do not repair a claimed target by replacing a container or editing the journal. Delete only the verified temporary controller bundle after the baseline.

```bash
set -eu
umask 077
df -h "$LAB"
du -sh "$LAB"
test "$(git bundle list-heads "$LAB/controller.bundle" HEAD | cut -d' ' -f1)" = 107e740b77fb39691bded23c5b8ce55f9be7f3a6
unlink "$LAB/controller.bundle"
python3 -Bu v16_pair.py code build retire admin seed configure before preview
python3 -Bu v16_copy.py early reboot capture external verify
```

The adapters use private addresses and a temporary CA. They inject loss of the handler and a normal guest reboot. They do not simulate physical power failure. `before` checks that the disposable source panel key can actually log in. It keeps one separate, encrypted test witness so a later negative login has a positive control. The product never requests that witness. `early` tests incomplete inventory and cancellation. `external` writes an exact protected generation and application image to a local repository outside the VM, adds a newer snapshot with an unrelated path, reads the repository and restores by the original snapshot ID. `check-external` can recheck that existing pair of snapshots. `verify` loads the control dump and both application dumps into separate PostgreSQL containers without network access.

## Retire exactly this disposable source

Review the proof and record the chosen snapshot before the next action. `lose` is destructive. It repeats the rehearsal, proves this is the same guest, then removes its disposable disk, test keys, controller workspace, loose ciphertext and image. It reads the approved repository snapshot again. It leaves the cold recovery materials, encrypted negative-test witness and separate synthetic keys on this controller.

```bash
python3 -Bu v16_copy.py lose
test ! -e "$LAB/prod"
test ! -e "$LAB/rescue/solo-rebuild"
df -h "$LAB"
du -sh "$LAB"
git -C "$LAB/fixture" checkout -q --detach 104fc57aefef840e17d98553fefbeb2cb63ca27b
git -C "$LAB/fixture" bundle create "$LAB/controller.bundle" HEAD
python3 -Bu v16_target.py new preload branch code
```

The replacement uses a separate guided installation, registration, SSH pins and TLS keys. The standard registration instructions create an owner and cannot prepare this target. On our marked VM, `v16_target.py new` calls `pair.provision(replacement=True)`. After the platform step, the `empty` check requires an unclaimed panel. The `proxy`, `route` and `sentinel` helpers configure the native proxy, a private TLS route and sensor before `setup("verify", "DASHBOARD_READY")`. The test adapter permits a private address. A separate hook in `v16_probe.py` supplies this lab's CA to the replacement sensor at binding. This is laboratory scaffolding. Never expose this target, reuse its keys or edit a receipt to reproduce it elsewhere. `branch` shuts the guest down and saves a blank disk before any import. `blank` is restricted to the disposable overlay with this backing file. It destroys changes in that overlay. Only use it after checking that it holds no data you need.

## Exercise the two recovery procedures separately

On a reboot during `OPENING`, the test adapter pauses once for 190 seconds inside the guest lease, before validating the approved plan and sending the ready message. Allow additional time for the initial plan and the checks after the reply. The test measures the complete invocation. During the final status read, it injects a single PHP service-read timeout. Expect `CHECK_REPLACEMENT` with the previous phase retained. Repeat the live check without the fault, compare both databases and files, and confirm the journal, reservation, container identities and start times stayed unchanged. This fault does not benchmark PHP.

The optional `rollover` fault is for a marked, empty test overlay after isolation and reboot. It calls Coolify's own Sentinel start action to replace the telemetry container before import, then checks a simulated mismatch in the result of reading the local tag. No tag is changed in this step. The saved blank disk never sees this change. The subsequent interruption series also drops the response after the explicit sensor launch. A background change while the panel starts cannot prove that Solo VPS requested it.

The first command exercises the older matching-version restore using the maintenance fixture. That path deliberately authorizes the old panel key. Discard the test overlay before the new recovery. Do not mix procedures or results.

```bash
python3 -Bu v16_legacy.py
python3 -Bu v16_target.py blank code retag isolate uncertain
```

Check the refusal after the interruption between the import and credential transactions. Confirm the quarantine, retained reservation and unchanged access. The database may contain the source credential row. Do not continue or retry the import on that disk. Discard only this isolated, empty-at-start test overlay.

```bash
python3 -Bu v16_target.py blank code isolate rollover interrupt reauthorize finish
```

If the `blank` step has already started the new, empty overlay but a concurrent startup replaced the sensor before its test CA was installed, check the error and the QMP disk identity. Confirm there is no recovery journal or reservation. On this empty lab overlay only, retry `python3 -Bu -c 'import v16_target as test; test.ready(blank=True)'`. The helper checks access and requires an unclaimed panel before supplying the private trust fixture. Resume at `code` on the same disk. This is not a way to bypass failed evidence on an in-progress restore.

The driver tests an unexpected key, modified gate files, a foreign file, a partial deployment, staged services, a first private writer and lost responses. It requires new approvals across boots, compares both datasets, submits private writes and repeats the checks. Verify the journal and the network tests separately. Success gives no permission to release traffic. See the [evidence and limitations](../../../reviews/v1.6-acceptance.md).

## Repeat the legacy check on Ubuntu 26.04

After finishing the 24.04 exercise, destroy its marked guest with `python3 -Bu pair.py destroy`, verify the two ports are free and remove the `$LAB/prod` directory only if empty. Retain the encrypted maintenance fixture and its private test key. Verify that the previous setup bundle points to the intended revision and remove that temporary bundle. This check uses the candidate tree itself. It does not run the new 24.04-only rebuild handler on 26.04.

```bash
test ! -e "$LAB/prod"
test ! -e "$LAB/controller.bundle"
df -h "$LAB"
git bundle create "$LAB/controller.bundle" HEAD
python3 -Bu v13_single.py boot source prepare secure platform
python3 -Bu - <<'PY'
import pair as p
p.fixture("empty", "proxy", "route", "sentinel")
PY
python3 -Bu v13_single.py verify
python3 -Bu v16_target.py branch code
python3 -Bu v16_legacy.py
```

After reviewing that separate recovery, discard the disposable overlay. Return to the blank guest to verify the ordinary installation independently.

```bash
python3 -Bu v16_target.py blank
python3 -Bu - <<'PY'
import pair as p
p.fixture("owner", "application")
PY
python3 -Bu v13_single.py baseline replay
```

## Cleanup

On success, failure or cancellation, stop only the marked lab guest with `python3 -Bu pair.py destroy`. Verify QMP termination and both loopback ports. Preserve any required redacted results. Verify the private root you created and remove this lab's synthetic keys, encrypted fixtures, vault, working copies, bundles, logs and overlays. Never remove an unknown volume or prune the Docker daemon. Repeat `df -h` on the host and check that your controller processes have exited.
