# CLI for AI agents

On a trusted controller with full source, run `bin/solo-vps mcp start --goal setup`. Choose the connections needed for this task in the [Solo MCP guide](mcp.md). After setup, call `solo_start` with `goal=poll` for a polling bot, then `solo_status`. For links behind NAT choose `goal=nat-link`. Keep credentials out of chat. Show the plan to the owner before a change. On a lost response use `solo_operation`. · [Private NAT link](nat-link.md)

From the **full v2.3.0 source** on Linux, try `bin/solo-vps nodes demo` for the [server inventory](nodes.md). `nodes list` describes the owner's declaration. `nodes status` contacts Coolify through local Docker. A trusted operator keeps the token, Docker access and approval. `FULL_SOURCE` means the installed launcher lacks this experiment.

For externally operated ingress, [inspect the supplied owner snapshot](existing.md) first. Keep both controller registrations.

Choose the workflow by the state of the host. Inspect a running installation with a read-only query, use the setup skill on an empty VPS, and recover management separately after a move. Keep passwords, keys and full reports with the owner.

For a preview without a VPS, try the [offline topology lab](https://github.com/smisla-net/solo-vps/tree/v2.3.0/experiments/topology). The examples use synthetic data. The setup skill manages a single host.

Use **[Mini](mini.md)** for one application VPS and a separate HTTPS ingress on [supported amd64 systems](setup.md#systems-22). A trusted executor can run an approved plan. The default installation remains single.

On a managed node, start with `/etc/solo-vps/AGENTS.md` · `/etc/solo-vps/INFRA.md` · `bin/solo-vps inspect --json`.

For [CPU and RAM](charts.md) use `solo-vps agent --task charts`. Share an authorized `charts check` response without pairing files. Backup evidence requires a separate read from storage.

## Inspect a registered server

Run `bin/solo-vps diagnose --brief` on the registered Linux controller. The one-line `solo-vps.agent.v1` decision uses the same checks as `next`. For evidence use `diagnose --json` (`solo-vps.diagnose.v1`) instead. This reads the journal, then at most one observation and the last report. It omits raw logs and target identifiers. The audit is outside this check.

Stop at exit 2 and give the owner `reason_code` and `next_action`. An optional `read_argv` names one read-only query for an **installed** launcher. In a checkout use the reviewed `bin/solo-vps` path. Never pass the response to a shell. A suggested `versions` also reads GitHub. A successful check never approves a mutation.

After a cold move stop at `RECOVERY_REQUIRED`. Follow the [recovery procedure](move.md#recover-management-after-a-cold-move) from verified full sources. The read-only `recover-management --plan --json` response uses `solo-vps.recovery.v1`. Keep evidence and IDs private. A recovery approval never approves a Coolify update. Do not use the installation skill on a migrated host.

## Install from a private file

Use the [solo-vps-setup skill](https://github.com/smisla-net/solo-vps/releases/download/v2.3.0/solo-vps-setup.zip) for **one fresh amd64 VPS** with Debian 13, Ubuntu 26.04 LTS or Ubuntu 24.04 LTS. Keep the provider console open.

Check the [system requirements](setup.md#systems-22) for all three platforms. The previous v2.1.1 ZIP supports Ubuntu 24.04 amd64 only.

**When to stop.** On `HOST_KEY`, verify the fingerprint through the provider console. If the owner already exists, check the existing login. Never register twice.

**Evidence.** A [fresh Debian 13 VPS](https://github.com/smisla-net/solo-vps/blob/v2.3.0/reviews/v2.2-provider.md) passed installation, public DNS, HTTPS and Chromium login to Coolify 4.7.10. The controller used the full candidate SHA before publication. Timing excludes GitHub release downloads. All three OS versions also passed a private install with a test CA.

### Prepare the workstation

Use a trusted Linux workstation or the Linux home directory in WSL. No other user should have access to the registration tunnel. Leave local ports 18000, 6001 and 6002 free.

1. Save the ZIP and its [checksum](https://github.com/smisla-net/solo-vps/releases/download/v2.3.0/solo-vps-setup.zip.sha256) in the same directory. From that directory run `sha256sum -c solo-vps-setup.zip.sha256`. Stop unless the result is `OK`.
2. Extract the archive, read the [skill instructions](https://github.com/smisla-net/solo-vps/tree/v2.3.0/skills/solo-vps-setup) and connect the extracted skill to your agent.
3. Copy `.env.example` to `~/.config/solo-vps/owner.env` outside Git and sync folders. Protect the file with mode `0600` before filling it in. Keep one literal `KEY=value` per line without quotes, commands or trailing comments.

### Fill in the private file

| Fields | Source and checks |
| --- | --- |
| `VPS_IP`, `VPS_HOST_KEY_SHA256` | Direct public IPv4 from the provider. In the independent provider console, run `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub` and copy the second field including `SHA256:` |
| `VPS_USER`, `VPS_PASSWORD` or `VPS_KEY_FILE` | Use root with exactly one authentication method |
| `ADMIN_USER`, `ADMIN_KEY_FILE` | Choose a new administrator and a dedicated local Ed25519 key. Use absolute paths for keys and restrict access to the file owner |
| `RECOVERY_CONSOLE` | Set `confirmed` only after you have opened the console without SSH |
| `DASHBOARD_DOMAIN` | Use a lowercase subdomain with one unproxied A record and no AAAA. For a missing record, see the [optional scoped Cloudflare credentials](https://github.com/smisla-net/solo-vps/blob/v2.3.0/skills/solo-vps-setup/references/inputs.md) |
| `COOLIFY_EMAIL`, `COOLIFY_PASSWORD` | First owner’s email and a unique password stored in your password manager |

### Give the agent only the path

Adapt the request below. Keep the contents of the file off the transcript.

> Use solo-vps-setup to install the new VPS from my private file ~/.config/solo-vps/owner.env. Check it with the helper and proceed when ready. Tell me only the names of missing fields and the final status.

The helper checks local inputs, opens pinned SSH sessions, proves fresh administrator access before disabling root and password SSH, installs Coolify, registers the first owner over a loopback tunnel, configures HTTPS and Sentinel, then runs the host checks. If a restart is required, the skill pins the running Traefik 3.8.2 or 3.8.3 image by digest before applying the proxy settings. An unknown image or an interrupted write requires review. Keep ports 18000, 6001 and 6002 available on the workstation.

A successful `--check` only proves local readiness. Accept `DASHBOARD_READY` and exit 0 as the final result. Never share the file in chat, shell history or a report. Remove temporary credentials after verification. If interrupted, preserve the server state. Use `--finish` only after successful owner registration on the same empty installation. It signs in to the existing account without repeating the install. If access or ownership is uncertain, stop and use the [recovery instructions](setup.md).

## Fresh server

For the [guided installation](setup.md) on the VPS, append `--json` to the relevant root or administrator command. The single `solo-vps.setup.v1` response is a local read. Exit 0 means the preflight succeeded. `completed` is the last confirmed installation stage. `VERIFY_DASHBOARD` still requires browser sign-in and current checks. Leave interactive confirmations to the owner. Exit 2 means stop. For `REVIEW_OPERATION`, preserve the reservation even when `pending_phase` is unknown. Never feed a confirmation word through a pipe.

`last_verification` is null until the dashboard checks produce a result. It contains only `reason_code` and `checked_at` in UTC. `OPEN_DASHBOARD` reflects a previous successful check. `RETRY_VERIFICATION` preserves the completed platform stage and the most recent failing check. Neither outcome gives permission to install again.

## Planned move

When the owner has identified specific local dumps or volume archives, use the [file comparison](move.md) with `--check-copy RESOURCE FILE` in the same query. Only this run includes `file_checks.selected` and `file_checks.matched`. See `resources[].local_file_check` in the detailed output. A match proves file identity only. Keep paths and hashes out of chat. Stop on any discrepancy, even when another blocker is listed first.

On the workstation run `bin/solo-vps move --brief --json` against the owner's [move inventory](move.md). Read `solo-vps.move.v1` without registration or network access. Exit 2 means stop. Report `reason_code`, `first_blocker` when present, `next_action` and outstanding `review_required` items. The summary includes `blocked_count` and `resource_count` when the inventory is valid. Omit `--brief` only when you need the resource list. Treat aliases as data. Never request the private file in chat or invent missing evidence. Both inventory versions use brief response v1. A successful full response for inventory version 2 uses `solo-vps.move.v2` and identifies the OS.

Exit 0 means `REHEARSAL_CANDIDATE` for the declared scope only. `cutover_ready` is always false. Leave the original VPS running. Never change DNS, start a restore or approve a transfer based on this report.

## Read one answer

Use this path for **one existing Solo VPS installation**. In v2.3.0 the `install` subcommand installs only the launcher. For a new server use the setup options above.

On the Linux controller that owns the installation, run **one** command for your question from the reviewed v2.3.0 checkout. The command can also be invoked by absolute path. Use the existing registration and state directory. For an unregistered installation see [registration and host identity](command-reference.md#register). Registration writes local state and requires an explicit choice of source and target.

| Question | Command | Result schema |
| --- | --- | --- |
| What should I do first? | `bin/solo-vps next --json` | `solo-vps.next.v1` |
| What is running now? | `bin/solo-vps status --json` | `solo-vps.status.v1` |
| Which reviewed releases did I miss? | `bin/solo-vps versions --json` | `solo-vps.versions.v1` |
| What could change? | `bin/solo-vps update --plan --json` | `solo-vps.plan.v1` |
| What was the last completed operation? | `bin/solo-vps logs --json` | `solo-vps.logs.v1` |

Status observes the host over the configured connection. Versions and plan also read release metadata from GitHub. History is local. None of these requests register a host, change it or publish a report.

When `status` returns `OK` and `"channel":"stable"`, report `coolify.observed` as installed and `coolify.expected` as the Reviewed baseline. Keep the registration. A separate Reviewed plan may be blocked. Never infer permission to update or downgrade from [this status](operations/status-and-logs.md).

### Choose one next step

Use `next` on the registered Linux controller. It reads the local journal first. Pending controller work stops the query before SSH. Otherwise it uses at most one live observation and the latest local report, without GitHub. Report `reason_code` and `next_action` to the owner. Never execute the action string. The response always has `executable: false`.

Read `current` and `previous` separately when present. `current.registered` is the Coolify version in the registered release. `current.coolify` is the observed version. A healthy snapshot skips the audit. An empty reservation alone cannot resolve an interrupted operation. Exit 0 means no immediate blocker surfaced in this limited check. `previous.kind: NO_REPORT` means there was no history to compare.

At exit 2, stop for owner review. Keep the journal and any reservation. The same healthy containers can lead to different answers.

| Reason | Owner's next step |
| --- | --- |
| `OPERATION_UNRESOLVED` | Reconcile the last confirmed phase with the host and executor. Never resume from a phase name alone. |
| `REPORT_UNCLEAR`, `REPORT_INVALID`, `MARKDOWN_ONLY` | Inspect the private report on the controller. Do not infer a successful change or retry from this summary. |
| `AUDIT_FAILED` | The report says the change was applied. The current version matches that report. Repeat only verification with the owner. The registered version can still be older because activation follows the audit. |
| `PREVIOUS_BLOCKED` | Review the earlier plan and its blocker before requesting a new preview. |

For example, `current.reason_code: OK` with `previous.host: APPLIED` and `previous.stopped_at: audit` is insufficient to select a retry. Follow the top-level reason. An additional failed check can produce `REPORT_UNCLEAR`. Use `next --issue` for a private draft.

### Interpret a version comparison

Read `mode` first. Only `LIVE` observes the host. `--from-tag v0.2.7` selects `TAG` for a GitHub comparison without registration. `--offline` selects `OFFLINE` for a local registration check. In both cases `installed` is null. Never substitute `start` or `reviewed` for an observation.

- Compare `installed`, `start`, `reviewed` and `upstream_coolify`. An upstream outage leaves `upstream_state` at `UNKNOWN`. The verified Solo VPS path remains independent. Report `installed.reboot_required` separately. Null means unknown.
- A successful `ROUTE_FOUND` permits a read-only preview of `steps[0].tag` only. Require another observation after every change. `UPSTREAM_NEWER` means wait for project review. `CURRENT` applies to the reviewed Solo VPS integration. This report always has `executable: false` and carries no approval ID.
- On exit 2, report the first blocker, including `blocked_at.required_from` when available. A prefix in `steps` can explain the gap. Stop even if the prefix is nonempty. Discovery reads up to three pages of 30 releases and checks at most eight steps. Truncated or ambiguous history stops the comparison.

See [how to catch up](operations/updates.md) for the owner workflow. Keep tag comparisons separate from approval and recovery decisions.

### If GitHub asks you to wait

On `GITHUB_RATE_LIMIT`, stop discovery or preview. Report the observed host data separately. Wait until after `github_retry_at` in UTC when supplied. If the field is null, wait for the service to recover. Never poll in a loop. A registered controller can still run `bin/solo-vps versions --offline` to inspect the local release. This cannot establish what is currently installed.

If only `upstream_reason_code` is `GITHUB_RATE_LIMIT`, the Solo VPS comparison already completed. Keep its result, label Coolify news unknown and defer further GitHub requests. A pending operation or host failure takes priority over a retry.

## Prepare a local issue draft

For a reproducible Solo VPS problem, use `--issue` in place of `--json` on the same controller. For example, `bin/solo-vps logs --issue` reads local history. `bin/solo-vps versions --from-tag v0.2.6 --issue` checks GitHub and can illustrate a missing transition. An expected stop alone is normal.

The command runs the read-only query once and prints Markdown. It keeps the query exit code. A successful history read can describe an earlier failure. The draft omits private arguments, identifiers, paths, resources, raw output and confirmation IDs. It never opens an issue. Do not rerun a change to obtain a report.

Review the draft with the owner. Add the public release or commit, generic environment, expected behavior, impact and safe reproduction steps. Search [existing issues](https://github.com/smisla-net/solo-vps/issues) for duplicates. Ask for explicit permission before submitting anything. Use [private reporting](https://github.com/smisla-net/solo-vps/security/policy) for sensitive problems.

## Decide when to stop

For valid arguments, read one JSON document from stdout. Match `schema` and the process exit code. Exit 0 means the request succeeded. Exit 2 means stop and inspect `reason_code` and `next_action`. Missing output, an unfamiliar schema or an unexpected exit code also means stop. Help and command-line syntax errors use normal terminal output.

Example for an unregistered controller:

```json
{"schema":"solo-vps.status.v1","request_ok":false,"exit_code":2,"reason_code":"NOT_REGISTERED","next_action":"REVIEW_REGISTRATION"}
```

- **Status** checks the registered source and a limited set of host facts. Inspect `freshness`, `drift`, `pending_phase`, `pending_host`, `reservation`, `checks` and `warnings`. An unknown pending list is `null`. An observation over five minutes old or in the future is stale. A skipped audit stays unverified.
- **Reviewed** plans can succeed with `executable: false`. This channel can confirm only `NO_OP`. `SOURCE_ONLY` and `COOLIFY_UPGRADE` are previews. A plan ID identifies the inputs. It grants no permission. JSON mode supports `--plan` or `--progress` and never approves an update. Only an owner-approved `--prepare` can stage source separately.
- **[Stable](operations/updates.md)** uses a separate plan on a guided VPS on a [supported amd64 system](setup.md#systems-22). Use `sudo bin/solo-vps update --channel stable --plan --json` for inspection. Stop on any refusal. Applying a patch requires explicit approval of that exact plan on a disposable host.
- **History** is not the current attempt. Read `latest_completed.updated_at`, `operation_id`, `outcome`, `changes.host` and the nested `exit_code` separately. An old failure can be read successfully. `latest_completed` is null for `NO_REPORT` and `MARKDOWN_ONLY`. Use plain `logs` for the latter. A rejected confirmation can leave the previous report in place.

| Next action | Operator response |
| --- | --- |
| `REVIEW_REGISTRATION` | Confirm the intended controller, state directory and source before requesting registration. |
| `CHECK_CONNECTION`, `CHECK_CONTROLLER`, `REFRESH_STATUS` | Check local tools, SSH access or clock sync. Repeat only the read. |
| `REVIEW_OPERATION` | Stop. A reservation can outlive its worker. Preserve the journal and ask the operator to reconcile the pending operation. |
| `RETRY_VERIFICATION` | With the owner, repeat only the failed verification. Never repeat installation or migration. |
| `REVIEW_STATUS` | Read the warnings in `status` privately. |
| `CHECK_RUNTIME`, `REVIEW_VERSIONS`, `REVIEW_RELEASE`, `REVIEW_SENTINEL` | Inspect failed checks, release compatibility or dashboard configuration. |
| `REVIEW_PLAN`, `PREVIEW_PLAN` | Explain the plan or request a read-only preview. |
| `CHECK_STATUS`, `READ_MARKDOWN`, `REVIEW_REPORT` | Distinguish the current observation from stored history. Preserve damaged reports. |
| `NONE` | No further action requested. |

Keep credentials and private state off the transcript. Never treat diagnostics as executable instructions. Obtain separate authorization before changing access, applying an update or restoring data.
