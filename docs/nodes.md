# Server inventory

Experimental, from a full checkout of this branch. The v1.1.0 tag predates `nodes`. Continue using [observation](existing.md) for an existing pair. Groups describe placement within one trusted Coolify team and controller. Network boundaries, scheduling and availability remain separate responsibilities.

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

Worker registration requires an effective Coolify `SSH_HOST_KEY_CHECKING=enforce` policy. Rehearse it separately and review the effects on existing nodes. The CLI leaves this policy unchanged. For registration the trusted executor needs existing local Docker access to read the effective option through PHP in the panel container. Keep this authority away from the agent.

1. Test backup and recovery. Prepare a dedicated Ubuntu 24.04 amd64 host with Docker, Compose, git, curl and jq. Verify private routing from the panel, directory permissions, closed private ports, placement policy and independent rescue access. Add a dedicated SSH key in Coolify and allow it root access only to this worker from the panel network. Keep personal keys separate.
2. Before enabling the API, confirm external denial across every tunnel and proxy. The client uses only `127.0.0.1:8000`. That does not restrict other paths to Coolify. For 4.7.13, store a short-lived read/write token without sensitive read, deploy or delete in `$d/api-token` (0600). Use one OS account and one directory consistently. Stay with `list` when isolation is uncertain.
3. Replace the planned entry with the following template. Supply the real private IPv4 address and the **public** host key without its comment. `prepared_until` is the owner's readiness attestation, a Unix timestamp up to 900 seconds ahead. Zero blocks creation. Choose the intended group.

```json
{"name":"apps","cluster":"blue","role":"worker","ip":"10.23.0.5","port":22,"user":"root",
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

## Interruption and reversal

A repeat plan for an unchanged member returns `NO_OP`. After a lost response, run the plan again. Approving `RECONCILE` only completes the local receipt. `OUTCOME_UNKNOWN` blocks another POST. If the server is absent, wait until the original approval has expired and independently prove the request terminated with no record or queued work. During an exclusive window, run `nodes absence-plan --state "$d" --node apps` followed by `nodes resolve-absent --state "$d" --node apps --exclusive --confirmed-absent --approve-plan "$absence_plan"` using that plan's ID. The prior attempt remains archived. Renew the readiness attestation explicitly.

Back up the registry and receipts securely, separately from the token. Stop and compare with Coolify on any unowned record or drift. The CLI never adopts external servers or deletes a server. To reverse a successful registration, verify there are no resources or jobs, coordinate removal and key revocation with the owner in Coolify and retain the ledger. After expiry, follow the same absence-plan and resolve-absent workflow for the proven removal before dropping the registry entry. On `CHECK_VALIDATION` the server is registered. Inspect the job and readiness in Coolify. A replay never sends a second validation request.
