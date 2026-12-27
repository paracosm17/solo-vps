# Rehearse maintenance on a disposable host

Use the [private lab prerequisites](README.md). Work in this directory in a trusted full checkout with a clean index and a private, empty `LAB` from `mktemp -d /tmp/solo-p2.XXXXXXXX`. Use only a controller you can erase, with KVM and at least 6 GiB available for this guest and additional memory for the controller. Keep loopback ports 28220 and 28440 free. The only guest here is called `prod` by the existing lab scripts. It is a synthetic Ubuntu 24.04 VM. Never run the adapters on a server with real users or data.

```bash
set -eu
umask 077
export LAB="$(mktemp -d /tmp/solo-p2.XXXXXXXX)"
touch "$LAB/.own-lab"
df -h "$LAB"
free -h
python3 -Bu - <<'PY'
import pair
disk, checksum = pair.lab.image(pair.HOME, "24.04")
print(checksum)
pair.start("prod", disk)
pair.pin("prod")
PY
```

Make a bundle of the exact v1.4.0 checkout. The historical controller supplies the guided setup. Its Docker preference requires 29.10.1 to be available in the authenticated index. If it disappears, select new, independently reviewed versions and record a new run. A repository mirror can change eligible package counts. Never weaken repository authentication or turn off held-package checks to make the exercise pass.

```bash
git clone -q --no-checkout --no-local ../../.. "$LAB/fixture"
git -C "$LAB/fixture" checkout -q --detach 107e740b77fb39691bded23c5b8ce55f9be7f3a6
git -C "$LAB/fixture" bundle create "$LAB/controller.bundle" HEAD
python3 -Bu v15_control.py prepare baseline
git bundle create "$LAB/candidate.bundle" HEAD
python3 -Bu v15_control.py code preview
python3 -Bu v15_packages.py branch attempt discard
python3 -Bu v15_packages.py claims docker ubuntu
python3 -Bu v15_stable.py 4.7.11 4.7.13
python3 -Bu v15_source.py stage candidate run
du -sh "$LAB"
```

The harness checks the VM marker, pin, application, independent restore, workload list, installed package versions and retained receipt. It substitutes the guest's private address and two historical Stable feed replies. All SSH sessions, local systemd scopes, APT, downloads, deployment, data checks and application reads run against the guest. Failure injection can stop a worker exactly at the installer call or before the installer response is recorded. A fresh administrator connection and a denied root session are tested independently.

On a second fresh guest, repeat preparation, baseline and preview. Run `python3 -Bu v15_packages.py foreign claims failed ubuntu` instead of the two package lines. The driver first creates an inert non-root container with a nonstandard socket mount, requires a refusal and removes only that container. It then adds an in-memory APT hook and confirms the old plan is refused. It then records a separate witness that the real Docker installer completed before substituting a failure result. The next verification must retain that failure and return a nonzero exit code. Keep the witness in the disposable guest only. With the two stale mounts, this branch drops each restart response and also fails the route check between clients. It expects the full ID of the proxy to change its start witness first, then Sentinel. The last retry must leave both start witnesses unchanged. On a host which keeps its socket, this specific fault exercise is not applicable.

On that second guest, run `python3 -Bu v15_context.py` after Ubuntu verification. The driver compares the private control-plane archive with the four local container IDs and the guest checkout. A deliberately unavailable context must fail with plain Docker. The operator config files are synthetic. The temporary plaintext stays in a private directory under `/run` and is removed on exit. Run with the same revision in both checkouts, including the lab driver, and keep deployments paused. This checks archive contents separately from isolated database restoration.

For a second Stable pass on a disposable branch, run `python3 -Bu v15_packages.py branch`, then `python3 -Bu v15_stable.py 4.7.11 4.7.13`. Each plan and the decision immediately before applying it consult public metadata. If a lookup receives `RATE_LIMIT`, wait for the provider quota to reset and inspect the current version and any pending Stable job. If the first patch was verified and no job started for the second, repeat only `python3 -Bu v15_stable.py 4.7.13`. If the original fixture is still needed, use `python3 -Bu v15_packages.py discard` after inspecting the result and confirming no operation remains active.

The ambiguous `INSTALLING` case deliberately stays unresolved. Discard **only** its dedicated disposable overlay. Do not clear the guard. After an interrupted test inspect the current state first. Never replace a controller with a pending operation. If preparation or verification fails, preserve the isolated guest for diagnosis or destroy the entire disposable exercise. An overlay rollback is not a procedure for a real server.

On exit, including failure, follow [lab cleanup](README.md). Confirm the ownership marker and directory, destroy the guest with `python3 -Bu pair.py destroy`, check QMP termination and both forwarded sockets, then remove this run's private lab directory, test keys, bundles, archives and logs. Retain only reviewed, redacted evidence.
