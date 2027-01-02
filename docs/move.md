# Prepare for a move

Before releasing the original VPS, check that every application database, uploaded file and mounted directory can be recovered elsewhere. Leave the original host running while you inventory copies and try an isolated move using the same OS release, Coolify version and Solo VPS revision.

The v2.4.1 move planner checks a local inventory and the recovery kit. Declare every resource you need before using the report to plan a rehearsal. If the original VPS is already lost, follow the [lost-VPS recovery guide](disaster-recovery.md).

## 1. Describe the applications

On the **Linux workstation or WSL**, open the reviewed v2.4.1 checkout with system Python 3.11+ and PyYAML. Use your regular account. No registration or connection to a VPS is required.

```bash
bin/solo-vps move --init
bin/solo-vps move
```

Enter the source versions, the exact tag or full lowercase Git commit used for the kit, and the maximum acceptable backup age in hours (1–8760, default 24). For each app name its PostgreSQL databases and persistent volumes or bind mounts. Use a comma-separated list or explicitly enter `-` for none. Use the same alias for a shared resource. For example, enter `blog`, `db`, `uploads` and finish with Enter. Up to 100 applications, unique databases and volumes combined are supported.

For Debian enter `13`. The wizard writes `version = 2` and `system = "debian-13-amd64"` to the TOML inventory. Version 2 also supports `ubuntu-24.04-amd64` and `ubuntu-26.04-amd64`. Version 1 uses only the `ubuntu` field. Never set both fields.

Use aliases safe to display in the report. Start with a lowercase Latin letter and use up to 32 lowercase letters, digits, underscores or hyphens. Keep all credentials, private names, bucket paths and URLs out of this file and the transcript.

Only `--init` writes a file. It creates `move.toml` beside the controller configuration, normally `~/.local/share/solo-vps/config/move.toml`, and refuses to overwrite it. The first report will show missing evidence. For a different location, pass `--inventory /absolute/path/move.toml` to both commands. Store it outside source trees in a private Linux directory. Use regular owner-only files (mode `0600`) for the inventory and kit. Avoid symlinks and shared folders.

## 2. Record evidence

Edit the generated file on the workstation. Leave missing facts empty. Every review item starts as `false`. Change it to `true` only after checking the statement beside it.

- [Export and verify the recovery kit](disaster-recovery.md) with the source revision in the inventory. On the workstation, check the independent copy and record its SHA-256 as `kit_sha256`. Run `sha256sum "$HOME/solo-vps-recovery-kit.tar.gz"` on that copy. For a different archive, add `--kit /absolute/path/kit.tar.gz` to the report command.
- The CLI checks the local archive, manifest, file checksums, revision, digest and expected SOPS structure. It accepts a kit up to 32 MiB compressed and expanded, with at most 1024 members. Verify that you can actually decrypt the backup bundle and reach restic separately. Check the age backup, original Coolify key, workstation access, provider and DNS. Keep the private keys separate.
- Record [restic files](backups-restic.md), the [Coolify instance database](operations/coolify-backups.md), [application PostgreSQL dumps](database-backups.md) and volume backups separately. Review every mount, external dependency, background job and source of writes. Each volume needs an application-specific backup and restore procedure. Select `archive`, `snapshot` or `file_copy` for `method`.
- For each app set `image` to the immutable digest, including `sha256:`. After an independent pull, enter the actual `pulled_image` and `pulled_at`. A tag alone cannot identify the image.

| Copy field | What to record |
| --- | --- |
| `location` | `object_storage`, `workstation` or another independent `external` location. `vps` means the only copy is on the original server. |
| `backup_at` | Original snapshot or dump time. Transferring an old file today preserves its original age. Use a timestamp with a time zone, e.g. `"2026-01-01T12:00:00Z"`. |
| `copy_id` | SHA-256 of the archive, the full restic snapshot ID or a SHA-256 fingerprint of an immutable copy identifier or file manifest. Use 64 lowercase hex digits. |
| `restored_id`, `restored_at` | Identity of the copy actually restored in isolation and the time you verified its contents. Fill both together. Check a database record or read back a known file. |

## 3. Read the report

```bash
bin/solo-vps move
bin/solo-vps move --brief --json
```

Both commands only read local files. By default the CLI checks the kit directly and uses the owner's inventory for other resources. The age limit applies to backups. Image pull and kit creation dates are shown separately.

Use `--brief` for the counts, first problem and next step. The full check still runs. Omit `--brief` to include the details for every resource, in the terminal or with `--json`.

If `[app.blog]` lists `volumes = ["uploads"]` and the entire `[volume.uploads]` section is missing, the report still shows the gap.

```text
volume/uploads           MISSING_COPY
```

- **Exit 2** means stop. Check the first blocker and the remaining rows. `LOCAL_ONLY` needs an external copy. `STALE_COPY` exceeds the age limit. `NO_RESTORE` means no successful restore is recorded. `OTHER_COPY_TESTED` means the tested artifact differs. A fresh copy still needs its own restore evidence.
- **Exit 0** with `REHEARSAL_CANDIDATE` means the declared inputs qualify for planning an isolated end-to-end rehearsal. The [agent report](agents.md) always returns `cutover_ready: false`. Check the application, database record, uploaded file and HTTPS together before considering a separate cutover decision. Leave DNS and the source unchanged.

Resolve missing records at the source when possible. For a volume, inspect the running application's persistent storage settings, identify the path that contains writes, back it up and verify a known file on an isolated target. For a PostgreSQL dump, run a query against the restored database and record the dump hash and test time. [PostgreSQL restore procedure](database-backups.md)

## 4. Check the files you will restore

Have two similarly named dumps or a newer set of uploads? Compare the files you picked with the inventory on the workstation before a rehearsal. For the example above, run this from the Solo VPS checkout.

```bash
bin/solo-vps move --brief \
  --check-copy postgres/db "$HOME/rehearsal/db.dump" \
  --check-copy volume/uploads "$HOME/rehearsal/uploads.tar"
```

Use the resource names from the full report. Select each at most once. Supported files are the Coolify database dump (`coolify_db`), an application dump (`postgres/<alias>`) or an archived volume (`volume/<alias>`, `method = "archive"`). For each selected resource, `copy_id` must be the previously recorded SHA-256 of the exact file, including any compression or encryption. Restic snapshot IDs and manifest fingerprints cannot verify file bytes.

Choose nonempty, private regular files you own, without links. Enclose paths in quotes and keep them out of the inventory and shared transcripts. The CLI reads each selected file once, without unpacking it. The results apply only to this run. A hash match still requires an independent copy, acceptable age and a verified restore.

| Result | Next step |
| --- | --- |
| `COPY_HASH_MISMATCH` | Stop and locate the intended copy. Keep the original evidence until you have verified what changed. |
| `COPY_FILE_UNAVAILABLE` | Check the private path and file permissions. Wait until the transfer finishes. |
| `COPY_SELECTION_INVALID` | Use a supported name from the report once for each selected file. |

Omit `--brief` to see each file check alongside the restore evidence. A resource can fail both checks at once.

## Rehearse a move in order

Run `bin/solo-vps move --plan` on the workstation. The same `--inventory`, `--kit` and repeated `--check-copy` options apply. Use `--json` for ordered `steps`. Keep this report private because it contains resource aliases.

Exit 2 lists repairs only for a readable inventory. At exit 0 isolate a replacement from production, including SSH, mail, callbacks and jobs. Use the indicated source revision, OS version and Coolify. Stage files separately, recover the panel, then restore each shared database and volume once. Check every listed application against its dependencies and a known row, file and HTTPS endpoint. The plan never transfers data or approves DNS changes. Keep the source intact.

## Recover management after a cold move

**Experimental in v2.4.1 on Ubuntu 26.04, Ubuntu 24.04 or Debian 13 on amd64.** Use this only if Coolify Stable 4.7.11 works on the new VPS, `/var/lib/solo-vps` is missing and the old VPS is offline. The wizard installed 4.7.10 before the original Stable update. Keep the same panel domain and administrator. For an empty replacement see [disaster recovery](disaster-recovery.md).

`recover-management` restores management metadata only. It leaves Docker, workloads, networks, secrets, DNS and Tunnel unchanged. Do not rerun setup. Pause deployments and all other writers. Verify independent console access, a recent snapshot and off-host workload backups. Record application and data checks to repeat afterwards.

### 1. Gather evidence

- Authenticate the original backup first. Inspect **every entry**, including hidden files, under the archived `/var/lib/solo-vps/operation-guard`. Expect `setup.json` and `stable.json`. Only `setup.log` and `.reservation.json.lock` may also be present. Stop if anything else appears. Never filter out a conflicting record to make a check pass. The two records alone cannot authenticate the backup.
- Once the inventory matches, transfer **only the original `setup.json` and `stable.json`** over a trusted private connection. Keep them outside the active guard in a separate, root-owned `/root/solo-vps-evidence` directory (`0700`) as root-owned files (`0600`). Leave the log and old lock in the backup. The records contain private host details. Keep them out of chats and repositories.
- Preserve the administrator's original registration under `~/.local/share/solo-vps/state/cli`. Check the current `config/config.yml`, `config/hosts.yml` and Ansible tools under the same data root. Both files must identify the new host and administrator. Check key login at `127.0.0.1:22` and `sudo -n true`. Never restore the old machine identity, installation ID, private host keys or SSH pin as the new host's identity.
- Run `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub` in the provider console. Set Bash variable `FINGERPRINT` to the confirmed fingerprint including `SHA256:`. Set `COMMIT` to the full [release commit](https://github.com/smisla-net/solo-vps/releases/tag/v2.4.1) and `NEW_IP` to the new VPS's locally assigned public IPv4.

### 2. Register the new controller

Compare the old and new SSH fingerprints. If the old controller had a pin, recovery rejects a reused host key. If the old registration has no pin, confirm independently that the replacement has a fresh host key.

Use one Bash session as the administrator on the new VPS. Choose unused paths for both verified checkouts. Stop on any error. Registration writes separate controller state and preserves existing reports. Set `SOLO_VPS_STATE_DIR` again in future sessions.

Set `umask 077` before cloning. Recovery rejects group-writable files and directories, including Git metadata. This setting applies to new files in this session.

```bash
umask 077
export SOLO_VPS_STATE_DIR="$HOME/.local/share/solo-vps/state-recovered"
src="$HOME/solo-vps-controller-2.4.1"
root_src=/root/solo-vps-management-2.4.1
repo=https://github.com/smisla-net/solo-vps.git
git clone --depth 1 --branch v2.4.1 "$repo" "$src"
sudo git clone --depth 1 --branch v2.4.1 "$repo" "$root_src"
test "$(git -C "$src" rev-parse HEAD)" = "$COMMIT" &&
  test "$(sudo git -C "$root_src" rev-parse HEAD)" = "$COMMIT" &&
  "$src/bin/solo-vps" register --source "$src" --tag v2.4.1 --commit "$COMMIT" \
    --host-public-key /etc/ssh/ssh_host_ed25519_key.pub \
    --confirm-host-key "$FINGERPRINT" --connect-host 127.0.0.1 --connect-port 22
```

### 3. Inspect the plan

For direct DNS, the panel domain must resolve exclusively to the replacement IP.

For Cloudflare Tunnel set `CONNECTOR` to the name of the local host-network cloudflared container pinned by digest. Confirm in Cloudflare that the hostname routes through this tunnel to `https://127.0.0.1:443` with the panel domain for TLS. The command checks local HTTPS with SNI and public HTTPS with CF-Ray independently. Both `/api/health` requests must return 200 without redirects and with certificate verification. These checks cannot establish which origin answered through Cloudflare. When `route_confirmation=OPERATOR_REQUIRED`, confirm the route before approving. If Access blocks the check, stop and keep the protection in place.

```bash
tool="$root_src/bin/solo-vps"
args=(--evidence /root/solo-vps-evidence --host "$NEW_IP")
```

For **Cloudflare Tunnel** only, append the tunnel arguments in the same shell:

```bash
read -r -p 'Local cloudflared container name: ' CONNECTOR
args+=(--edge cloudflare-tunnel --connector "$CONNECTOR")
```

For either routing mode, generate the plan:

```bash
sudo "$tool" recover-management "${args[@]}" --plan --json
```

The plan leaves controller and host registration unchanged. It checks the archive, new machine identity and SSH key, controller access, operation conflicts, images, Compose and override, markers, loopback ports, migrations, deployment queue, proxy and Sentinel. Before host registration `status` may report `VERSION_DRIFT`. For `RECOVERY_PLAN` review the versions and edge mode. Save `plan_id` as `PLAN_ID`.

### 4. Apply only the approved plan

```bash
sudo "$tool" recover-management "${args[@]}" --approve-plan "$PLAN_ID"
"$src/bin/solo-vps" status --json
sudo "$tool" update --channel stable --plan --json
```

Expect `RECOVERED` and a distinct `Rollback` identifier. Save it as `ROLLBACK_ID`. An unchanged repeat returns `REGISTERED` with the same registration. Expect `OK`, `channel=stable` and empty `drift` from status. Expect `CURRENT` or `STABLE_PATCH` from Stable. Check the applications again. A Coolify update needs [separate review and approval](operations/updates.md).

**On failure** retain every file. `PLAN_CHANGED` requires a fresh review. For `CONTROLLER_UNAVAILABLE` check the administrator's `status --json`, tool paths and SSH access. Stop for conflicts, active jobs, image changes, incomplete evidence or unknown records. Never edit the JSON or remove the lock.

**Metadata rollback** requires the same registration, unchanged environment and no subsequent job or checkpoint. Use the same checkout and arguments.

```bash
sudo "$tool" recover-management "${args[@]}" --rollback "$ROLLBACK_ID"
```

`ROLLED_BACK` removes only the new `recovered.json`. Directories and the shared lock remain. Both controller registrations remain available for investigation. Do not reconnect to the old host. After an update starts follow the Stable instructions. Metadata rollback cannot restore data or reverse migrations.
