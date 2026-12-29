# What did the last command establish?

A session closed during an update. You already have one status response on a trusted workstation. You can ask an agent to interpret that response without granting access to the machine. The parser does not run SSH, Ansible, APT, Docker or any command in the document. It does not look for credentials.

## Read one status

Use the installed v2.1.1 controller or replace `solo-vps` below with `bin/solo-vps` in the verified source tree. Keep the file private. Supply only a supported status document. Do not send logs, application secrets, request files, signatures or a recovery archive.

```bash
solo-vps diagnose --brief --result - < status.json
```

The input must be one UTF-8 JSON object, at most 65,536 bytes. Separate standard error from standard output when collecting it. The original command may have exited with code 2 and still provided useful evidence. Omitting **`--result -`** selects the existing diagnosis workflow. That workflow may read a registration and connect to a host.

Try this invented example of a successful private rebuild check.

```bash
solo-vps diagnose --brief --result - <<'JSON'
{"schema":"solo-vps.rebuild.v1","operation":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","phase":"PRIVATE_VERIFIED","reason_code":"PRIVATE_VERIFIED","public_handoff":false,"rollback":false,"quarantine":true,"services":2,"source_fencing":"OWNER_ATTESTED","next_action":"REVIEW_EXTERNAL_HANDOFF","request_ok":true,"exit_code":0,"changes":0,"live_probe":true}
JSON
```

```json
{"schema":"solo-vps.receipt.v1","reason_code":"SNAPSHOT_ONLY","request_ok":true,"exit_code":0,"source_request_ok":true,"live_probe":false,"changes":0,"authority":"NONE","executable":false,"requires_owner":true,"source":"REBUILD","phase":"PRIVATE_VERIFIED","next_action":"VERIFY_PRIVATE_DATA","reader":"CONTROLLER_OWNER","read_argv":null,"public_handoff":false}
```

The report says two services passed their private checks. The external route and public traffic remain separate owner decisions. Inspect the private data and the current fence before any handoff.

## Read the two outcomes separately

`request_ok` and the exit code describe interpretation. A recognized response gives `SNAPSHOT_ONLY` and exit 0. `source_request_ok` records whether the earlier command succeeded. The envelope `solo-vps.receipt.v1` has `authority=NONE`. `reader` identifies the operator who can collect a fresh status. `read_argv` stays null because the current account and checkout may not have access.

Only the two permission checks for an already delegated, local operator can name `LOCAL_AGENT`. A request, an interrupted transaction or a need to compare both records belongs to the host administrator. Leave the agent's privileges unchanged.

Use saved responses from these four full-source status commands. A plan or the initial output of an installation, capture or restore is outside this interface. Ask the named reader to collect status separately.

| Saved status | What to check |
| --- | --- |
| [Maintenance](maintenance.md) · `maintenance status --json` | A paired reservation, installed versions and the installer outcome are separate facts. `REVIEW_INSTALLER` remains important after a verified package change with a failed or unknown result. |
| [Delegated update](delegation.md) · `autopilot maintenance status --json` | Compare the grant with the host receipt. Check expiry and the original operation before making another decision. |
| [Application migration](portable.md) · `migrate status --state …` | Check both writers. After release, verify the new writer and preserve its new data. |
| [Private recovery](rebuild.md) · `rebuild status --state … --json` | A partially imported database requires inspection. `PRIVATE_VERIFIED` grants no public handoff. |

`UNVERIFIED` leaves access unknown. Preserve `FORWARD_ONLY` even after losing an archive. A cancelled job with `REVIEW_TEMPORARY_CLAIM` needs an administrator to inspect the fragment before any further write.

The decoder recognizes a limited set of status results in each family. A plan, arbitrary error response, another schema or an incomplete document can give `CHECK_RECEIPT` and exit 2. Obtain the original status through the responsible operator. Do not change or discard a reservation. Even a well-formed response can be outdated or forged. This command cannot verify authorship, health or the most recent attempt.
