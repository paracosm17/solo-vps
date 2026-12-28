# Observe an existing Coolify installation

Keep your ingress, tunnels, certificates, releases and backup schedules under their current owners. Solo VPS v1.1 records a baseline and flags differences in a later export. This experimental workflow grants **no control over traffic or applications**. Never run setup, Mini enrollment or a second management recovery to make an existing pair fit.

Try the offline example from a trusted Linux checkout. It needs no server or credentials.

Use system Python 3.12 or newer with `python3-yaml` installed on Linux.

```bash
bin/solo-vps fleet demo
```

`SIMULATED` identifies a fixture. Read `reason_code`, `gaps`, `live_probe` and `authority`. Stop on exit code 2. Use absolute paths outside Git, Coolify and live state. Create private directories (0700) and ordinary single-link files (0600). For commands with `--approve-plan`, review the plan before supplying its exact `plan_id` in the corresponding shell variable. A hash conveys no permission.

## 1. Protect management records first

The tested profile is **Ubuntu 24.04 amd64**, a recovered v0.5.0 installation with historical `state`, active `state-recovered`, a 4.7.11 recovery receipt and a later Stable receipt (tested at 4.7.13). A canonical guided inventory, matching Sentinel URL, plain Ed25519 public key without comment, verified loopback pin, healthy running image and original root checkout are required. Keep both registrations, the original migration evidence and separate protected copies of credentials and dependencies. Stop on mismatch. Never rewrite the input to pass validation.

1. Generate an age identity on a separate system. Keep the private key there. Set `AGE_RECIPIENT` to its verified public recipient on the host. Install age and use a verified full v1.9.0 checkout.
2. As root, prepare private `/root/material/sources` and `/root/solo-custody`. In `/root/material/toolchain.json` store only `root_commit` (the original root checkout's full Git commit) and `ansible_core` (the exact installed version string). For each distinct root and registered revision use a verified full repository detached at that commit, even when a live clone is shallow. Run `git bundle create "/root/material/sources/$(git rev-parse HEAD).bundle" HEAD` there with umask 077. Total input limit is 48 MiB.
3. Arrange a quiet window with every writer, including older CLIs, deployments, renewals, backups and timers. Check for incomplete operations. `--paused` confirms your assertion for this run. It cannot pause external tools. Run on the application host.

Run privileged commands only from a verified root-owned v1.9.0 checkout. Replace the `--stable` example with the absolute path of the original unchanged root checkout. A placeholder backup endpoint in the wizard profile does not select a provider.

```bash
umask 077
sudo bin/solo-vps custody collect --admin ops --paused \
  --stable /root/solo-vps --material /root/material \
  --recipient "$AGE_RECIPIENT" --archive /root/solo-custody/g1.age
```

Transfer the encrypted file to an independently managed backup and authenticate the returned SHA-256 out of band. Keep the existing schedule and retention. Restore the **exact** snapshot to a separate isolated machine without outbound deliveries. Set `TRUSTED_SHA256` from the trusted record. Use a new destination.

```bash
bin/solo-vps custody restore --archive "$HOME/solo-custody/g1.age" \
  --identity "$HOME/keys/recovery.agekey" --sha256 "$TRUSTED_SHA256" \
  --into "$HOME/solo-custody/g1"
bin/solo-vps custody check --tree "$HOME/solo-custody/g1"
```

`METADATA_RESTORED` confirms the management tree. Verify every bundle in its own empty offline Git repository with `git bundle verify`, fetch `HEAD`, compare the commit, run `git fsck` and check out the pinned tree without executing it. Validate application data and secrets independently. Never import machine identity, pins or old authorizations into a live host. A crash can leave private plaintext metadata under `.incomplete-*`. Quarantine it, check that no writer is active and retry with a fresh name. Keep it out of backup jobs.

## 2. Compare owner reports offline

Here is a disposable example. For an actual report use a **separate empty workspace** and replace the sample command with delivery from trusted owners. Never promote sample rows to real evidence.

```bash
umask 077
WORK=$(mktemp -d "$HOME/observe.XXXXXXXX")
STATE=$WORK/solo-observer
REPORT=$WORK/solo-exports/g1.json
mkdir "$STATE" "$WORK/solo-inputs" "$WORK/solo-exports"
bin/solo-vps fleet sample --into "$WORK/solo-inputs"
bin/solo-vps fleet export --inputs "$WORK/solo-inputs" --out "$REPORT"
bin/solo-vps fleet plan --summary "$REPORT"
```

Use the four files as the schema example for `solo-vps.fleet-input.v1`. Provide `inventory.json`, `routes.json`, `backups.json` and `operations.json` from one independently verified generation, source `REPORTED`. Use the private pair value from `bin/solo-vps reader identity` on the recovered admin account for reader compatibility. Generation is an opaque 64-character lowercase hex token. Times are Unix seconds, at most 900 seconds old, never in the future.

- Supply expected counts and policy from an **independent** route register. Compute `scripts.fleet_evidence.route_summary(expected_rows)["policy"]` from that register. Compare passthrough, guest, one-label wildcard, edge exceptions, panel, webhook and asset rules. Include all seven counts, even zero. Keep credentials and sensitive paths out of input. Use consistent aliases for private names and paths.
- For a one-label wildcard declare `one_label_public` for a public preview or `one_label_tickets` for a gated window. Include the policy for each alias in the independent register. Check ticket expiry and withdrawal separately.
- Each of the eleven backup classes needs matching opaque snapshot, external and isolated identifiers and verified restoration of that specific copy within its 24-hour freshness limit. Missing evidence, quota exhaustion and failures block acceptance. Solo VPS checks consistency. It cannot authenticate the issuer or contact the provider to prove a restore.
- Coordinate writers separately. A local observation never locks another tool. Keep even the reduced report private.

```bash
bin/solo-vps fleet accept --summary "$REPORT" --state "$STATE" --approve-plan "$PLAN_ID"
bin/solo-vps fleet status --summary "$REPORT" --state "$STATE"
```

Acceptance writes a local receipt. Status compares **the supplied snapshot**. The time floor stays at initial acceptance. A newer failing report does not invalidate an earlier one still within 900 seconds. Pin the expected generation and report hash independently. Investigate `BASELINE_DRIFT`, `DRIFT`, `STALE` or `INCOMPLETE` with the reporting owner.

Review individual application images separately. Their versions are outside the baseline.

## 3. Compare live status readers

Only with explicit host access approval, use the original unprivileged admin, a clean full Git checkout under their home (umask 077 before cloning) and the verified v1.9.0 commit in `PIN`. Keep the original active checkout and Ansible environment. Use the real accepted report. **Even plan and status run Ansible over SSH to loopback.** The lab-only `--lab` accepts simulated reports and still uses real SSH.

Use the same admin account for the private report and observer directory. `versions.reader` stays `0.5.0` after selection because it describes the registration. The 900-second limit applies to reports and the 24-hour limit starts at snapshot capture.

```bash
bin/solo-vps reader plan --summary "$REPORT" --state "$STATE" --commit "$PIN"
bin/solo-vps reader select --summary "$REPORT" --state "$STATE" --commit "$PIN" --approve-plan "$READER_PLAN"
bin/solo-vps reader status --summary "$REPORT" --state "$STATE" --commit "$PIN"
```

The selector compares v0.5.0 and the pinned reader against the recovered registration. Four checks must pass. The separate audit remains skipped. Only `reader status` follows the local selection. Scope is `STATUS_ONLY`. Default commands, root updates, SSH pins and registrations stay unchanged. This cannot establish the root version or route health independently.

## 4. Leave a guide on each host

Optional, separately approved host writes. Use `origin` on the application host and `edge` on its ingress. Review the actual local admin and each plan before writing.

```bash
sudo bin/solo-vps fleet guide-plan --admin ops --role origin
sudo bin/solo-vps fleet guide-publish --admin ops --role origin --approve-plan "$GUIDE_PLAN"
sudo bin/solo-vps fleet guide-link-plan --admin ops --role origin
sudo bin/solo-vps fleet guide-link --admin ops --role origin --approve-plan "$LINK_PLAN"
bin/solo-vps inspect --json
```

Agents can read `/etc/solo-vps/AGENTS.md` and `/etc/solo-vps/INFRA.md` without a login shell. Home pointers are optional. Existing custom files are preserved. For `POINTER_MISSING` or partial completion, repeat `guide-link-plan` and review remaining changes. A conflict requires owner review. Other agents may ignore these files. No file grants permission. Plans bind to observed state and can recur when that state returns.

## 5. Reverse local enrollment

Skip the reader steps if no reader was selected. Review each separate removal plan.

```bash
bin/solo-vps reader rollback-plan --state "$STATE"
bin/solo-vps reader rollback --state "$STATE" --approve-plan "$ROLLBACK_PLAN"
bin/solo-vps fleet forget-plan --state "$STATE"
bin/solo-vps fleet forget --state "$STATE" --approve-plan "$FORGET_PLAN"
```

On each enrolled host use `fleet guide-remove-plan` and then `fleet guide-remove` with the same admin and role plus its own `--approve-plan`. Only unchanged managed guides can be removed. Home pointers remain and can dangle. Review them manually. Keep private exports and archives under the original owner's retention policy.

Finish or resume a pending Stable operation with its original checkout. Changing controller code can return `PLAN_CHANGED`. To switch an installed v4 CLI bundle back, run the **new** bootstrap with the verified previous tag and commit. The old bootstrap cannot recognize v4.
