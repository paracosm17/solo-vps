# ADR-0019: Explain a receipt without running its suggested action

Status: Accepted

Accepted for offline diagnosis in 1.9. See [the reliability record](../../reviews/v1.9-acceptance.md).

## Context

After a lost connection, the person who can read the host journal and the agent debugging the failure may use different accounts or machines. The existing `diagnose` command checks a registered controller. Invoking it with credentials just to understand an already collected maintenance result would expand the agent's access. Some commands exit with an error even after packages have changed. A successful recovery is still private.

## Decision

Extend `diagnose` with a separate standard input mode. The input is a single bounded, untrusted JSON document from one supported command. Parse locally. Reject duplicate keys, invalid encoding, non-finite numbers, unknown receipts, incomplete or contradictory evidence. The decoder recognizes a limited set of maintenance, delegation, migration and isolated recovery results. Retain the original mode and the existing brief contract when the option is absent.

Distinguish the observed effect, installer outcome and next check. Do not turn earlier evidence into a new observation. Project only recognized enums and constant advice. Return the role that can perform the check. Keep read_argv null. The parser does not know whether the current account can act on the relevant host. Only explicitly supported status envelopes are recognized. The first result of a write is outside the contract. Do not forward paths, IDs, arguments, error text or input commands. Never choose an apply, resume, cancellation, rollback, package install or handoff command. Missing evidence stops the workflow. Every answer explicitly says that the input is a snapshot and grants no authority.

## Consequences

An agent without infrastructure credentials can help interpret a redacted result. The administrator still needs to inspect the current journal before deciding what to do. The decoder does not identify who sent a document, verify a signature, infer availability or prove a missing installation. A new result shape needs an explicit contract and fixtures. Existing clients can ignore the new option.
