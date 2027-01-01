# Delegate one security update

A trusted administrator can let an agent install one reviewed set of Ubuntu or Debian updates. The owner signs the exact request offline. The agent can start the job, check the result and reconcile a lost response. It cannot choose the packages or extend the window.

## Scope

Use a verified full checkout of **v2.2.0**. A smaller CLI bundle returns `FULL_SOURCE`. This experimental profile inherits the [OS security policy](maintenance.md) for a guided Ubuntu 24.04, Ubuntu 26.04 or Debian 13 (amd64) host. It covers a small list of packages with trusted `noble-security`, `resolute-security` or `trixie-security` candidates. It leaves other pending fixes to the administrator. The plan uses local APT indexes. Check their age yourself. Docker upgrades, Coolify, service restarts, reboots, traffic and application transfers are outside the grant. Package hooks can affect running services.

Mini has a [separate authorization flow](mini.md). Do not run a standalone maintenance writer on a Mini member. Work on one host at a time. Finish pending operations with the original version first.

## 1. Set up the executor once

Use a checked, root-owned, agent-readable full tree at `/opt/solo-vps-agent`. Check all parent directories and the complete tree, including dependencies, for links, writable files and leftover bytecode. Only root may change the code, the state, the trust key and the Python environment. Use the system's trusted `/usr/bin/python3`, Python APT bindings, OpenSSH and sudo. Use a dedicated local account such as `solo-agent` with a UID between 1000 and 65533 inclusive. Give it no other sudo access, administrator group, Docker socket, private configuration, installation credentials or SSH key to other hosts. Review its actual groups, ACLs and `sudo -l -U solo-agent`. Never run an untrusted agent as the administrator.

Use a separate owner Ed25519 signing key on a trusted workstation. Verify its public fingerprint independently. Bring only the single-line public key to the server. In `owner.pub`, omit the comment or use a single word without spaces. Set `PUBLIC_KEY` to that absolute path. Ensure all three paths below are unused. Stop on any failure and inspect an existing configuration without replacing it.

```bash
cd /opt/solo-vps-agent
sudo sh -eu -c '
  for path in /etc/solo-vps-agent /var/lib/solo-vps-agent /etc/sudoers.d/solo-agent
  do
    test ! -e "$path" && test ! -L "$path" || exit 1
  done
  mkdir -m 0700 /etc/solo-vps-agent /var/lib/solo-vps-agent
  install -o root -g root -m 0600 -- "$1" /etc/solo-vps-agent/owner.pub
' init "$PUBLIC_KEY"
sudo visudo -f /etc/sudoers.d/solo-agent
```

In the new sudoers file, enter this one line. Check the policy with `sudo visudo -c`, then test that the account cannot run any additional command or argument.

```text
solo-agent ALL=(root) NOPASSWD:NOSETENV: /usr/bin/python3 -IB /opt/solo-vps-agent/scripts/maintenance_agent.py status, /usr/bin/python3 -IB /opt/solo-vps-agent/scripts/maintenance_agent.py run
```

## 2. Prepare the owner's decision

As administrator, check the package versions, download hashes, system impact and backup. Pause competing operations and verify an independent restore before confirming the request. Keep a separate console available.

```bash
cd /opt/solo-vps-agent
sudo bin/solo-vps autopilot maintenance plan --json
```

`NO_OP` needs no mandate. For a nonempty `PACKAGE_PLAN`, set `PLAN` to the reviewed `plan_id`. Install `jq` before planning if you need it. Keep all working files private. Check the exit code after each command.

```bash
umask 077
work=$(mktemp -d)
sudo bin/solo-vps autopilot maintenance request --agent solo-agent \
  --approve-plan "$PLAN" --exclusive --restore-tested --lifetime 900 --json > "$work/request.json"
jq -e '.request_ok and .reason_code == "SIGNATURE_REQUIRED"' "$work/request.json"
jq -cS .request "$work/request.json" > "$work/request"
```

Transfer only the resulting `request` file to the workstation over an authenticated channel. Set `REQUEST` to this file and `SIGNING_KEY` to your dedicated local key. Review the action, operation, generation, agent UID, target, boot, executor, plan hash, package details, confirmations and expiration. Compare them with your independent record from this host. Signing authorizes those exact bytes, including the final newline. Never sign a request supplied by the agent alone.

Independently verify the OS before signing. The example signs `ubuntu.install-security-plan` on either Ubuntu release. For `debian.install-security-plan` on Debian 13 replace only `-n solo-vps-ubuntu-v1` with `-n solo-vps-debian-v1`. Decline a request if its action and OS disagree. On Debian use `debian` in place of `ubuntu` in the manual `maintenance` commands below.

```bash
jq . "$REQUEST"
ssh-keygen -Y sign -f "$SIGNING_KEY" -n solo-vps-ubuntu-v1 "$REQUEST"
```

Send the detached signature back as `$work/request.sig`. Keep the private key off the server. The administrator authorizes the request on the same host.

```bash
OP=$(jq -er .request.operation "$work/request.json")
sudo bin/solo-vps autopilot maintenance authorize --operation "$OP" \
  --signature-stdin --json < "$work/request.sig"
sudo bin/solo-vps autopilot maintenance status --json
```

The lifetime runs from the **request** and cannot exceed 900 seconds. The host checks its wall clock and boot clock. If you change your mind, revoke the request before admission.

```bash
sudo bin/solo-vps autopilot maintenance revoke --operation "$OP" --json
```

A successful revocation prevents admission, even during download. If another process is holding the permission lock, retry status and confirm the actual outcome. After `ALREADY_ADMITTED`, read `phase` in the status of the same operation. It may already be `DONE` or `CANCELLED`. If the installer is still running, let it finish and check status again.

## 3. Run as the agent

```bash
cd /opt/solo-vps-agent
bin/solo-vps autopilot maintenance status --json
bin/solo-vps autopilot maintenance run --json
```

The two commands return one JSON document using `solo-vps.delegation.v1`. The agent reads a receipt. Only `run` can start or reconcile the signed job. The host rechecks the plan and authorization after downloading the archives while holding the package locks. Expiry, revocation or changed inputs block admission. Once the host records `ADMITTED`, dpkg can start or finish after the deadline. After an interruption, `run` and `maintenance resume ubuntu` report `changes=0` when reconciling the delegated job. The first successful `finish-receipt` reports `changes=1` for updating the receipt without invoking APT. The original package list remains in the host receipt. The grant does not schedule work. Your agent or trusted scheduler decides when to invoke these two commands.

| Result | What to do |
| --- | --- |
| `REQUESTED` | Wait for the owner's signature or revocation. |
| `READY` | Use `run` within the approved window. |
| `OPERATION_ACTIVE` | The host is busy. Wait, then check the same operation again. |
| `ADMITTED` | Check status. On the original boot, `run` can verify the existing result. |
| `CHECKED` | Follow `CHECK_RESERVATION`. With the original reservation, review the existing job with the administrator before `maintenance resume ubuntu` to verify and release it. Only after release may an administrator use `finish-receipt`. |
| `PERMIT_EXPIRED`, `NEW_BOOT` or `PERMIT_DRIFT` | Stop. Ask the owner to inspect the records. Revoke any unused permission before preparing a new request. |
| `DONE` or `REPEAT` | Read the recorded installer result. A repeat cannot start another installation. |
| Missing evidence, partial install or any other refusal | Preserve the logs and permission. Ask the administrator to compare both records. |

## 4. Verify and retire

As administrator, compare the permission with the [maintenance receipt](maintenance.md) and actual package versions.

```bash
sudo bin/solo-vps maintenance status --json
sudo bin/solo-vps autopilot maintenance status --json
```

If the host rebooted after releasing a verified job but the permission still reads `CHECKED`, an administrator can close just that receipt. Confirm the original operation, matching package journal, installed versions and absence of an active reservation. Use the original `OP`. The command verifies the previous signature. It does not invoke APT, grant another request or check application health. Stop if the records disagree.

After release, even if the agent account or old executor has gone away, the administrator can verify the historical signature using the original public key and matching records. Keep the original executor while the host is reserved. On `PERMIT_NOT_DURABLE` or `RELEASE_NOT_DURABLE`, check storage and both records before any new work.

```bash
sudo bin/solo-vps autopilot maintenance finish-receipt --operation "$OP" --json
```

Only a confirmed `SUCCESS` with verified packages is a clean result. `UNKNOWN` or `FAILED` requires review even when the versions match. Check the application externally and handle any reboot separately. Status and repeats do not prove current public health. A timeout or a lost terminal response can leave a reservation. Never interpret absence of an answer as permission for another installation.

If admission stopped at `ARMED`, the agent cannot install from that state. The administrator must verify the original package set, idle scope and unchanged host before a supported cancellation. An uncertain `INSTALLING` with old versions or mixed versions needs manual inspection. Never clear the host guard or edit the journals to force a retry.

The owner key and latest permission are in separate protected directories. The latest record replaces the previous terminal record. Retain external audit evidence as you go. A rollback of an entire running system can also rewind its state and clocks. Disable this sudo rule before restoring a host. Reconcile permissions externally first. To retire delegation, revoke pending approval, finish any admitted job, verify receipts, withdraw this account's exact rule with `visudo` and confirm the new policy. Keep verified records for recovery. Remove only your own temporary transfer files.
