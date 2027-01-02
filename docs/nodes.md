# Server inventory

For a clean dedicated host, follow [Prepare a deployment worker](workers.md). Use the private listener port from that profile when entering the worker below. Continue with this page if your host already meets the prerequisites.

Use the **full v2.4.0 source** on Linux. The installed launcher returns `FULL_SOURCE`. This experiment adds prepared application servers to one Coolify 4.7.13 team. A single controller runs the panel. Each group describes placement. The operator owns isolation, scheduling and availability. Keep [observation](existing.md) separate.

## Inspect groups offline

Use a dedicated operator account on the controller. Check that the directory is new or belongs to this installation.

```bash
umask 077
d="$HOME/.local/share/solo-nodes"
mkdir -p -m 700 "$d"
bin/solo-vps nodes demo
```

Create a private `registry.json` there, mode 0600. Replace the placeholders from an independent inventory. Use the numeric team ID and the built-in Coolify server UUID. Verify each host fingerprint with `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub` through its independent console. Choose neutral aliases starting with a lowercase letter, using lowercase letters, digits and hyphens.

```json
{
  "schema": "solo-vps.inventory.v1",
  "team": 0,
  "controller_uuid": "<local-server-uuid>",
  "nodes": [
    {"name":"front","cluster":"blue","role":"ingress","host_fingerprint":"SHA256:<edge-pin>"},
    {"name":"primary","cluster":"blue","role":"controller","host_fingerprint":"SHA256:<local-pin>"},
    {"name":"apps","cluster":"blue","role":"planned"},
    {"name":"future","cluster":"green","role":"planned"}
  ]
}
```

Run `bin/solo-vps nodes list --state "$d"` for the local declaration. `UNCHECKED` means the panel has not been queried. You can give an agent reviewed output without granting directory access. Aliases and group names are visible.

- The `controller` runs the panel and can host applications.
- An `ingress` stays inventory-only. To show its role on the dashboard, save the built-in server's old description, add a short note to that description in Servers and check Dashboard and Servers. Recheck before restoring the original text. This creates no additional deployment target.
- A `planned` node reserves an alias without purchasing a host.
- A `worker` is a dedicated application host with its own address, SSH host key and dedicated Coolify credential. Use distinct `cluster` values for different groups. Each host belongs to one group.

## Register a prepared worker

Only `demo` and `list` work offline. Other commands require a trusted operator with existing Docker access on the panel host. The client resolves the running `coolify` container through the local Docker socket and sends the token over standard input to that exact container. The API request stays on `127.0.0.1:8080` inside its network namespace. Keep Docker, the container and its administrators trusted. Never grant these privileges to an agent. Before registration verify `SSH_HOST_KEY_CHECKING=enforce`. This global change can affect every existing server. Rehearse it separately. The CLI leaves it unchanged.

1. Test backup and recovery. Prepare a dedicated [amd64 worker](workers.md) with Docker, Compose, git, curl and jq. Verify private routing from the panel, directory permissions, closed private ports, placement policy and independent rescue access. Add a dedicated SSH key in Coolify and allow it root access only to this worker from the panel network. Keep personal keys separate.
2. Before enabling the API, confirm external denial across every tunnel and proxy. For 4.7.13, store a short-lived read/write token without sensitive read, deploy or delete in `$d/api-token` (0600). Use one OS account and one directory consistently. Stay with `list` when isolation is uncertain.
3. Replace the planned `apps` entry with the following template. Supply the real private IPv4 address and the **public** host key without its comment. `prepared_until` is the owner's readiness attestation, a Unix timestamp up to 900 seconds ahead. Zero blocks creation. Choose the intended group.

```json
{"name":"apps","cluster":"blue","role":"worker","ip":"10.23.0.5","port":2222,"user":"root",
 "ssh_host_key":"ssh-ed25519 <public-host-key>","private_key_uuid":"<dedicated-key-uuid>",
 "prepared_until":0}
```

4. Pause concurrent UI, CI, maintenance and operator changes. Check the private address and privileges in the registry. Review the plan and set `plan` to its approved `plan_id`. The token holder has write authority. `--exclusive` attests that the window is coordinated. Planning contacts Coolify and checks the worker's pinned SSH key.

```bash
bin/solo-vps nodes status --state "$d"
bin/solo-vps nodes plan --state "$d" --node apps
bin/solo-vps nodes apply --state "$d" --node apps --exclusive --approve-plan "$plan"
bin/solo-vps nodes status --state "$d"
```

Use a dedicated empty machine. Validation can also activate background management such as Sentinel. A status or replay reads registration and reported health. It does not recheck the global SSH policy. Verify that policy separately after changes.

For Coolify to validate the worker over SSH, include `--validate` on **both** plan and apply. The CLI checks the stored pin before requesting validation. Coolify may create a Docker network and alter directory permissions on the dedicated server. Registration requests the deployment role and no managed proxy. `REGISTERED` confirms the record. Check `reachable`, `usable`, Docker version and a test deployment before assigning projects. Arrange networks, routes and backups independently. Moving a live application requires a separate single-writer cutover plan. Revoke the temporary token and restore the original API policy afterward.

## Add a second worker

Start with a registered `apps` worker in the blue group and an unused `future` declaration in green. In the [2.0 lab](https://github.com/smisla-net/solo-vps/blob/v2.4.0/reviews/v2.0-acceptance.md), both groups shared **one** Coolify 4.7.13 panel. Each worker had its own private link, host key and deployment key.

![Coolify manages primary, apps and future. The front gateway is recorded only in Solo VPS.](assets/brand/fleet-en.svg)

1. Save and verify an encrypted copy of the current registry and receipts. Record which server runs the original application and how to check its data. Confirm there are no pending commands or deployments.
2. [Prepare the new machine](workers.md) using a separate directory such as `$HOME/platform/green/future/solo-worker`. Set `name=future`, `cluster=green` and the new addresses, interface and keys. Check both administrator access and rejection of the other worker's deployment key. Repeat after a reboot.
3. Follow the registration prerequisites above. In `registry.json`, change only the `future` row from `planned` to a full `worker` entry. Use its own panel credential UUID and a fresh readiness window. Keep the first worker, the controller UUID and all prior receipts. The owner makes this edit. A declaration alone creates no server.
4. Use `--node future --validate` in **both** registration commands. Check the correct private endpoint, group and alias before approval. A previous plan for `apps` cannot add `future`. If you lose the reply, reconcile the membership before trying anything else.
5. From the owner's team, check **Dashboard** and **Servers**. Each server name should link to its own details. Check `nodes status` and confirm both workers are registered, usable and reachable. Confirm a second plan for each returns `NO_OP`. Check the original application, then select the new host explicitly for a separate test deployment. Compare each application on its intended host. Verify backup and monitoring independently. Revoke the temporary token and restore the API policy.

The Dashboard lists at most eight servers in this Coolify version. Use Servers for the complete list. `front` is listed only in Solo VPS. Placement groups do not create separate teams, network isolation, replication or automatic failover. An existing project keeps its original host until the owner arranges a [move](portable.md).

**Check monitoring separately.** `reachable` and `usable` reflect the panel’s assessment. When using Sentinel, confirm that **each** server sends new reports. After a reboot or container replacement, check the panel address, name resolution, TLS and last report time again. If the application responds but the timestamp stays fixed, start with the path from that server to the panel. Keep certificate checks on and do not register the server again.

## Interruption and reversal

A repeat plan for an unchanged member returns `NO_OP`. After a lost response, run the plan again. Approving `RECONCILE` only completes the local receipt. `OUTCOME_UNKNOWN` blocks another POST. If the server is absent, wait until the original approval has expired and independently prove the request terminated with no record or queued work. During an exclusive window, run `nodes absence-plan --state "$d" --node apps` followed by `nodes resolve-absent --state "$d" --node apps --exclusive --confirmed-absent --approve-plan "$absence_plan"` using that plan's ID. The prior attempt remains archived. Renew the readiness attestation explicitly.

Back up the registry and receipts securely, separately from the token. Stop and compare with Coolify on any unowned record or drift. The CLI never adopts external servers or deletes a server. To reverse a successful registration, verify there are no resources or jobs, coordinate removal and key revocation with the owner in Coolify and retain the ledger. After expiry, follow the same absence-plan and resolve-absent workflow for the proven removal before dropping the registry entry. On `CHECK_VALIDATION` the server is registered. Inspect the job and readiness in Coolify. A replay never sends a second validation request.

Keep `registry.json`, `registrations.json`, `dispatch-*.json` and `absent-*.json` together in an encrypted backup. Exclude `api-token`. `JOURNAL_MISSING` or `JOURNAL_INVALID` means stop and reconcile with an independent copy, the panel and the task queue. Do not create an empty journal. Loss or rollback of the entire directory cannot be detected locally. The unpublished prototype's older receipts lack dispatch evidence and cannot be converted automatically. The 128-entry input limit is a schema bound. Real deployments were tested with two workers and one panel.
