# Deployment workers

Add a server for applications while keeping one Coolify panel. This opt-in workflow uses a **new Ubuntu 24.04 amd64 machine**, a separate management connection, an existing private IPv4 network and a trusted Linux controller. The [server inventory](nodes.md) describes placement groups. A gateway, Mini member or existing application server cannot be repurposed with this workflow.

## Before the first plan

Before changing the server, verify **Coolify 4.7.13** and the [registration prerequisites](nodes.md) including `SSH_HOST_KEY_CHECKING=enforce`. The normal Reviewed installation uses 4.7.10. It cannot enroll this worker via this integration. Do not change channels or restart a production panel as part of preparation.

Require sole control of the firewall. Exclude boot jobs that reload or flush nftables. Solo VPS refuses an active or enabled stock `nftables.service` and leaves it untouched. Use a distinct Ed25519 bootstrap key. From the first claim through hardening the receipt pins its public fingerprint. Keep the exact file until `READY`.

Use a clean, verified full v2.1.1 checkout. The installed launcher reports `FULL_SOURCE`. Keep a tested recovery console open. Confirm the machine is dedicated and empty and that no other operator, automation or provider provisioning job can write to it. A plan contacts the host over pinned SSH. Only `nodes demo` and `nodes list` inspect the inventory offline.

- Use key-only root bootstrap on guest port 22. A management NAT can use another external port. Keep the console and the bootstrap key until `secure` succeeds. Avoid customized sshd include trees and Match blocks.
- Use a separate physical or virtual private NIC with a directly connected panel peer. The owner protects this path and its source addresses. VPN endpoints on the worker, existing firewalls, custom forwarding, public application ports and shared hosts are outside this profile. The inbound policy permits management SSH, the declared private deployment listener, return traffic, DHCP and ICMP. Forwarding is closed to new traffic from outside Docker bridges.
- Choose four different Ed25519 public keys. Verify the host key in the provider console. Keep the human private key on its own workstation and the deployment private key in Coolify. The latter grants root on this worker. Never reuse it on another host.

```bash
umask 077
make runtime-tools
w="$HOME/platform/blue/apps/solo-worker"
mkdir -m 700 -p "$w"
```

Keep the root login key at `$w/bootstrap` and a dedicated automation key at `$w/admin` on the trusted controller. Both must be private regular files, mode 0600, usable in batch mode without an agent. Set `$w/worker.json` to mode 0600. Replace these examples with your verified values. Public keys have two fields without comments. Keep the directory outside Git, all live state trees and the setup checkout. Use one directory per worker.

```json
{
  "schema": "solo-vps.worker.v1",
  "name": "apps",
  "cluster": "blue",
  "role": "worker",
  "connect_host": "192.0.2.20",
  "connect_port": 22,
  "ip": "10.23.0.5",
  "peer": "10.23.0.4",
  "interface": "ens7",
  "port": 2222,
  "ssh_host_key": "ssh-ed25519 <verified-host-key>",
  "admin_key": "ssh-ed25519 <controller-public-key>",
  "human_key": "ssh-ed25519 <human-public-key>",
  "panel_key": "ssh-ed25519 <dedicated-coolify-public-key>"
}
```

**Development branch.** Published version 2.1.1 only reads `solo-vps.worker.v1` for Ubuntu 24.04 amd64. Keep that format on existing workers. Complete pending operations with their original source version.

To test a **new, clean machine** with a verified development checkout, change `schema` in the example to `solo-vps.worker.v2` and add the top-level field `"system": "ubuntu-26.04-amd64"` or `"system": "ubuntu-24.04-amd64"` to match the installed OS. Both the schema and the OS are part of the membership fingerprint and plan. Stop before preparation if the OS differs. For a replacement, use a distinct name, new keys and the retirement procedure below.

## Prepare and secure

Run each command separately. Assign the returned `plan_id` to the corresponding shell variable only after reviewing that action on the intended machine. `--exclusive` and `--console` confirm your checks. The plan does not grant permission.

```bash
bin/solo-vps worker prepare-plan --state "$w"
bin/solo-vps worker prepare --state "$w" --exclusive --console --approve-plan "$prepare_id"
```

At `PREPARED`, sign in as `ops` from the independent human workstation using its key and verified host pin. Check `sudo -n true`. If login fails, preserve the root session and repair access first. The next stage disables ordinary root SSH and password login. It installs an inbound filter before starting Docker, then the private deployment listener.

```bash
bin/solo-vps worker secure-plan --state "$w"
bin/solo-vps worker secure --state "$w" --exclusive --console --login-verified --approve-plan "$secure_id"
bin/solo-vps worker status --state "$w"
```

`READY` verifies host configuration. Panel membership and backup coverage are still `UNKNOWN`. From the panel network, confirm the pinned deployment login on the declared port. Check that a different source cannot connect. Reboot in the exclusive window and repeat the checks. Then [register this worker](nodes.md) with the same private IP, port, host key, cluster, alias and the dedicated Coolify key UUID. Keep the panel API private. Confirm `usable`, `reachable` and an actual deployment. Plan traffic and off-host backups separately. See `/etc/solo-vps/AGENTS.md` and `/etc/solo-vps/INFRA.md` on the worker.

## Maintenance window

Pause new jobs and wait for existing deployment sessions to end. Record application health. A pause disables the separate SSH service, including across reboot. It leaves Docker, application writers and administrator access in place. Coolify can report the server unreachable while paused.

```bash
bin/solo-vps worker pause-plan --state "$w"
bin/solo-vps worker pause --state "$w" --exclusive --console --jobs-paused --approve-plan "$pause_id"
bin/solo-vps worker status --state "$w"
```

After maintenance, confirm the expected policy, administrator access and healthy applications. Review the new plan.

```bash
bin/solo-vps worker unpause-plan --state "$w"
bin/solo-vps worker unpause --state "$w" --exclusive --console --jobs-paused --approve-plan "$unpause_id"
```

Repeat the panel and application checks before resuming scheduled jobs.

## Replace or retire

Create the replacement separately with a new alias, host identity and dedicated keys. Check its placement in Coolify. Independently restore the backup, move the workload, prove a single writer and verify its route before draining the old host. Coordinate the removal of the old server entry and key in Coolify with the owner. Preserve its receipts and follow the [confirmed absence procedure](nodes.md). Do not delete data to make a check pass.

```bash
bin/solo-vps worker retire-plan --state "$w"
bin/solo-vps worker retire --state "$w" --exclusive --console --drained --approve-plan "$retire_id"
```

Deleting the entry in Coolify does not prove the guest is empty. The application or Sentinel can remain on the host. From the verified administrator shell, inspect `sudo docker ps -a`, `sudo docker volume ls` and `sudo ss -Hnt sport = :2222` (substitute the deployment port). `DEPLOY_SESSION_ACTIVE` means a connection still exists. Let it close or drain it through the panel. Recheck the application owner’s backups and job state before removing any remaining resources. Generate a new plan only after the checks succeed.

`WORKER_BUSY` includes stopped containers and volumes. Check Sentinel and residual jobs independently. `RETIRED` means that the worker's dedicated key is removed and the deployment listener is off. Check the old key fails before and after reboot, verify the administrator separately and confirm the new deployment. Keep the previous server isolated until the owner signs off. Solo VPS never purchases or deletes the machine.

## Interrupted operation

Run `worker status` with the same checkout and profile. If the first administrator is incomplete, use the verified console and repeat `prepare-plan`. `NO_OP` preserves a finished receipt. With `OPERATION_PENDING` or `REBOOT_REQUIRED`, stop every previous controller, verify the prior effects in the console and reboot the dedicated worker in an approved window. Review the **same stage** again and approve the new plan only if it returns `RESUME`. A mismatched guard, unknown keys or a changed file requires investigation. Never erase the reservation. The worker stays outside single and Mini even after retirement.

A changed bootstrap credential yields `BOOTSTRAP_KEY`. Restore the exact original file on the controller. For `SERVICE_DRIFT`, keep the listener closed and review the effective units, overrides and daemon state on the console. A changed file or unapproved drop-in blocks activation.

`CHECK_DOCKER_INSTALL` during an interrupted `secure` means the CLI cannot prove the engine is empty. Preserve the claim. Keep the machine isolated at the provider and block panel jobs. In the console check `sudo dpkg --audit`, the approved files, `systemctl cat solo-worker-filter docker` and the live `sudo nft list table inet solo_worker`. Only a qualified operator may finish a known incomplete package operation or start a known stopped daemon after confirming the exact policy and Docker dependency. If any origin or data is unclear, stop for recovery. Do not delete volumes. With an empty, working engine, use a fresh reboot and the same checkout to repeat the secure plan.
