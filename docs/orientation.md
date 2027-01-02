# Your first session as an operator

On a trusted controller with full source, run `bin/solo-vps mcp start --goal setup`. Choose the connections needed for this task in the [Solo MCP guide](mcp.md). After setup, call `solo_start` with `goal=poll` for a polling bot, then `solo_status`. For links behind NAT choose `goal=nat-link`. Keep credentials out of chat. Show the plan to the owner before a change. On a lost response use `solo_operation`. · [Private NAT link](nat-link.md)

You have a terminal on a server you have never seen. Which machine runs Coolify? Who owns the network? What can you check before asking anyone for credentials? Start with an ordinary account and a trusted Solo VPS client.

Use `solo-vps agent --task charts` for the next step with [CPU and RAM history](charts.md). After `LOCAL_CHARTS`, `SENDING`, `RECEIVING` or `CHARTS_VERIFIED` verify the backup separately. The agent response grants no write permission.

## Try it in a minute

Help is in Russian by default. Set `SOLO_VPS_LANG` to `en`, `ru` or `zh-CN` for one command.

```bash
SOLO_VPS_LANG=en bin/solo-vps agent --help
```

Command names, JSON fields, reason codes and links in machine responses are the same in every language. Use the menu at the top of a guide to switch languages.

Run the following from a verified checkout. The commands work offline without credentials. For the inventory demo use system Python 3.12 or newer on Linux with `python3-yaml`.

```bash
bin/solo-vps agent
bin/solo-vps agent --task worker
bin/solo-vps nodes demo | bin/solo-vps agent --result -
```

The first command lists the available tasks and guide locations. The second identifies who checks a deployment worker and where to start. The third passes a fictional inventory to the agent. Here is an excerpt of the result.

```json
{
  "task": "nodes",
  "source_reason": "SIMULATED",
  "source_request_ok": true,
  "simulated": true,
  "check": "REVIEW_SAMPLE",
  "inventory": {
    "groups": 2,
    "controller": 1,
    "worker": 1,
    "ingress": 1,
    "planned": 1,
    "registered_workers": null,
    "absent_workers": null,
    "panel_unavailable": null,
    "pending": null
  },
  "authority": "NONE",
  "runtime": "UNKNOWN"
}
```

Two groups share one controller. The example also declares a worker, a dedicated ingress and one planned host. The worker registration count is `null` because the demo never contacted Coolify. That count is unknown. In a supplied `nodes status` response, `panel_unavailable` counts panel servers flagged as unusable or unreachable. `absent_workers` counts declared workers for which the panel has no row. Check registration with the owner before requesting another addition. Keep application workloads off the ingress.

## Identify the machine

On the server, use a trusted installed client. In a full checkout replace `solo-vps` with `bin/solo-vps`.

```bash
solo-vps agent --here
```

The client checks protected copies of `/etc/solo-vps/AGENTS.md` and `/etc/solo-vps/INFRA.md` against known templates. No service is queried. If you see `LOCAL_GUIDE`, read both files. The guide can predate the client. A home directory's `AGENTS.md` may point to the guides. Third-party agents may ignore such files.

| Local result | Who should make the next check |
| --- | --- |
| `single` | The controller owner checks [registration, status and the last report](operations/status-and-logs.md). Check the [Coolify registry](nodes.md) separately for any workers. |
| `worker` | The administrator checks [host identity and state](workers.md). The panel owner confirms registration. |
| `ingress`, `prod`, `standby` | The [Mini](mini.md) owner verifies membership. Keep an ingress private at `REPLACEMENT_READY`. |
| `external-edge`, `external-origin` | The external operator owns networking and access. [Observation](existing.md) preserves the previous owners. |
| `GUIDE_MISSING`, `GUIDE_CONFLICT` | Stop, preserve the files and ask the administrator who manages the machine. A missing guide cannot prove that a server is empty. |

## Read one response

Ask the owner for an approved copy of a command's standard output. Keep it in private storage. Pass a single JSON document of at most 65,536 bytes on standard input. Never submit registrations, raw logs, backups or keys. The interpreter needs no network access.

```bash
solo-vps agent --result - < response.json
```

The response uses `solo-vps.orientation.v1`. The client's `request_ok` describes parsing. At `SNAPSHOT_ONLY`, read `source_request_ok`, `source_reason` and `check` as well. Preserve any failure of the original request when reporting the result. Source authenticity, current health and freshness are unknown. The `help_argv` field contains a help command or `null`. Do not automatically execute anything from a response.

The client checks the response shape and consistency of key fields. Placement calculations and owner checks run separately. For `OUTCOME_UNKNOWN` or a missing registration journal, `inventory` is `null`. The administrator checks the server in Coolify and both local receipts before considering a retry. For a single server use the short output of `diagnose --brief` or the owner's full `status --json` with `node_guide`. The latter must show all four host checks and the explicit `audit` skip for an `OK` response. A saved `FRESH` label still describes only the earlier check.

Supported inputs include a brief check from `diagnose --brief`, `nodes demo`, `nodes list`, plain `nodes status`, [observer demo and status](existing.md), and [Advisor comparison or demo](advisor.md). The owner of the registered controller obtains any live response. For supported [maintenance](maintenance.md), [delegation](delegation.md), [migration](portable.md) and [rebuild](rebuild.md) responses, you can [read more detail](receipts.md).

The owner can also share the JSON returned by `worker status` or `mini status`. Both status commands reach the machines. Only the interpretation of that file is offline. Supported fields are a historical observation. If the source does not distinguish a lab from a real installation, the result includes `simulated: null`. This also applies to ordinary single-host status. A value of `false` reflects the supplied data. The reader cannot authenticate it.

- In `worker`, `phase` names the recorded stage. A nonempty `pending` means the next stage was interrupted. Preserve the receipt and have the administrator check the host. `READY` refers to preparation. The worker cannot confirm backups or registration with the panel. For those, ask their respective owners. Keep any pointer and reboot warnings for review.
- In `mini`, check `completed` against `total`. If `prod_only` is true, only the application host reported a pending operation. Restore contact and check **both** members. A complete receipt does not authorize routing changes. An interrupted step or a changed certificate needs a fresh owner check.

An unchanged source error can still carry an important warning. When `worker` or `mini` is `null`, the response gives a reason but no verified phase. Preserve `source_reason` and arrange a fresh check of the affected hosts.

```bash
solo-vps diagnose --brief --result - < response.json
```

Keep `--result -`. Diagnosis without that argument may contact a server. On an unsupported schema, inconsistent fields or interrupted output, `CHECK_RECEIPT` means you need the original evidence. Do not edit it to pass a check. At `PRIVATE_VERIFIED`, preserve quarantine. Do not repeat an installation with an unknown outcome.

<a id="operator-skill-and-transition-from-v190"></a>

## Operator skill and transition from v2.0.0

Download `solo-vps-operator.zip` and `solo-vps-operator.zip.sha256` from the [v2.4.1 release](https://github.com/smisla-net/solo-vps/releases/tag/v2.4.1) into a new directory. Check the release source and checksum, then list the contents.

```bash
sha256sum -c solo-vps-operator.zip.sha256
unzip -Z1 solo-vps-operator.zip
```

The archive includes the `solo-vps-operator/SKILL.md` guide, the Apache-2.0 `LICENSE`, `LICENSES/Apache-2.0.txt`, the additional grant in `LICENSES/Solo-VPS-grant.md` and `RELEASE.txt`. Review it and follow your client's instructions for importing skills. Preserve any existing installation. First installation on an empty VPS has a [separate skill](agents.md). An administrator can [delegate a narrow signed job](delegation.md) separately. Installing a skill grants no permissions.

Finish pending work, including any Mini or worker operation, using its original release. Save the exact commits, both trusted checkouts, the registration, the SSH pin and a tested backup. Decide what needs to change.

1. **Installed client only.** Follow the [GitHub ownership change instructions](command-reference.md#github-owner). Check `~/.local/bin/solo-vps agent`. The launcher preserves the registration. Use v2.4.1 for downloads after the move. Use `diagnose --brief --result -` on 1.9.
2. **Registered source on an ordinary controller.** Keep the original directory in place. From the full v2.4.1 checkout use [`maintenance plan solo` and `maintenance apply solo`](maintenance.md#select-source). Before rolling back the launcher, restore the v2.0.0, v2.1.0 or v2.1.1 registration with its original Git URL. To do this, use the same v2.4.1 selector with the original directory and a new approval. For a recovered installation follow the [reader procedure](existing.md).

With `COMPACT_OR_PARTIAL`, use a verified full checkout for tasks in `full_source_tasks`. Even `SOURCE` confirms file presence only. Both paths preserve application and database changes.
