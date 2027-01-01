# Move one service

Move a portable Coolify application with its PostgreSQL database and uploads between two servers. **Schedule downtime.** You can still return to the original server at `STAGED`. After `RELEASED`, continue on the destination only. The owner switches public traffic separately.

## Check compatibility

This experimental workflow requires an application designed for the [portable service template](https://github.com/smisla-net/solo-vps/blob/v2.3.0/templates/portable/compose.yaml). For an existing service with its own layout, use the [move inventory](move.md) first. Importing an arbitrary deployment, including its environment, routes and jobs, needs a separate procedure.

- Use a guided Ubuntu 24.04, Ubuntu 26.04 or Debian 13 host (amd64) on Stable Coolify 4.7.13 and a [worker](workers.md) already [enrolled](nodes.md) with that panel. Keep Mini, ingress hosts and other host profiles out of this procedure. Check the worker and panel separately. No host operation may be pending.
- Use one trusted web process in the foreground as UID and GID `10001`, Python 3, `/usr/bin/psql`, a read-only root filesystem and only the two web mounts in the template. `GET http://127.0.0.1:8080/health` must return HTTP 200 with exactly `ready`. No other writers, public ports, independent jobs, automatic migrations or schema changes during the move.
- Use PostgreSQL 16 from the template, one nonempty database `portable`, one application role `solo_app` and plain persistent tables, sequences and indexes in `public`. Keep the database at or below 96 MiB. The custom dump plus files, and the plain dump, each have a 64 MiB limit. Rehearse with the actual schema. Additional schemas, routines, explicit table grants, extensions beyond `plpgsql`, replication and large objects can block a transfer.
- Keep uploads under `/solo/files/data` with `umask 077`. Limit them to 4,096 entries and 16 levels. Use regular files and directories owned by `10001:10001`, without links, special files or group or world write permissions. Solo VPS scans up to 256 containers per host including stopped ones and rejects overlapping storage.

**Keep both services unreachable from the public network.** Leave the destination without a Coolify domain, proxy route or tunnel. Check from an independent network and exclude other clients on the service network. `PRIVATE_READY` covers local probes inside the container. `public_handoff: false` means this CLI did not change routing. It cannot prove that someone else has not exposed the service.

## Prepare two services

Use the verified full v2.3.0 checkout on each machine. The installed launcher returns `FULL_SOURCE`. For the **first** deployment, run the following from a root-owned checkout on the source. On the other machine use `target` in both commands. Each plan returns a `plan_id`. Review it, then set `PLAN` to that value for the matching action. Never initialize an existing directory.

```bash
sudo bin/solo-vps migrate init-plan --slot blog --mode source
sudo bin/solo-vps migrate init --slot blog --mode source --approve-plan "${PLAN:?}"
```

Create a separate Coolify Service on each server with the same template, application image and command. Keep the slot name `blog` in the paths or replace it everywhere. Leave the supervisor, per-service password generation, network and PostgreSQL entrypoint intact. The web process connects to `database` with the supplied `PG*` variables. Only the original application starts. Both database containers must be healthy. The empty service waits for permission to start its application.

On a trusted Linux controller with Python 3, OpenSSH and `age`, create a **new** private directory outside Git and all existing state. Keep it until the move is verified.

```bash
umask 077
m="$HOME/private-transfer/solo-migration"
mkdir -p "$(dirname "$m")" && mkdir "$m" &&
  install -m 600 templates/portable/profile.json.example "$m/profile.json"
```

Fill `profile.json` with verified IPv4 addresses, SSH ports, both Ed25519 host public keys from the consoles (two fields), Coolify **service** UUIDs, slots and the public `age` recipient. Store the matching decryption identity separately. For matching image stores use the same running Docker `.Image` IDs on both hosts. Store the two private Ed25519 login keys as `$m/source` and `$m/target`, mode `0600`. Both must work without prompts for `ops` with `sudo -n`. Give the keys only to the trusted controller.

The `solo-vps.portable.v1` example assumes Ubuntu 24.04 on both sides. For a new profile set `schema` to `solo-vps.portable.v2` and add `system` under both `source` and `target`. Choose `ubuntu-24.04-amd64`, `ubuntu-26.04-amd64` or `debian-13-amd64` for each host. Check both systems before freezing writes.

The Debian 13 trial used the same OS on both hosts. For a pair of different distributions, rehearse on test data first and check the return path before transferring write access.

If one Docker engine uses the classic store and the other uses containerd, keep both classic IDs in the top-level `image` and `postgres` fields. Add the field below at the same level. Set `side` to the containerd host (`source` or `target`) and insert its full IDs. Solo VPS follows the local manifest to its image configuration with `ctr`. A matching tag alone is insufficient. Keep the verified profile with the protected copy. The archive alone cannot recover every ID from both stores.

<div class="language-json highlight"><pre><code>{
  "containerd": {
    "side": "source",
    "image": "sha256:REPLACE_WITH_RUNNING_WEB_IMAGE_ID",
    "postgres": "sha256:REPLACE_WITH_RUNNING_DATABASE_IMAGE_ID"
  }
}</code></pre></div>

## Stage during the outage

On the controller, run the read-only commands below. Both use SSH and verify both services. They check host bindings and accepted receipt states. Verify the running Coolify release and the worker profile independently.

```bash
bin/solo-vps migrate status --state "$m"
bin/solo-vps migrate stage-plan --state "$m"
```

Before continuing, stop traffic, background writers, deploys, updates, backup jobs and any competing administrator. Independently restore a recent protected copy and verify the records, files, configuration and keys. Keep that copy outside the two hosts. The flags record **your confirmation**. Local locks only cover individual requests. Review a fresh plan. From here on, use the `plan_id` of the matching action in each command.

```bash
bin/solo-vps migrate stage --state "$m" --approve-plan "${STAGE_PLAN:?}" \
  --exclusive --restore-tested
bin/solo-vps migrate status --state "$m"
```

`stage` reserves the empty destination, stops the foreground process, blocks `solo_app` login, closes its sessions and seals the uploads. Solo VPS transfers the data over pinned SSH, keeps `transfer-<operation>/data.age` and `receipt.json` on the controller, then compares the logical dump and file set. A repeated dump can have different archive bytes. At `STAGED` both application gates are closed. Verify the recorded `archive_sha256` and retain the independent backup.

## Choose one direction

**Open the destination.** `activate` permanently releases the old writer before granting the destination role and files. Only after the application account connects to the intended database can the new process start.

```bash
bin/solo-vps migrate activate-plan --state "$m"
bin/solo-vps migrate activate --state "$m" --approve-plan "${ACTIVATE_PLAN:?}" --exclusive
bin/solo-vps migrate status --state "$m"
```

Wait for `PRIVATE_READY`. Check a saved record and its upload privately, write a new test record and verify it from a fresh session. Confirm that the old service cannot write. The owner can now direct traffic to the new service, test HTTPS and enable jobs on one side. `public_handoff` stays `false`. To move back later, use the current writer as the new source and a new empty service on the previous server.

**Return before release.** Choose this instead of activation while the original still controls the decision. At `RESERVED` the source may still be serving. After `RETURNED`, check the source and leave the cancelled destination sealed. A new attempt needs a fresh target and controller directory.

```bash
bin/solo-vps migrate return-plan --state "$m"
bin/solo-vps migrate return --state "$m" --approve-plan "${RETURN_PLAN:?}" --exclusive
```

## After an interruption

Keep both services, the exact source revision, profile, SSH pins, keys and disks. Do not edit a receipt or roll back a live disk. Read `migrate status`. Fix both private connections and database name resolution even for a return. Repeat the appropriate plan. A changed phase, grant or boot can invalidate an old confirmation. Completed operations yield `NO_OP` with a fresh plan.

- For `CLOSING` or `COPYING`, keep the window exclusive. Check the Docker supervisor restart and database, then replan `stage` or `return`. At `GATE_NOT_DURABLE`, repair storage before another read.
- At `OPENING` or `RETURNING`, a killed handler may have enabled database login or transferred file ownership. Inspect `interrupted_access`. Leave the runner gate closed. The approved retry fences both resources again before its connection test. `UNVERIFIED` means grants are `UNKNOWN`. Treat both hosts as potentially writable and do not infer safety from a missing response.
- From `RELEASED` onward the decision is `FORWARD_ONLY`. Resolve health or credential errors on the chosen destination, then replan `activate`. With `ARCHIVE_REQUIRED`, use `migrate archive-plan --state "$m"` followed by `migrate archive --state "$m" --approve-plan "$ARCHIVE_PLAN" --exclusive` if the original sealed data still verifies. Stop for investigation on mismatch, uncertain identity or missing evidence. The transfer file alone cannot restore a host.

After a hard stop during file restore, a private `.incoming-*` directory can contain plaintext under the target slot. Keep access restricted. Only the owner may remove a confirmed leftover after ruling out live work, verifying the durable copy and checking the gate. Never clean the slot by wildcard.
