# Rebuild a host from a protected generation

Protect one small Coolify installation against loss of the machine and its local journals. Save a consistent copy while the panel and applications are stopped. Rehearse restoration on a separate empty host. The new host stays in quarantine.

The rebuild profile excludes the separate [sensor](charts.md#sensor) project. To verify chart archives use [`restore-charts`](charts.md#restore). This leaves application, key and receiver provisioning to the owner.

## Check the scope first

The installed launcher reports `FULL_SOURCE`. Use the full **v2.4.1** checkout on a trusted Linux controller and a separate root-owned copy at `/root/solo-rebuild` on each host. Use `umask 077` before checkout. The controller needs Python, OpenSSH, age and PyYAML available to `/usr/bin/python3 -I` (package `python3-yaml`). Both hosts need the same reviewed images, Docker Compose, PyYAML and a guided Ubuntu 26.04, Ubuntu 24.04 or Debian 13 on amd64 installation with `ops` and guest SSH port 22. Install `age` on the source.

Match the distribution, release and architecture on the source and replacement. Legacy `solo-vps.rebuild.generation.v1` generations mean Ubuntu 24.04 amd64. A `solo-vps.rebuild.generation.v2` generation includes `source.system`. Do not edit the generation format or the `solo-vps.rebuild.v1` input schema. The controller rejects an OS mismatch before isolation. Complete maintenance and check final receipts before starting.

This experimental profile covers a single Reviewed 4.7.10 host, Sentinel 1.1.5 or 1.1.10, one local panel server and one to four [Portable services](portable.md). Each service must match the template on disk and in Coolify. Use local volumes on the system filesystem. One control dump may occupy up to 24 MiB. Application dumps and uploads together may occupy up to 64 MiB. The serialized generation has a separate 128 MiB limit.

**Check Sentinel before stopping writes.** Coolify can replace 1.1.5 with 1.1.10 on its own. For `rebuild`, both the version and the full Docker image ID must match between the archive and the empty destination. Two image stores can report different IDs for the same release. If they differ, stop before import. Keep local image tags intact. After import Solo VPS checks the running instance, its API, the panel endpoint and a fresh report in the database. Chart history has a [separate recovery procedure](charts.md).

Stop for a different procedure if you use Stable 4.7.13, Mini, workers, a recovered observer, third-party stacks, remote storage mounts, rotated panel key history, API tokens, scheduled jobs or external integrations. Do not downgrade, disconnect resources or remove a guard to fit this procedure. Keep existing backup and [recovery-kit](disaster-recovery.md) coverage for everything outside the profile.

## 1. Prepare the controller

Create one private `solo-rebuild` directory per host outside any repository or live state. Use absolute paths, mode `0700` for directories, `0600` for files and no links. Only the owner can use these files. The controller needs a dedicated Ed25519 private key named `admin` that works without prompts. Verify its access to `ops` and passwordless sudo in a second session. Place the public host key obtained through a trusted console in `host.json`. Replace every placeholder in the examples.

```json
{
  "schema": "solo-vps.rebuild.v1",
  "host": "192.0.2.10",
  "port": 22,
  "ssh_host_key": "ssh-ed25519 <verified-public-host-key>"
}
```

On the source only, write `inventory.json` from your independently maintained inventory. List every service once in ascending slot order. Use the Coolify service UUID and immutable local **image IDs** for the app and PostgreSQL. Keep the corresponding images available separately. Use the public recipient for a dedicated age identity stored outside both hosts. Keep its recovery copy separate from the encrypted data.

```json
{
  "schema": "solo-vps.rebuild.v1",
  "recipient": "<age-public-recipient>",
  "services": [
    {
      "slot": "notes",
      "service": "<coolify-service-uuid>",
      "image": "sha256:<application-image-id>",
      "postgres": "sha256:<postgres-image-id>"
    }
  ]
}
```

## 2. Capture one recovery point

Set `SOURCE` to the source workspace and check `services` and `stops_panel`. Except for `inspect`, these commands connect to the specified machine, including plans. `--lab` still opens a real SSH session via a loopback forward. Use the exact `plan_id` as `CAPTURE` only after approving downtime. Stop competing deployments, jobs, backup timers and writers for the whole operation. The `--exclusive` flag records your confirmation. It cannot pause independent systems.

```bash
bin/solo-vps rebuild capture-plan --state "$SOURCE" --json
bin/solo-vps rebuild capture --state "$SOURCE" \
  --approve-plan "$CAPTURE" --exclusive --json
bin/solo-vps rebuild status --state "$SOURCE" --json
```

`CAPTURED` reopens the source. Check the panel and every service before resuming other work. The controller writes `$SOURCE/$CAPTURE.age`. Keep the `sha256` returned by `capture` in an independently authenticated record. Add the `captured` timestamp from `inspect` below. Copy the encrypted file, exact image artifacts and required build inputs to independent storage. Record the object version or snapshot ID. Read that precise version back into a private directory. Set `ARCHIVE` to the returned file, `HASH` to the trusted digest and `IDENTITY` to the separate native age key file. Use Bash for the following commands.

```bash
copy_args=(--archive "$ARCHIVE" --sha256 "$HASH" --identity "$IDENTITY")
bin/solo-vps rebuild inspect "${copy_args[@]}" --json
```

`GENERATION_CHECKED` confirms the encrypted file, decryption and internal structure. Restoration remains `UNTESTED`. Check the timestamp against your acceptable data loss. Rehearse a restore before relying on the copy. The age identity stays on the controller.

## 3. Isolate an empty replacement

**A specially prepared empty host is an external prerequisite.** The normal [setup walkthrough](setup.md) asks you to register an owner. That path produces an occupied panel. Stop before registration. Never delete accounts, edit setup records or expose an unclaimed panel to satisfy a check. This release provides no automatic preparation of an ownerless replacement. The tested procedure is the [isolated KVM rehearsal](https://github.com/smisla-net/solo-vps/blob/v2.4.1/experiments/topology/lab/REBUILD.md).

Before platform setup, isolate the replacement at the provider or lab boundary. Keep independent console access and a second verified SSH session with sudo. The replacement needs its own machine ID, host and administrator keys, panel SSH key, and guided Solo VPS registration with the platform step complete and a successful verification. The ordinary host checks require the registered public IPv4 address on a local interface. The panel must have zero users, projects, deployments and services. Use the same panel name, private resolution to this machine, an independent TLS key, the pinned proxy and a certificate chain trusted by the host and every new Sentinel. Do not move public traffic. Supply the same platform images and preload the exact application and PostgreSQL images. Set `TARGET` to the separate workspace from step 1.

The lab configures the proxy, name, TLS and Sentinel on an empty panel before running the wizard verification. Its private address and CA adapters exist only in the test environment. The lab adds trust again inside the replacement Sentinel. Trust in the operating system alone is insufficient. Do not run lab scripts on a real host. Stop if the prerequisites cannot be established independently.

Review the returned `ISOLATE_PLAN` before setting `ISOLATE`. This step changes nftables and systemd. It closes public traffic and outbound connections including Docker forwarding. It allows internal traffic on the expected Docker bridges, loopback, DHCPv4 and SSH to guest port 22 over IPv4. Network names and the host administrator are trusted. Do not use a conflicting firewall manager or external bridge.

```bash
bin/solo-vps rebuild isolate-plan --state "$TARGET" "${copy_args[@]}" --json
bin/solo-vps rebuild isolate --state "$TARGET" "${copy_args[@]}" \
  --approve-plan "$ISOLATE" --exclusive --console --json
```

The `isolate` command returns `ISOLATED`. Until the boot changes, `status` reports `REBOOT_REQUIRED` and exits with code 2. Reboot **only the replacement** through your independent management channel. Confirm console access, SSH and sudo, then check the reservation.

```bash
bin/solo-vps rebuild status --state "$TARGET" --json
```

Require `ISOLATED`, `quarantine=true` and `reservation=true`. Test the incoming and outgoing blocks from independent endpoints, including the panel and applications. Stop before sending application data if any check fails.

## 4. Restore and check privately

Ensure that the old machine cannot serve requests or write data even if it boots again. If it is running, reconcile all changes since capture first. The operator is responsible for fencing. The tool records `OWNER_ATTESTED`. Only then approve `RESTORE_PLAN` as `RESTORE`. The encrypted generation contains panel secrets. The controller sends the verified contents over the pinned SSH channel after the target confirms the reservation and quarantine.

Use a distinct localhost SSH key on the replacement. The import keeps the new key and its existing authorization. Solo VPS checks the public key derived by Coolify against its file, an active `ops` authorization and a new, pinned SSH session. The new `APP_KEY` stays in effect. Exactly one previous key, the source `APP_KEY`, is retained for decryption. Keep the encrypted generation private, including after recovery.

```bash
bin/solo-vps rebuild restore-plan --state "$TARGET" "${copy_args[@]}" --json
bin/solo-vps rebuild restore --state "$TARGET" "${copy_args[@]}" \
  --approve-plan "$RESTORE" --exclusive --old-host-fenced --json
bin/solo-vps rebuild status --state "$TARGET" --json
```

`PRIVATE_VERIFIED` means the panel and local writers passed private checks. The target keeps its new registration, quarantine and reservation. Verify representative database rows, file contents, owners, local routes and a fresh backup. Confirm the expected accounts and review all stored credentials and delivery jobs before any future traffic decision. This version has no public handoff command. Never flush the rules, remove a reservation or turn the previous writer back on to finish the exercise.

Coolify starts Sentinel by version. Solo VPS requires the standard registry, compares the local tag with the captured image ID before launch and checks the running image afterwards. Keep the quarantine and the exclusive window in place. Do not retag or replace images. Compose starts the three control containers by digest.

Coolify can independently replace a stalled Sentinel during startup. Solo VPS records the container ID just before requesting a launch. If the reply disappears, it can reconcile a different, matching instance without repeating the action. This observation cannot identify who started that instance. Before allowing writes and during the final check, Solo VPS verifies the expected container, private network, panel alias and process start time around a fresh report. A reboot can change the process start time. If the container ID changes after binding, keep the target isolated and investigate.

On an empty replacement the sensor ID must remain stable during each check. If it changes between two complete checks, Solo VPS verifies the image and configuration again. After binding, the database must receive a report newer than the imported timestamp, the report seen at binding, the database clock at binding and the current process start. The report must be less than five minutes old and cannot be in the future. For `CHECK_PRIVATE_HEARTBEAT`, check clock synchronization, the private route and sensor health. If the old clock was ahead, wait for a newer report. Leave the database timestamps and reservation intact.

If power is lost during publication of the key history, a private `.solo-env-*` file can remain in the panel's source directory. Treat it as a secret and keep the host isolated. Never use it to bypass `INSPECT_PARTIAL_IMPORT`.

## If a command stops

Start with `rebuild status --state "$SOURCE"` or `rebuild status --state "$TARGET"`. Keep the original code and verified pin. Save the operation, phase, archive digest and plan IDs in your private operation record. An exit code of 2, a disconnected session or `RETRY_STATUS` can mean the last effect already happened.

- **Source on the same boot.** For `CAPTURE_PENDING`, repeat the approved `capture`. Before `STORED`, you can choose `cancel-capture` with the original ID and `--exclusive` instead. If you already started cancellation, finish it. From `STORED`, finish capture. If the original reply was lost after completion, the same `capture` retrieves the existing encrypted bytes while the journal is current.

- **Source restarted or a sealed file is lost.** Recheck the source, its ownership of all writes and stopped jobs. Obtain a new `return-source-plan`. Inspect `next_action`. `ABANDON_GENERATION` means the copy is unusable. Only approve `return-source` if this is still the authoritative host, no replacement has been promoted and you accept the disposition of the copy. Check the services and take a new backup after an abandoned capture. If the reply is lost, request `return-source-plan` again and check the operation ID. A newly published reservation or a change to `ABORTING` alters the plan. On `PLAN_CHANGED`, recheck the state and approve the new plan separately. A reboot rules out resuming the old freeze.

```bash
bin/solo-vps rebuild return-source-plan --state "$SOURCE" --json
bin/solo-vps rebuild return-source --state "$SOURCE" \
  --approve-plan "$RETURN_PLAN" --exclusive --json
```

- **Target.** On `RESTORE_PENDING`, compare the original receipt, reservation, quarantine, phase and `restore-plan` before resuming the same operation. At `STAGED` or `OPENING` inspect `writer_access` in inventory order. A database login, file access, an `ACTIVE` service or an `UNKNOWN` result can all mean writes are possible. Never restart the old writer or replay a dump over new data.

- **A restart during `STAGED` or `OPENING`.** Verify the original source is still fenced. Check the private panel, both directions of isolation, every service and its write access. Request `restore-plan` again. `REAUTHORIZE_OPENING` binds a fresh plan to this boot, the previous approval and the observed services. Only approve it for the same operation and generation. A confirmed `restore` proceeds forward without importing those databases again. Investigate `UNKNOWN` first.

- **Waiting for the replacement.** The controller allows 180 seconds plus 240 seconds per service for the locked check before transfer. A timeout does not prove that an operation stopped. Keep the same journal and check `status` before doing anything else.

- **An earlier success followed by a failed check.** `phase=PRIVATE_VERIFIED` records the last completed step. If `status` now returns `CHECK_REPLACEMENT`, keep the quarantine in place. Look at `failed_check` and `writer_access`. `SERVICE_READ_TIMEOUT` means the read of a saved Coolify service exceeded 120 seconds. Check local load and the panel, then repeat only `status`. A previous receipt does not confirm current readiness.

- **Uncertain outcome.** For `INSPECT_PARTIAL_IMPORT`, `REVIEW_REBOOT`, an ambiguous service start or `CHECK_REPLACEMENT`, keep the target isolated. Preserve both journals and investigate with the operator. When you can prove that no new data will be lost, prepare another empty machine and use new plans. The command cannot certify public availability or reconcile two divergent databases.
