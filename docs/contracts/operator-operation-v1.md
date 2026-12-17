# Operator operation result contract v1

**Status: Accepted on 2026-11-27 under ADR-0009.** This contract defines the controller result and operator report. Implementation evidence is recorded separately for each delivered command.

## Result envelope

Each completed, blocked, failed, or interrupted operation returns a versioned object with these fields:

| Field | Meaning |
| --- | --- |
| `schema_version` | Integer schema version. An unknown newer version is read-only and must not be rewritten. |
| `operation_id` | Opaque identifier generated locally for correlation. |
| `created_at`, `updated_at` | UTC timestamps in RFC 3339 whole-second format. `created_at` is immutable. |
| `outcome` | `SUCCESS`, `NO_OP`, `BLOCKED`, `FAILED`, or `RESUME_REQUIRED`. |
| `exit_code` | Stable process status. `SUCCESS` and `NO_OP` use 0, `FAILED` uses 1, `BLOCKED` uses 2, and `RESUME_REQUIRED` uses 3. |
| `phase.active` | Current phase while the operation executor holds the operation reservation. Null after that executor stops. |
| `phase.last_completed` | Most recent phase that returned successfully. |
| `phase.stopped_at` | Phase where the operation was blocked, failed, or interrupted. Null while running and after normal completion. |
| `execution_state` | `RUNNING`, `STOPPED`, or `UNKNOWN` after checking the executor on the target. |
| `source` | Active and requested full 40-character lowercase Git commit IDs, nullable only when they cannot be established. `previous_commit` is included when this operation activated a new source revision. |
| `runtime` | Expected and observed Coolify versions, observation status, and UTC observation time. |
| `changes.source` | `NOT_STARTED`, `STAGED`, `ACTIVATED`, or `UNCHANGED`. Staging a checkout does not make it active. |
| `changes.host` | Whether managed host configuration or Coolify runtime changed: `NOT_STARTED`, `NONE`, `APPLIED`, or `UNKNOWN`. Guard bookkeeping is private coordination metadata, not a host configuration/runtime change. |
| `checks` | Named checks in `passed`, `failed`, and `skipped` arrays. A zero process exit must not hide warnings reported by an audit. |
| `next_action` | One stable action: `NONE`, `REVIEW_PLAN`, `RETRY_VERIFICATION`, `RECONCILE_AND_RESUME`, or `WAIT_FOR_EXECUTOR`. |
| `warnings` | Sanitized, actionable messages without raw command output. |

The exit code describes the operation result. `changes.host` and `runtime.observation` describe what happened on the host. These dimensions remain independent. For example, a failed audit after a completed Coolify transition is `FAILED` with `changes.host: APPLIED`, so a retry repeats verification rather than the migration.

`source.active_commit` is the currently selected source revision. `source.target_commit` is the revision selected for this operation. A requested target is not evidence that it is active. When `changes.source` is `STAGED`, `active_commit` stays at the old revision. After `ACTIVATED`, `active_commit` equals `target_commit`. `runtime.expected_coolify` comes from the reviewed release contract. `runtime.observed_coolify` comes from the target host and is null when unknown. `runtime.observed_at` is null unless the observation is `OBSERVED`. Local source state never substitutes for host observation.

Full commit IDs are mandatory. Abbreviated hashes, branch names, and tags cannot identify an executable revision in operation state. The target commit is resolved from the selected published stable release before the new code is executed.

## Public CLI commands

**Current availability.** The development CLI supports `register`, `next`, `status`, `logs`, `versions`, and `update --plan`. Interactive `update` and `update --approve-plan` can confirm a `NO_OP` and write its report. Source activation, platform changes, and `update --resume` are planned. Installation from a published release requires a stable tag containing the CLI. The published v0.2.9 can be registered as the active source. The read-only `--json` queries use [separate versioned responses](../agents.md). Only a structured history entry embeds an operation result v1.

| Command | Contract |
| --- | --- |
| `solo-vps next` | Read-only. Produces `solo-vps.next.v1` with one advisory action. A pending controller journal stops observation. The separate current snapshot and historical summary never replace operation records or authorize execution. |
| `solo-vps status` | Read-only. Reads installation/source identity and performs a bounded live observation of the target. Prints `UNKNOWN` on an unavailable observation. Shows `observed_at`; an observation older than five minutes is labelled `STALE` and cannot satisfy an update precondition. Does not register state or mutate the host. |
| `solo-vps logs` | Read-only. Prints the latest completed Solo VPS operation report, or states that no report exists. Application logs remain in Coolify. |
| `solo-vps update --plan` | Read-only. Shows source commit, expected platform transition, current observation and a plan ID. Does not write operation state or mutate the host. |
| `solo-vps update` | Interactive. Shows the same plan and requests confirmation bound to its plan ID and starting state before mutation. |
| `solo-vps update --approve-plan <PLAN-ID>` | Non-interactive equivalent of the interactive confirmation. Rejects a missing, malformed, or changed plan. The plan ID is the lowercase hexadecimal SHA-256 digest of a canonical UTF-8 JSON object containing the installation identity, active and target source commits, release-manifest fingerprint, expected transition, and all state-affecting read-only starting observations and preconditions. Object keys are sorted and JSON has no insignificant whitespace. Observation timestamps, command timestamps, output text, and plan IDs are excluded from the input. |
| `solo-vps update --resume` | Reconciles the single pending operation recorded for this installation, then continues that exact target operation. It never starts a different update. |

Verify the official repository, stable release tag and full commit before invoking the installer. The installer verifies the release identity and checks the raw Git commit and tree objects before installing the launcher. Executable paths come from the verified release. A plan contains no stored state: `--plan` calculates its ID from current inputs and writes nothing. Timestamps are excluded from the canonical ID input. Before `update` or `--approve-plan` executes, the CLI re-observes the target and recomputes the ID. It proceeds only if the supplied or interactively confirmed ID matches that fresh plan. If inputs changed, it rejects the confirmation and shows the new plan ID. The same unchanged inputs produce the same ID because timestamps and presentation fields are excluded. An unknown starting observation cannot authorize a plan for mutation. For the planned mutating update, the CLI must repeat the relevant precondition checks after acquiring the target reservation and before the first host mutation.

These rules make timestamps excluded from plan identity and ensure an unchanged plan is reproducible without a persisted plan file or a time-based expiry.

## Operation phases

Phase values are fixed and ordered: `registration`, `plan`, `source_preparation`, `controller_reservation`, `target_reservation`, `preflight`, `checkpoint`, `coolify_upgrade`, `host_verification`, `audit`, `source_activation`, `report_publication`, and `complete`. The private journal sets `phase.active` before beginning a phase and updates `phase.last_completed` only after that phase succeeds. When execution stops, it clears `phase.active` only after confirming the executor has stopped, then records the interrupted or failed stage in `phase.stopped_at`. `execution_state` is `UNKNOWN` when executor liveness cannot be established. Resume first reconciles the operation record, reservation and target marker. It never treats the stale active phase as completed. A failed audit, for example, has `phase.active: null`, `phase.last_completed: host_verification`, and `phase.stopped_at: audit`. Phase names are schema values, not free-form log text.

`created_at` is set when the operation record is first written. `updated_at` changes on each successful atomic record replacement. A status observation records `runtime.observed_at` when Ansible facts were gathered. For persisted operation reports, an observation more than five minutes old is historical and must not be presented as current. A fresh invocation of `status` attempts a new target observation.

## Stable result meanings

| Outcome | Meaning | Next step |
| --- | --- | --- |
| `SUCCESS` | Requested source and required platform checks completed. | None. |
| `NO_OP` | Requested source is already active and the target runtime matches the reviewed state. | None. |
| `BLOCKED` | A prerequisite or reviewed transition is absent. Host mutation did not start. | Review the plan or resolve the named prerequisite. |
| `FAILED` | A required step failed. `changes.host` records whether a host change already happened. Source activation may still be pending. | Retry the failed check or follow the recorded recovery step. |
| `RESUME_REQUIRED` | The process stopped while the host state is incomplete or uncertain. | Reconcile operation record and host, then resume the exact operation. |

`changes.host: NOT_STARTED` means no managed configuration or runtime mutation began. The target guard may already have created coordination metadata. Do not infer that the managed host is unchanged from a failed SSH call, timeout, or missing observation. Represent both `runtime.observation` and `changes.host` as `UNKNOWN` when mutation status cannot be established, then require reconciliation before mutation.

## Privacy and persistence

The private recovery journal and the bounded public result projection are different records. The private journal stores installation identity, the one `pending_operation_id`, target reservation identity, exact source/environment identities, release-manifest fingerprint, checkpoint references and target transaction identity needed to reconcile and resume. Paths are derived from opaque references under explicitly trusted controller or target state roots, not accepted from reports or remote output. The journal is private controller state, not command output or a report. The public structured result and Markdown report are projected from an explicit allowlist and omit installation identity, inventory references, target guard owner and reservation data, resolved hostnames/IPs, private checkpoint references, owner URLs, raw stdout/stderr, environment values, credentials, tokens, and application secrets. No journal, public result, temporary file, exception text, terminal output, or report may contain raw secret values. Secret references may identify the existing secret store but must not embed its values.

Store both records in the per-installation controller directory established by ADR-0004. Directories are owned by the installing operator and mode `0700`; files are mode `0600`. Reject symlinked state paths. Write updates atomically with file and parent-directory `fsync`, preserve the prior readable record if replacement fails, and do not rewrite a record whose schema version is newer than the reader supports. Show an unsupported newer record as read-only metadata and refuse any action that would interpret or update it. The private recovery journal is limited to 1 MiB. The public result and each Markdown report are each limited to 256 KiB.

Keep at most the 20 newest completed reports and delete completed reports older than 90 days, whichever limit is reached first. Never apply this retention to the pending operation record or active source/environment. Retention deletes only files created by this CLI.

The Markdown report is a presentation of the structured record. It is not an independent source of state. A report may state that application deployment or restore was not tested. It must not imply those checks from a successful platform audit.

## Canonical scenarios

These examples are review fixtures. They define five important combinations of outcome, host mutation, observation, and operator action.

```json examples
[
  {
    "id": "success",
    "result": {
      "schema_version": 1,
      "operation_id": "example-success",
      "outcome": "SUCCESS",
      "exit_code": 0,
      "phase": {
        "active": null,
        "last_completed": "complete",
        "stopped_at": null
      },
      "source": {
        "active_commit": "89abcdef0123456789abcdef0123456789abcdef",
        "target_commit": "89abcdef0123456789abcdef0123456789abcdef",
        "previous_commit": "0123456789abcdef0123456789abcdef01234567"
      },
      "runtime": {
        "expected_coolify": "4.7.8",
        "observed_coolify": "4.7.8",
        "observation": "OBSERVED",
        "observed_at": "2026-11-27T12:04:30Z"
      },
      "changes": {
        "source": "ACTIVATED",
        "host": "APPLIED"
      },
      "checks": {
        "passed": [
          "coolify",
          "host",
          "audit"
        ],
        "failed": [],
        "skipped": []
      },
      "next_action": "NONE",
      "warnings": [],
      "created_at": "2026-11-27T12:00:00Z",
      "updated_at": "2026-11-27T12:05:00Z",
      "execution_state": "STOPPED"
    }
  },
  {
    "id": "no-op",
    "result": {
      "schema_version": 1,
      "operation_id": "example-no-op",
      "outcome": "NO_OP",
      "exit_code": 0,
      "phase": {
        "active": null,
        "last_completed": "complete",
        "stopped_at": null
      },
      "source": {
        "active_commit": "0123456789abcdef0123456789abcdef01234567",
        "target_commit": "0123456789abcdef0123456789abcdef01234567"
      },
      "runtime": {
        "expected_coolify": "4.7.8",
        "observed_coolify": "4.7.8",
        "observation": "OBSERVED",
        "observed_at": "2026-11-27T12:04:30Z"
      },
      "changes": {
        "source": "UNCHANGED",
        "host": "NONE"
      },
      "checks": {
        "passed": [
          "coolify",
          "host",
          "audit"
        ],
        "failed": [],
        "skipped": []
      },
      "next_action": "NONE",
      "warnings": [],
      "created_at": "2026-11-27T12:00:00Z",
      "updated_at": "2026-11-27T12:05:00Z",
      "execution_state": "STOPPED"
    }
  },
  {
    "id": "blocked",
    "result": {
      "schema_version": 1,
      "operation_id": "example-blocked",
      "outcome": "BLOCKED",
      "exit_code": 2,
      "phase": {
        "active": null,
        "last_completed": "plan",
        "stopped_at": "preflight"
      },
      "source": {
        "active_commit": "0123456789abcdef0123456789abcdef01234567",
        "target_commit": "89abcdef0123456789abcdef0123456789abcdef"
      },
      "runtime": {
        "expected_coolify": "4.7.8",
        "observed_coolify": "4.6.0",
        "observation": "OBSERVED",
        "observed_at": "2026-11-27T12:04:30Z"
      },
      "changes": {
        "source": "NOT_STARTED",
        "host": "NOT_STARTED"
      },
      "checks": {
        "passed": [],
        "failed": [
          "reviewed_transition"
        ],
        "skipped": [
          "coolify",
          "host",
          "audit"
        ]
      },
      "next_action": "REVIEW_PLAN",
      "warnings": [
        "No reviewed direct transition is available."
      ],
      "created_at": "2026-11-27T12:00:00Z",
      "updated_at": "2026-11-27T12:05:00Z",
      "execution_state": "STOPPED"
    }
  },
  {
    "id": "failed-after-change",
    "result": {
      "schema_version": 1,
      "operation_id": "example-failed-audit",
      "outcome": "FAILED",
      "exit_code": 1,
      "phase": {
        "active": null,
        "last_completed": "host_verification",
        "stopped_at": "audit"
      },
      "source": {
        "active_commit": "0123456789abcdef0123456789abcdef01234567",
        "target_commit": "89abcdef0123456789abcdef0123456789abcdef"
      },
      "runtime": {
        "expected_coolify": "4.7.8",
        "observed_coolify": "4.7.8",
        "observation": "OBSERVED",
        "observed_at": "2026-11-27T12:04:30Z"
      },
      "changes": {
        "source": "STAGED",
        "host": "APPLIED"
      },
      "checks": {
        "passed": [
          "coolify",
          "host"
        ],
        "failed": [
          "audit"
        ],
        "skipped": []
      },
      "next_action": "RETRY_VERIFICATION",
      "warnings": [
        "Coolify reached the expected version. Host audit failed and can be retried."
      ],
      "created_at": "2026-11-27T12:00:00Z",
      "updated_at": "2026-11-27T12:05:00Z",
      "execution_state": "STOPPED"
    }
  },
  {
    "id": "resume-required",
    "result": {
      "schema_version": 1,
      "operation_id": "example-interrupted",
      "outcome": "RESUME_REQUIRED",
      "exit_code": 3,
      "phase": {
        "active": null,
        "last_completed": "checkpoint",
        "stopped_at": "coolify_upgrade"
      },
      "source": {
        "active_commit": "0123456789abcdef0123456789abcdef01234567",
        "target_commit": "89abcdef0123456789abcdef0123456789abcdef"
      },
      "runtime": {
        "expected_coolify": "4.7.8",
        "observed_coolify": null,
        "observation": "UNKNOWN",
        "observed_at": null
      },
      "changes": {
        "source": "STAGED",
        "host": "UNKNOWN"
      },
      "checks": {
        "passed": [],
        "failed": [],
        "skipped": [
          "coolify",
          "host",
          "audit"
        ]
      },
      "next_action": "RECONCILE_AND_RESUME",
      "warnings": [
        "The interrupted host operation must be reconciled before another mutation."
      ],
      "created_at": "2026-11-27T12:00:00Z",
      "updated_at": "2026-11-27T12:05:00Z",
      "execution_state": "UNKNOWN"
    }
  }
]
```
